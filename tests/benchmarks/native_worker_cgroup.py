"""Collect evidence from the v2 memory cgroup containing the acceptance worker."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


def _membership(proc_file: Path) -> Path:
    for line in proc_file.read_text().splitlines():
        if line.startswith("0::"):
            return Path(line.removeprefix("0::")).relative_to("/")
    raise ValueError(f"cgroup v2 membership is missing in {proc_file.name}")


def _snapshot(directory: Path) -> dict:
    hard_limit = (directory / "memory.max").read_text().strip()
    swap_limit = (directory / "memory.swap.max").read_text().strip()
    events = dict(
        (key, int(value))
        for key, value in (
            line.split() for line in (directory / "memory.events").read_text().splitlines()
        )
    )
    if not {"oom", "oom_kill"} <= events.keys():
        raise ValueError("cgroup v2 memory.events does not expose OOM counters")
    return {
        "limit_bytes": None if hard_limit == "max" else int(hard_limit),
        "swap_limit_bytes": None if swap_limit == "max" else int(swap_limit),
        "swap_current_bytes": int((directory / "memory.swap.current").read_text()),
        "peak_bytes": int((directory / "memory.peak").read_text()),
        "events": events,
    }


@dataclass(frozen=True)
class WorkerCgroupBudget:
    maximum_bytes: int
    directory: Path
    parent_membership: Path
    before: dict

    @classmethod
    def start(cls, maximum_bytes, *, proc=Path("/proc"), root=Path("/sys/fs/cgroup")):
        if not sys.platform.startswith("linux"):
            raise ValueError("cgroup acceptance requires Linux")
        membership = _membership(proc / "self" / "cgroup")
        directory = root / membership
        before = _snapshot(directory)
        limit = before["limit_bytes"]
        if limit is None or not 0 < limit <= maximum_bytes:
            raise ValueError("worker cgroup has no hard limit within the requested acceptance budget")
        if before["swap_limit_bytes"] != 0 or before["swap_current_bytes"] != 0:
            raise ValueError("worker memory acceptance requires a cgroup without swap")
        return cls(maximum_bytes, directory, membership, before)

    def verify_worker(self, pid, *, parent_pid=None, proc=Path("/proc")) -> None:
        process = proc / str(pid)
        if _membership(process / "cgroup") != self.parent_membership:
            raise ValueError("worker is outside the measured memory cgroup")
        if parent_pid is not None:
            for line in (process / "status").read_text().splitlines():
                key, _, value = line.partition(":")
                if key == "PPid":
                    if int(value) != parent_pid:
                        raise ValueError("Job worker is not a child of the monitored Celery worker")
                    return
            raise ValueError("Job worker has no observable parent process")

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
        if any(
            receipt["events_delta"].get(key, 0) != 0
            for key in ("oom", "oom_kill", "oom_group_kill")
        ):
            raise ValueError("the worker cgroup recorded OOM activity")
        return receipt
