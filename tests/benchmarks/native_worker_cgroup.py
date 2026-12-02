"""Collect evidence from the v2 memory cgroup containing the acceptance worker."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


def process_rss_bytes(pid: int, *, proc: Path = Path("/proc")) -> int | None:
    """Sample Linux directly; the execution image needs no procps package."""
    if type(pid) is not int or pid < 1:
        raise ValueError("a positive process ID is required")
    if sys.platform.startswith("linux") or proc != Path("/proc"):
        try:
            with (proc / str(pid) / "status").open() as file:
                status = file.read(65536)
        except (FileNotFoundError, PermissionError):
            return None
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                _, value, unit = line.split()
                if unit != "kB" or int(value) < 0:
                    raise ValueError("invalid Linux RSS observation")
                return int(value) * 1024
        return None
    import subprocess
    result = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True)
    return int(result.stdout.strip()) * 1024 if result.returncode == 0 and result.stdout.strip() else None


def _membership(proc_file: Path) -> Path:
    for line in proc_file.read_text().splitlines():
        if line.startswith("0::"):
            return Path(line.removeprefix("0::")).relative_to("/")
    raise ValueError(f"cgroup v2 membership is missing in {proc_file.name}")


def _memory_events(directory: Path) -> dict[str, int]:
    events = {
        key: int(value)
        for key, value in (
            line.split() for line in (directory / "memory.events").read_text().splitlines()
        )
    }
    if not {"oom", "oom_kill"} <= events.keys():
        raise ValueError("cgroup v2 memory.events does not expose OOM counters")
    return events


def _assert_no_oom_delta(deltas: dict[str, int]) -> None:
    if any(deltas.get(key, 0) != 0 for key in ("oom", "oom_kill", "oom_group_kill")):
        raise ValueError("the worker cgroup recorded OOM activity")


def _snapshot(directory: Path) -> dict:
    hard_limit = (directory / "memory.max").read_text().strip()
    swap_limit = (directory / "memory.swap.max").read_text().strip()
    return {
        "limit_bytes": None if hard_limit == "max" else int(hard_limit),
        "swap_limit_bytes": None if swap_limit == "max" else int(swap_limit),
        "swap_current_bytes": int((directory / "memory.swap.current").read_text()),
        "peak_bytes": int((directory / "memory.peak").read_text()),
        "events": _memory_events(directory),
    }


@dataclass(frozen=True)
class WorkerCgroupBudget:
    maximum_bytes: int
    directory: Path
    membership: Path
    before: dict

    @classmethod
    def start(
        cls, maximum_bytes, *, worker_group: Path | None = None,
        proc=Path("/proc"), root=Path("/sys/fs/cgroup"),
    ):
        if not sys.platform.startswith("linux"):
            raise ValueError("cgroup acceptance requires Linux")
        controller_membership = _membership(proc / "self" / "cgroup")
        root = root.resolve()
        if worker_group is None:
            membership = controller_membership
            directory = root / membership
        else:
            directory = worker_group.resolve(strict=True)
            if not directory.is_relative_to(root):
                raise ValueError("worker cgroup must be under the cgroup v2 mount")
            membership = directory.relative_to(root)
            if controller_membership.is_relative_to(membership):
                raise ValueError("acceptance controller must be outside the dedicated worker cgroup")
            if not (directory / "cgroup.procs").is_file():
                raise ValueError("dedicated worker cgroup has no cgroup.procs")
            status = dict(line.split() for line in (directory / "cgroup.events").read_text().splitlines())
            if status.get("populated") != "0":
                raise ValueError("dedicated worker cgroup must be empty before acceptance")
        before = _snapshot(directory)
        limit = before["limit_bytes"]
        if limit is None or not 0 < limit <= maximum_bytes:
            raise ValueError("worker cgroup has no hard limit within the requested acceptance budget")
        if before["swap_limit_bytes"] != 0 or before["swap_current_bytes"] != 0:
            raise ValueError("worker memory acceptance requires a cgroup without swap")
        return cls(maximum_bytes, directory, membership, before)

    def verify_worker(self, pid, *, parent_pid=None, proc=Path("/proc")) -> None:
        process = proc / str(pid)
        if _membership(process / "cgroup") != self.membership:
            raise ValueError("worker is outside the measured memory cgroup")
        if parent_pid is not None:
            for line in (process / "status").read_text().splitlines():
                key, _, value = line.partition(":")
                if key == "PPid":
                    if int(value) != parent_pid:
                        raise ValueError("Job worker is not a child of the monitored Celery worker")
                    return
            raise ValueError("Job worker has no observable parent process")

    def verify_no_oom(self) -> None:
        """Fail a running acceptance even when Celery replaces the killed child."""
        _assert_no_oom_delta({
            key: value - self.before["events"].get(key, 0)
            for key, value in _memory_events(self.directory).items()
        })

    def receipt(self) -> dict:
        after = _snapshot(self.directory)
        deltas = {
            key: value - self.before["events"].get(key, 0)
            for key, value in after["events"].items()
        }
        return {
            "budget_bytes": self.maximum_bytes,
            "limit_bytes": after["limit_bytes"],
            "limit_before_bytes": self.before["limit_bytes"],
            "swap_limit_before_bytes": self.before["swap_limit_bytes"],
            "swap_limit_bytes": after["swap_limit_bytes"],
            "swap_current_bytes": after["swap_current_bytes"],
            "peak_before_bytes": self.before["peak_bytes"],
            "peak_bytes": after["peak_bytes"],
            "events_delta": deltas,
        }

    def verify(self) -> dict:
        receipt = self.receipt()
        if receipt["limit_bytes"] != receipt["limit_before_bytes"]:
            raise ValueError("the worker cgroup memory limit changed during acceptance")
        if receipt["swap_limit_bytes"] != 0 or receipt["swap_current_bytes"] != 0:
            raise ValueError("the worker cgroup enabled or used swap during acceptance")
        if receipt["peak_bytes"] > receipt["limit_bytes"]:
            raise ValueError("the worker cgroup exceeded its memory limit")
        _assert_no_oom_delta(receipt["events_delta"])
        return receipt



def _join_and_exec(directory: Path, command: list[str]) -> None:
    """Move only the launching process before importing Celery or its runtime."""
    (directory / "cgroup.procs").write_text(f"{os.getpid()}\n")
    os.execv(command[0], command)


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] != "--join":
        sys.exit("usage: python -m tests.benchmarks.native_worker_cgroup --join GROUP COMMAND [ARG...]")
    _join_and_exec(Path(sys.argv[2]), sys.argv[3:])
