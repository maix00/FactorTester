"""Opt-in, network-free native-image and cross-process Unix descriptor probe."""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import platform
import sys
import tempfile
import time


def _producer(root: str):
    from server.data_io.service import DataIOService
    from traderesearch_data.shared_cache import CacheScope, SharedColumnarCache
    path = Path(root)
    cache = SharedColumnarCache(path / "cache", CacheScope("server", "fixture", "platform", "fixture"),
                               max_bytes=8 * 1024**2, max_entry_bytes=1024**2, consumers=1)
    DataIOService(socket_path=path / "data.sock", allowed_roots=[path / "input"],
                  cache_factory=lambda: cache, max_requests=1).serve_forever()


def run_io_probe() -> dict:
    import fcntl
    import pyarrow as pa
    import pyarrow.parquet as pq
    from server.data_io.client import DataIOClient

    with tempfile.TemporaryDirectory(prefix="tr-io-", dir="/tmp") as directory:
        root = Path(directory)
        (root / "input").mkdir()
        source = root / "input" / "synthetic.parquet"
        pq.write_table(pa.table({"value": range(8193)}), source, row_group_size=4096)
        producer = multiprocessing.get_context("spawn").Process(target=_producer, args=(directory,))
        producer.start()
        try:
            client = DataIOClient(root / "data.sock", timeout=3)
            deadline = time.monotonic() + 10
            while not (root / "data.sock").exists():
                if not producer.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("isolated Data I/O producer did not start")
                time.sleep(0.01)
            if not client.ping():
                raise RuntimeError("Data I/O ping failed")
            snapshots = []
            for _ in range(2):
                values, inodes = [], []
                for handle in client.iter_parquet_handles(source):
                    with handle:
                        if fcntl.fcntl(handle.fileno(), fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY:
                            raise RuntimeError("producer sent a writable descriptor")
                        inodes.append(os.fstat(handle.fileno()).st_ino)
                        with pa.PythonFile(handle, mode="r") as stream:
                            values.extend(pa.ipc.open_file(stream).read_all().column("value").to_pylist())
                if values != list(range(8193)):
                    raise RuntimeError("descriptor stream changed observations")
                snapshots.append(inodes)
            if not snapshots[0] or snapshots[0] != snapshots[1]:
                raise RuntimeError("warm read did not reuse immutable cache inodes")
            return {"rows": 8193, "chunks": len(snapshots[0]), "readonly_descriptors": True,
                    "warm_inodes_reused": True, "producer_pid_differs": producer.pid != os.getpid(),
                    "platform": sys.platform, "native_factor_execution_tested": False}
        finally:
            producer.terminate()
            producer.join(timeout=5)
            if producer.is_alive():
                producer.kill()
                producer.join(timeout=5)
            if producer.is_alive():
                raise RuntimeError("isolated producer did not stop")


def verify_runtime(receipt: dict) -> dict:
    if sys.platform != "linux" or platform.machine().lower() not in {"x86_64", "amd64"}:
        raise ValueError("Linux amd64 runtime required")
    if sys.version_info[:2] != (3, 14):
        raise ValueError("Python 3.14 runtime required")
    import nautilus_trader._libnautilus as native
    if not all(hasattr(native, name) for name in ("attach_factor_family", "replay_shared_inputs")):
        raise ValueError("composition native API missing")
    binary = Path(native.__file__)
    with binary.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != receipt.get("extension_sha256"):
        raise ValueError("native binary differs from admitted receipt")
    revision = Path(".deployment-revision").read_text().strip()
    if revision != receipt.get("source_revision"):
        raise ValueError("runtime source receipt differs")
    return {"extension_sha256": digest, "source_revision": revision}


def cgroup_snapshot(root: Path = Path("/sys/fs/cgroup")) -> dict:
    return {
        "memory_max": int((root / "memory.max").read_text()),
        "swap_max": int((root / "memory.swap.max").read_text()),
        "swap_current": int((root / "memory.swap.current").read_text()),
        "memory_peak": int((root / "memory.peak").read_text()),
        "events": {name: int(value) for name, value in (
            line.split() for line in (root / "memory.events").read_text().splitlines())},
    }


def verify_cgroup(before: dict, after: dict) -> dict:
    if before["memory_max"] != 1024**3 or after["memory_max"] != before["memory_max"]:
        raise ValueError("phase-1 cgroup must retain its exact 1 GiB limit")
    if any(snapshot["swap_max"] or snapshot["swap_current"] for snapshot in (before, after)):
        raise ValueError("phase-1 cgroup must disable swap")
    if after["memory_peak"] > after["memory_max"]:
        raise ValueError("phase-1 peak exceeds memory limit")
    for key in ("oom", "oom_kill"):
        if key not in before["events"] or key not in after["events"] or after["events"][key] != before["events"][key]:
            raise ValueError("phase-1 cgroup recorded OOM activity")
    return after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    before = cgroup_snapshot()
    verify_cgroup(before, before)
    runtime = verify_runtime(json.loads(args.receipt.read_text()))
    io = run_io_probe()
    memory = verify_cgroup(before, cgroup_snapshot())
    print(json.dumps({"runtime": runtime, "io": io, "cgroup": memory}, indent=2))


if __name__ == "__main__":
    main()
