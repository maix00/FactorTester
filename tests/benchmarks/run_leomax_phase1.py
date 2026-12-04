"""Non-interactive LeoMax phase 1. Stdlib only; executes only the sealed bundle."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import time
import uuid

LIMIT = 4 * 1024**3
RESERVE = 256 * 1024**2


def tree_bytes(root: Path) -> int:
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file())


def verify_bundle(root: Path) -> dict:
    manifest = json.loads((root / "bundle-manifest.json").read_text())
    for relative, expected in manifest["files"].items():
        original = root / relative
        path = original.resolve(strict=True)
        if not path.is_relative_to(root.resolve()) or original.is_symlink():
            raise ValueError("bundle path escapes its root")
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != expected:
            raise ValueError("bundle bytes changed: " + relative)
    if tree_bytes(root) > 512 * 1024**2:
        raise ValueError("bundle exceeds 512 MiB")
    return manifest


def disk_charge(baseline: int, current: int, local_bytes: int) -> int:
    charge = max(0, current - baseline) + local_bytes
    if charge > LIMIT - RESERVE:
        raise RuntimeError("4 GiB additional-storage admission reached; stopping before reserve")
    return charge


def admit_local_context(endpoint: str, environment: dict) -> None:
    if environment.get("DOCKER_HOST") or environment.get("DOCKER_CONTEXT"):
        raise RuntimeError("Docker endpoint override present; no implicit target change attempted")
    if endpoint.lower() not in {"npipe:////./pipe/dockerdesktoplinuxengine", "npipe:////./pipe/docker_engine"}:
        raise RuntimeError("only the local Docker Desktop named pipe is authorized")


def monitor_command(name: str, image: str) -> list[str]:
    return ["docker", "run", "--detach", "--pull=never", "--name", name,
            "--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--memory=32m", "--memory-swap=32m", "--cpus=0.1", "--pids-limit=16",
            "--entrypoint=/bin/sh", image, "-c", "sleep 86400"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle-root", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--expected-machine", default="LeoMax")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = args.bundle_root.resolve(strict=True)
    sys.dont_write_bytecode = True
    if any(char in str(root) for char in (",", "\n", "\r")):
        parser.error("bundle path cannot contain commas or newlines")
    manifest = verify_bundle(root)
    if args.dry_run:
        print(json.dumps({"dry_run": True, "expected_machine": args.expected_machine,
                          "source_revision": manifest["expected"]["source_revision"],
                          "bundle_bytes": tree_bytes(root), "additional_disk_limit": LIMIT,
                          "build_memory": 2 * 1024**3, "probe_memory": 1024**3,
                          "manager_or_wireguard_started": False}, indent=2))
        return
    if platform.system() != "Windows" or socket.gethostname().casefold() != args.expected_machine.casefold():
        parser.error("run directly on the authorized LeoMax Windows host")
    if not shutil.which("docker"):
        parser.error("Docker CLI unavailable; no installation or permission workaround attempted")
    output = root.parent / ("tr443-phase1-result-" + uuid.uuid4().hex[:8])
    output.mkdir(mode=0o700)
    local_inputs = tree_bytes(root)
    if args.archive and not args.archive.resolve().is_relative_to(root):
        local_inputs += args.archive.stat().st_size
    report = {"status": "started", "source_revision": manifest["expected"]["source_revision"],
              "production_registration": False, "storage_samples": []}
    monitor = "tr443-space-" + uuid.uuid4().hex[:10]
    builder = "tr443-build-" + uuid.uuid4().hex[:10]
    builder_created = monitor_created = False
    probe_container = None
    baseline = None
    prefix = ["docker"]

    def docker(*parts):
        result = subprocess.run([*prefix, *parts], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=30)
        if result.returncode:
            raise RuntimeError("Docker read/cleanup failed: " + " ".join(parts[:2]) + "; " + result.stderr[-500:])
        return result.stdout.strip()

    def sample():
        nonlocal baseline
        fields = docker("exec", monitor, "df", "-Pk", "/").splitlines()[-1].split()
        used, free = int(fields[2]) * 1024, int(fields[3]) * 1024
        if baseline is None:
            if free < LIMIT + RESERVE:
                raise RuntimeError("insufficient Docker filesystem headroom")
            baseline = used
        local = local_inputs + tree_bytes(output)
        charge = disk_charge(baseline, used, local)
        if free < RESERVE or min(shutil.disk_usage(root).free, shutil.disk_usage(Path.home()).free) < RESERVE:
            raise RuntimeError("host or Docker storage reserve exhausted")
        report["storage_samples"].append({"extra_bytes": charge, "docker_available_bytes": free})

    def operation(command, logfile, timeout=900, *, json_stdout=False):
        command = [*prefix, *command[1:]]
        print("Running", logfile, flush=True)
        started = time.monotonic()
        with (output / logfile).open("w", encoding="utf-8") as log, (output / (logfile + ".stderr.log")).open("w", encoding="utf-8") as errors:
            process = subprocess.Popen(command, stdout=log, stderr=errors if json_stdout else subprocess.STDOUT)
            try:
                while process.poll() is None:
                    sample()
                    if time.monotonic() - started > timeout:
                        raise TimeoutError("bounded operation timed out")
                    time.sleep(0.5)
                sample()
                if process.returncode:
                    raise RuntimeError("operation failed; see " + str(output / logfile))
            except BaseException:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                raise

    try:
        if os.environ.get("DOCKER_HOST") or os.environ.get("DOCKER_CONTEXT"):
            raise RuntimeError("Docker endpoint override present; no implicit target change attempted")
        context = docker("context", "show")
        endpoint = json.loads(docker("context", "inspect", context, "--format", "{{json .Endpoints.docker.Host}}"))
        admit_local_context(endpoint, os.environ)
        prefix = ["docker", "--context", context]
        report["docker_context"] = context
        if min(shutil.disk_usage(root).free, shutil.disk_usage(Path.home()).free) < LIMIT + RESERVE:
            raise RuntimeError("insufficient Windows filesystem headroom")
        info = json.loads(docker("info", "--format", "{{json .}}"))
        if info.get("OSType") != "linux" or info.get("Architecture") not in {"x86_64", "amd64"}:
            raise RuntimeError("Docker Linux amd64 engine required")
        if int(info.get("MemTotal", 0)) < 5808 * 1024**2 + 512 * 1024**2:
            raise RuntimeError("Docker memory capacity insufficient")
        if docker("ps", "--all", "--quiet"):
            raise RuntimeError("expected dedicated empty daemon; existing containers left untouched")
        probe_image, = json.loads(docker("image", "inspect", "alpine/git"))
        subprocess.run([*prefix, *monitor_command(monitor, probe_image["Id"])[1:]], check=True, capture_output=True, timeout=30)
        monitor_created = True
        sample()
        operation(["docker", "pull", "moby/buildkit:buildx-stable-1"], "buildkit-pull.log", 600)
        buildkit, = json.loads(docker("image", "inspect", "moby/buildkit:buildx-stable-1"))
        report["buildkit_image_id"] = buildkit["Id"]
        config = output / "buildkit.toml"
        config.write_text('[worker.oci]\nmax-parallelism=1\ngc=true\nreservedSpace="128MB"\nmaxUsedSpace="1GB"\nminFreeSpace="4GB"\n')
        docker("buildx", "create", "--name", builder, "--driver", "docker-container",
               "--driver-opt", "image=" + buildkit["Id"], "--driver-opt", "memory=2g",
               "--driver-opt", "memory-swap=2g", "--driver-opt", "cpu-period=100000",
               "--driver-opt", "cpu-quota=200000", "--buildkitd-config", str(config))
        builder_created = True
        operation(["docker", "buildx", "inspect", builder, "--bootstrap"], "builder-start.log", 120)
        container, = json.loads(docker("inspect", "buildx_buildkit_" + builder + "0"))
        limits = container["HostConfig"]
        if any(limits.get(k) != v for k, v in {"Memory": 2 * 1024**3, "MemorySwap": 2 * 1024**3,
                                               "CpuPeriod": 100000, "CpuQuota": 200000}.items()):
            raise RuntimeError("builder limits differ from authorized budget")
        report["builder_limits"] = {k: limits[k] for k in ("Memory", "MemorySwap", "CpuPeriod", "CpuQuota")}
        tag = "traderesearch-execution-acceptance:" + manifest["expected"]["source_revision"][:12] + "-" + uuid.uuid4().hex[:8]
        expected = manifest["expected"]
        operation(["docker", "buildx", "build", "--builder", builder, "--platform", "linux/amd64",
                   "--pull=false", "--network=none", "--file", str(root / "source/tests/benchmarks/fixtures/worker-runtime.Dockerfile"),
                   "--build-context", "native-wheels=" + str(root / "native-wheels"),
                   "--build-context", "python-wheels=" + str(root / "python-wheels"),
                   "--build-arg", "FACTORTESTER_REVISION=" + expected["source_revision"],
                   "--build-arg", "ALPHA_VENDOR_REVISION=" + expected["alpha_revision"],
                   "--build-arg", "NAUTILUS_VENDOR_REVISION=" + expected["nautilus_revision"],
                   "--tag", tag, "--load", str(root / "source")], "image-build.log")
        docker("buildx", "rm", "--force", builder)
        builder_created = False
        image, = json.loads(docker("image", "inspect", tag))
        report["runtime_image_id"] = image["Id"]
        receipt = {**expected, "image_id": image["Id"], "extension_sha256": manifest["extension_sha256"]}
        receipt_path = output / "expected-runtime-receipt.json"
        receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        sys.path.insert(0, str(root / "source"))
        from tests.benchmarks.plan_linux_execution_acceptance import plan, probe_command
        admission = plan(expected, image, receipt)
        if not admission["admitted_for_offline_probe"]:
            raise RuntimeError("built image admission failed: " + ",".join(admission["blockers"]))
        command = probe_command(image["Id"], root / "source/tests", receipt_path)
        probe_container = docker("create", "--name", "tr443-probe-" + uuid.uuid4().hex[:10],
                                 *(item for item in command[2:] if item != "--rm"))
        inspected, = json.loads(docker("inspect", probe_container))
        config = inspected["HostConfig"]
        if (config.get("Memory") != 1024**3 or config.get("MemorySwap") != 1024**3
                or config.get("NanoCpus") != 2_000_000_000 or config.get("NetworkMode") != "none"):
            raise RuntimeError("probe resource/network limits differ")
        report["probe_limits"] = {key: config[key] for key in ("Memory", "MemorySwap", "NanoCpus", "NetworkMode")}
        operation(["docker", "start", "--attach", probe_container], "phase1.json", 120, json_stdout=True)
        inspected, = json.loads(docker("inspect", probe_container))
        if inspected["State"].get("ExitCode") != 0 or inspected["State"].get("OOMKilled"):
            raise RuntimeError("probe container failed or was OOM-killed")
        probe = json.loads((output / "phase1.json").read_text(encoding="utf-8"))
        report.update(status="passed", probe=probe, runtime_image_bytes=image.get("Size"))
    except BaseException as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        for enabled, command in [(bool(probe_container), ["rm", "--force", probe_container or ""]),
                                 (builder_created, ["buildx", "rm", "--force", builder]),
                                 (monitor_created, ["rm", "--force", monitor])]:
            if enabled:
                try:
                    result = subprocess.run([*prefix, *command], capture_output=True, timeout=30)
                    if result.returncode:
                        report.setdefault("cleanup_errors", []).append(command)
                except (OSError, subprocess.TimeoutExpired):
                    report.setdefault("cleanup_errors", []).append(command)
        (output / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print("Receipt:", output / "result.json", flush=True)


if __name__ == "__main__":
    main()
