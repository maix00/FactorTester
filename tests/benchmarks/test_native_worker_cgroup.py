import pytest

from tests.benchmarks import native_worker_cgroup as cgroup


def test_validates_hard_limit_peak_and_oom_events(tmp_path, monkeypatch):
    monkeypatch.setattr(cgroup.sys, "platform", "linux")
    proc = tmp_path / "proc"
    (proc / "self").mkdir(parents=True)
    (proc / "17").mkdir()
    (proc / "self" / "cgroup").write_text("0::/acceptance\n")
    worker_membership = proc / "17" / "cgroup"
    worker_membership.write_text("0::/acceptance\n")
    root = tmp_path / "cgroup"
    node = root / "acceptance"
    node.mkdir(parents=True)
    (node / "memory.peak").write_text("100\n")
    (node / "memory.events").write_text("oom 4\noom_kill 2\nmax 4\n")
    swap_limit = node / "memory.swap.max"
    swap_limit.write_text("max\n")
    swap_current = node / "memory.swap.current"
    swap_current.write_text("0\n")
    limit = node / "memory.max"
    limit.write_text("max\n")
    with pytest.raises(ValueError, match="no hard limit"):
        cgroup.WorkerCgroupBudget.start(1024, proc=proc, root=root)

    limit.write_text("1024\n")
    with pytest.raises(ValueError, match="requires a cgroup without swap"):
        cgroup.WorkerCgroupBudget.start(1024, proc=proc, root=root)
    swap_limit.write_text("0\n")
    budget = cgroup.WorkerCgroupBudget.start(1024, proc=proc, root=root)
    budget.verify_worker(17, proc=proc)
    worker_status = proc / "17" / "status"
    worker_status.write_text("Name:\tcelery\nPPid:\t16\n")
    budget.verify_worker(17, parent_pid=16, proc=proc)
    with pytest.raises(ValueError, match="not a child"):
        budget.verify_worker(17, parent_pid=15, proc=proc)
    (node / "memory.events").write_text("oom 4\noom_kill 2\nmax 5\n")
    (node / "memory.peak").write_text("1024\n")
    assert budget.verify()["events_delta"] == {"oom": 0, "oom_kill": 0, "max": 1}
    assert budget.verify()["swap_limit_bytes"] == 0
    swap_current.write_text("128\n")
    with pytest.raises(ValueError, match="enabled or used swap"):
        budget.verify()
    swap_current.write_text("0\n")

    (node / "memory.peak").write_text("1025\n")
    with pytest.raises(ValueError, match="exceeded"):
        budget.verify()
    (node / "memory.peak").write_text("1024\n")
    limit.write_text("2048\n")
    with pytest.raises(ValueError, match="changed"):
        budget.verify()
    limit.write_text("1024\n")
    (node / "memory.events").write_text("oom 5\noom_kill 3\nmax 6\n")
    with pytest.raises(ValueError, match="OOM activity"):
        budget.verify()
    worker_membership.write_text("0::/different\n")
    with pytest.raises(ValueError, match="outside"):
        budget.verify_worker(17, proc=proc)
