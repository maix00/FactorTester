#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NAUTILUS_ROOT="${ROOT_DIR}/vendor/nautilus_trader"
PYTHON_SOURCE="${NAUTILUS_ROOT}/python"
COMPOSITION_ROOT="${ROOT_DIR}/native/traderesearch_nautilus_runtime"
ENV_NAME="${FT_ENV_NAME:-GTHT}"
BUILD_JOBS="${CARGO_BUILD_JOBS:-1}"
HOST_TARGET="${CARGO_TARGET_DIR:-${ROOT_DIR}/.artifacts/nautilus-build/host-target}"
DEV_OPT_LEVEL="${CARGO_PROFILE_DEV_OPT_LEVEL:-1}"
CACHE_LIMIT_GB="${NAUTILUS_HOST_CACHE_MAX_GB:-3}"
CACHE_TOLERANCE_KB="${NAUTILUS_HOST_CACHE_TOLERANCE_KB:-64}"
RSS_LIMIT_GB="${NAUTILUS_BUILD_RSS_MAX_GB:-3}"
DISK_RESERVE_MB="${NAUTILUS_BUILD_DISK_RESERVE_MB:-64}"
MONITOR_INTERVAL_MS="${NAUTILUS_BUILD_MONITOR_INTERVAL_MS:-250}"

for limit in "$CACHE_LIMIT_GB" "$CACHE_TOLERANCE_KB" "$RSS_LIMIT_GB" "$DISK_RESERVE_MB" "$MONITOR_INTERVAL_MS"; do
  [[ "$limit" =~ ^[1-9][0-9]*$ ]] || {
    echo "build limits and monitor interval must be positive integers" >&2
    exit 2
  }
done
if [[ -L "$HOST_TARGET" ]]; then
  echo "Cargo target cache must be a real directory, not a symlink: $HOST_TARGET" >&2
  exit 2
fi

if [[ ! -f "${NAUTILUS_ROOT}/rust-toolchain.toml" || ! -f "${PYTHON_SOURCE}/pyproject.toml" ]]; then
  echo "NautilusTrader submodule is missing; initialize vendor/nautilus_trader first." >&2
  exit 1
fi

EXPECTED_VERSION="$(conda run -n "${ENV_NAME}" python -c \
  'import tomllib, sys; print(tomllib.load(open(sys.argv[1], "rb"))["project"]["version"])' \
  "${PYTHON_SOURCE}/pyproject.toml")"
BRIDGE_VERSION="$(conda run -n "${ENV_NAME}" python -c \
  'import runpy, sys; print(runpy.run_path(sys.argv[1])["NAUTILUS_VERSION"])' \
  "${ROOT_DIR}/server/services/nautilus_bridge/version.py" \
  2>/dev/null || true)"

if [[ "${BRIDGE_VERSION}" != "${EXPECTED_VERSION}" ]]; then
  echo "FactorTester pins Nautilus ${BRIDGE_VERSION:-<unavailable>}, but the vendored source is ${EXPECTED_VERSION}." >&2
  echo "Update server/services/nautilus_bridge/version.py before building." >&2
  exit 1
fi

runtime_is_ready() {
  local state
  state="$(conda run --no-capture-output -n "${ENV_NAME}" python -c '
import importlib
import hashlib
import json
import os
from pathlib import Path
import sys

expected_version, expected_source, mode = sys.argv[1:]
try:
    import nautilus_trader
    native = importlib.import_module("nautilus_trader._libnautilus")
except (ImportError, OSError):
    print("needs-build")
    raise SystemExit(0)
source = Path(expected_source).resolve()
package_path = Path(nautilus_trader.__file__).resolve()
native_file = getattr(native, "__file__", None)
if not native_file:
    print("needs-build")
    raise SystemExit(0)
native_path = Path(native_file).resolve()
if nautilus_trader.__version__ != expected_version:
    print("needs-build")
    raise SystemExit(0)
if not package_path.is_relative_to(source) or not native_path.is_relative_to(source):
    print("needs-build")
    raise SystemExit(0)
from nautilus_trader.backtest import BacktestEngine
if (not callable(getattr(BacktestEngine, "run_catalogs", None))
        or not callable(getattr(native, "attach_factor_family", None))
        or not callable(getattr(native, "replay_shared_inputs", None))):
    print("needs-build")
    raise SystemExit(0)
# A matching package version does not imply the local Rust edits are built.
# Only inspect native build inputs; Cargo still owns incremental dependency tracking.
rust_root = source.parent
build_inputs = [rust_root / name for name in ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml")]
build_inputs.extend(path for path in (rust_root / "crates").rglob("*")
                    if path.suffix in {".rs", ".toml"})
repo_root = rust_root.parent.parent
for folder in (repo_root / "native", repo_root / "traderesearch_data/rust", repo_root / "vendor/py-alpha-lib/alpha-algo", repo_root / "vendor/py-alpha-lib/adapters/nautilus"):
    for directory, children, files in os.walk(folder):
        children[:] = [name for name in children if name not in {"target", ".git", "__pycache__"}]
        build_inputs.extend(Path(directory) / name for name in files
                            if Path(name).suffix in {".rs", ".toml", ".lock"})
fingerprint = hashlib.sha256()
for path in sorted(set(build_inputs)):
    if path.is_file():
        stat = path.stat()
        fingerprint.update(f"{path}:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}\n".encode())
stat = native_path.stat()
current = {"source_signature": fingerprint.hexdigest(),
           "binary": [str(native_path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]}
receipt = repo_root / ".artifacts/runtime-receipts/traderesearch-runtime-receipt.json"
if mode == "record":
    receipt.parent.mkdir(parents=True, exist_ok=True)
    temporary = receipt.with_suffix(".tmp")
    temporary.write_text(json.dumps(current))
    os.replace(temporary, receipt)
else:
    try:
        previous = json.loads(receipt.read_text())
    except (OSError, ValueError):
        previous = None
    if previous != current:
        print("needs-build")
        raise SystemExit(0)
print(f"ready: NautilusTrader {expected_version}: {native_path}")
' "${EXPECTED_VERSION}" "${PYTHON_SOURCE}" "${1:-check}")"
  [[ "${state}" == ready:* ]]
}

host_cache_kb() {
  [[ -d "$HOST_TARGET" ]] || { echo 0; return; }
  local used_kb
  used_kb="$(du -sk "$HOST_TARGET" 2>/dev/null | awk 'END { if (NR) print $1 }' || true)"
  [[ "$used_kb" =~ ^[0-9]+$ ]] || used_kb=0
  echo "$used_kb"
}

enforce_host_cache_budget() {
  local used_kb
  used_kb="$(host_cache_kb)"
  if (( used_kb > CACHE_LIMIT_GB * 1024 * 1024 + CACHE_TOLERANCE_KB )); then
    echo "Cargo target exceeds the ${CACHE_LIMIT_GB} GiB budget plus ${CACHE_TOLERANCE_KB} KiB metadata tolerance (${used_kb} KiB); no build artifacts were deleted: $HOST_TARGET" >&2
    return 2
  fi
}

prune_incremental_cache() {
  # Rust's per-crate incremental state can dwarf the reusable linked artifacts
  # in this extension workspace. Keep dependency outputs for later Cargo reuse,
  # but drop the optional compiler state after a successful native build.
  if [[ "$HOST_TARGET" == "$ROOT_DIR/.artifacts/nautilus-build/host-target" ]]; then
    local incremental="${HOST_TARGET}/debug/incremental"
    if [[ -d "$incremental" ]]; then
      rm -rf "$incremental"
      echo "Cargo incremental compiler state pruned; reusable dependency artifacts retained."
    fi
  fi
}

if runtime_is_ready; then
  prune_incremental_cache
  enforce_host_cache_budget || exit 2
  echo "NautilusTrader extension is already built from the pinned vendor source."
  exit 0
fi

if ! conda run -n "${ENV_NAME}" maturin --version >/dev/null 2>&1; then
  echo "maturin is missing from ${ENV_NAME}; update it with: conda env update -n ${ENV_NAME} -f environment.yml" >&2
  exit 1
fi

echo "Building vendored NautilusTrader ${EXPECTED_VERSION} in ${ENV_NAME} (dev profile, opt=${DEV_OPT_LEVEL}, ${BUILD_JOBS} job)."
echo "Cargo artifacts are reused from ${HOST_TARGET}."
cd "${NAUTILUS_ROOT}"

CACHE_LIMIT_KB=$(( CACHE_LIMIT_GB * 1024 * 1024 + CACHE_TOLERANCE_KB ))
RSS_LIMIT_KB=$(( RSS_LIMIT_GB * 1024 * 1024 ))
DISK_RESERVE_KB=$(( DISK_RESERVE_MB * 1024 ))
RSS_RESERVE_KB=$(( 64 * 1024 ))
(( CACHE_LIMIT_KB > DISK_RESERVE_KB && RSS_LIMIT_KB > RSS_RESERVE_KB )) || {
  echo "resource limits must exceed the configured disk reserve and 64 MiB RSS reserve" >&2
  exit 2
}
CACHE_STOP_LIMIT_KB=$(( CACHE_LIMIT_KB - DISK_RESERVE_KB ))
RSS_STOP_LIMIT_KB=$(( RSS_LIMIT_KB - RSS_RESERVE_KB ))
if (( $(host_cache_kb) > CACHE_LIMIT_KB )); then
  echo "Cargo target already exceeds the ${CACHE_LIMIT_GB} GiB cache budget: ${HOST_TARGET}" >&2
  exit 2
fi

CARGO_BUILD_JOBS="${BUILD_JOBS}" \
CARGO_INCREMENTAL="${CARGO_INCREMENTAL:-0}" \
CARGO_PROFILE_DEV_OPT_LEVEL="${DEV_OPT_LEVEL}" \
CARGO_TARGET_DIR="${HOST_TARGET}" \
  python3 - "${HOST_TARGET}" "$CACHE_STOP_LIMIT_KB" "$RSS_STOP_LIMIT_KB" \
    "$MONITOR_INTERVAL_MS" "${ENV_NAME}" "${COMPOSITION_ROOT}/Cargo.toml" <<'PY'
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

target = Path(sys.argv[1])
target_stop_kb, rss_stop_kb, interval_ms = map(int, sys.argv[2:5])
env_name, manifest = sys.argv[5:]
command = [
    "conda", "run", "--no-capture-output", "-n", env_name,
    "maturin", "develop", "--profile", "dev", "--locked", "--manifest-path", manifest,
]
process = subprocess.Popen(command, start_new_session=True)

def target_size_kb():
    try:
        result = subprocess.run(["du", "-sk", str(target)], text=True, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in reversed(result.stdout.splitlines()):
        fields = line.split()
        if fields and fields[0].isdigit():
            return int(fields[0])
    return None

def process_tree_rss_kb(root_pid):
    try:
        result = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,rss="],
            text=True,
            capture_output=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    rows = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) == 3:
            try:
                pid, parent, rss = map(int, fields)
            except ValueError:
                continue
            rows[pid] = (parent, rss)
    children = {}
    for pid, (parent, _) in rows.items():
        children.setdefault(parent, []).append(pid)
    pending = [root_pid]
    visited = set()
    total = 0
    while pending:
        pid = pending.pop()
        if pid in visited:
            continue
        visited.add(pid)
        row = rows.get(pid)
        if row is not None:
            total += row[1]
        pending.extend(children.get(pid, ()))
    return total

def stop_process_group():
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()

def handle_signal(signum, _frame):
    stop_process_group()
    raise SystemExit(128 + signum)

signal.signal(signal.SIGINT, handle_signal)
signal.signal(signal.SIGTERM, handle_signal)

initial_disk_kb = target_size_kb() or 0
disk_stop_kb = max(target_stop_kb, initial_disk_kb)
peak_disk_kb = initial_disk_kb
peak_rss_kb = 0
stop_reason = None
while process.poll() is None:
    disk_kb = target_size_kb()
    rss_kb = process_tree_rss_kb(process.pid)
    if disk_kb is not None:
        peak_disk_kb = max(peak_disk_kb, disk_kb)
    if rss_kb is not None:
        peak_rss_kb = max(peak_rss_kb, rss_kb)
    if disk_kb is not None and disk_kb > disk_stop_kb:
        stop_reason = f"Cargo target reached {disk_kb} KiB; stopping with the configured disk reserve below the cap."
    elif rss_kb is not None and rss_kb > rss_stop_kb:
        stop_reason = f"Build process-tree RSS sum reached {rss_kb} KiB; stopping with a 64 MiB margin below the configured cap."
    if stop_reason:
        print(stop_reason, file=sys.stderr, flush=True)
        stop_process_group()
        break
    time.sleep(interval_ms / 1000)

return_code = process.wait()
print(
    f"Build high-water: Cargo target {peak_disk_kb // 1024} MiB, "
    f"process-tree RSS sum {peak_rss_kb // 1024} MiB.",
    flush=True,
)
if stop_reason:
    raise SystemExit(1)
raise SystemExit(return_code)
PY

runtime_is_ready record || {
  echo "NautilusTrader build completed, but the pinned native extension did not load from the vendor source." >&2
  exit 1
}

prune_incremental_cache
enforce_host_cache_budget
