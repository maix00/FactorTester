from pathlib import Path
import subprocess
import sys

import pytest

from tests.benchmarks import native_worker_cgroup as cgroup


def test_linux_rss_sampling_needs_no_external_ps(tmp_path, monkeypatch):
    folder = tmp_path / "42"
    folder.mkdir()
    (folder / "status").write_text("Name:\tpython\nVmRSS:\t2048 kB\n")
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: pytest.fail("ps must not run on Linux"))
    assert cgroup.process_rss_bytes(42, proc=tmp_path) == 2 * 1024**2
    assert cgroup.process_rss_bytes(43, proc=tmp_path) is None
    with pytest.raises(ValueError):
        cgroup.process_rss_bytes(-1, proc=tmp_path)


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
    (node / "cgroup.procs").write_text("")
    events = node / "cgroup.events"
    events.write_text("populated 0\nfrozen 0\n")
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
    with pytest.raises(ValueError, match="outside the dedicated worker cgroup"):
        cgroup.WorkerCgroupBudget.start(1024, worker_group=node, proc=proc, root=root)
    (proc / "self" / "cgroup").write_text("0::/controller\n")
    events.write_text("populated 1\nfrozen 0\n")
    with pytest.raises(ValueError, match="must be empty"):
        cgroup.WorkerCgroupBudget.start(1024, worker_group=node, proc=proc, root=root)
    events.write_text("populated 0\nfrozen 0\n")
    budget = cgroup.WorkerCgroupBudget.start(1024, worker_group=node, proc=proc, root=root)
    assert budget.directory == node.resolve()
    budget.verify_worker(17, proc=proc)
    worker_status = proc / "17" / "status"
    worker_status.write_text("Name:\tcelery\nPPid:\t16\n")
    budget.verify_worker(17, parent_pid=16, proc=proc)
    with pytest.raises(ValueError, match="not a child"):
        budget.verify_worker(17, parent_pid=15, proc=proc)
    (node / "memory.events").write_text("oom 4\noom_kill 2\nmax 5\n")
    (node / "memory.peak").write_text("1024\n")
    budget.verify_no_oom()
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
        budget.verify_no_oom()
    with pytest.raises(ValueError, match="OOM activity"):
        budget.verify()
    worker_membership.write_text("0::/different\n")
    with pytest.raises(ValueError, match="outside"):
        budget.verify_worker(17, proc=proc)



def test_launcher_joins_before_executing_worker(tmp_path):
    subprocess.run([
        sys.executable, "-m", "tests.benchmarks.native_worker_cgroup",
        "--join", str(tmp_path), sys.executable, "-c",
        "import os, pathlib; assert pathlib.Path('cgroup.procs').read_text().strip() == str(os.getpid())",
    ], cwd=tmp_path, env={"PYTHONPATH": str(Path(cgroup.__file__).resolve().parents[2])},
        check=True, timeout=10)


def test_full_window_qualification_rejects_underloaded_jobs():
    from tests.benchmarks.verify_native_celery_job import verify_replay_workload

    floors = {"minimum_bars": 1_151_700, "minimum_orders": 148_278}
    verify_replay_workload({"bars": 1_151_700, "orders": 148_278}, **floors)
    with pytest.raises(AssertionError, match="qualification requires at least 148278"):
        verify_replay_workload({"bars": 1_151_700, "orders": 2_323}, **floors)
    with pytest.raises(AssertionError, match="qualification requires at least 1151700"):
        verify_replay_workload({"bars": 1_151_699, "orders": 148_278}, **floors)


def test_native_acceptance_drops_its_couch_database_if_dispatch_setup_fails(tmp_path, monkeypatch):
    import io
    import json
    import sys
    from tests.benchmarks import verify_native_celery_job as verifier
    from server.jobs.repository import sqlite

    credentials = tmp_path / "credentials.json"
    secret = tmp_path / "oidc-secret"
    secret.write_text("test-secret")
    admin_secret = tmp_path / "admin-secret"
    admin_secret.write_text("test-admin-secret")
    credentials.write_text(json.dumps({
        "username": "isolated", "password": "test",
        "identity": {
            "issuer": "http://127.0.0.1:8080/realms/acceptance",
            "client_id": "resources",
            "owner_subject": "00000000-0000-0000-0000-000000000001",
            "client_secret_file": str(secret),
            "admin_client_id": "owner-lookup",
            "admin_client_secret_file": str(admin_secret),
        },
    }))
    monkeypatch.setattr(sys, "argv", [
        "verify_native_celery_job", "--t-tl-window", "2024-02-19", "2024-02-21",
        "--root", str(tmp_path / "run"), "--broker", "amqp://127.0.0.1",
        "--couch-url", "http://127.0.0.1:5984", "--credentials-file", str(credentials),
    ])
    monkeypatch.setattr(verifier, "_build_strategy_job_isolated", lambda *_: ({"run_spec": {}}, {}, {}, []))
    requests = []

    def open_couch(request, *, timeout):
        requests.append((request.get_method(), request.selector))
        return io.BytesIO(b'{"ok":true}')

    def fail_to_start(_):
        raise RuntimeError("isolated Job DB setup failed")

    monkeypatch.setattr(verifier.urllib.request, "urlopen", open_couch)
    monkeypatch.setattr(sqlite, "JobRepository", fail_to_start)
    with pytest.raises(RuntimeError, match="isolated Job DB setup failed"):
        verifier.main()
    (create, database), (delete, removed) = requests
    assert create == "PUT" and database.startswith("/acceptance_")
    assert (delete, removed) == ("DELETE", database)


def test_native_worker_receipts_only_compare_equivalent_frozen_runs():
    from types import SimpleNamespace

    from tests.benchmarks.verify_native_celery_job import replay_comparison, verify_replay_comparison

    settings = {"factor_mode": "incremental", "initial_capital_major": "1000"}
    run = {"configuration": {"analyses": {"backtest": {"execution": {
        "nautilus_contract": {"settings": settings},
    }}}}}
    result = {"source_inputs": [{"source_sha256": "same-data"}], "market_inputs_sha256": "market", "bars": 10}
    verification = SimpleNamespace(
        orders_sha256="orders", fills_sha256="fills", portfolio_equity={"sha256": "equity"},
    )
    reference = {
        "status": "succeeded",
        "factor_mode": "incremental",
        "execution_comparison": replay_comparison(run, result, verification),
    }
    assert settings["factor_mode"] == "incremental"
    settings["factor_mode"] = "precomputed"
    comparison = replay_comparison(run, result, verification)
    verify_replay_comparison(reference, comparison, "precomputed")
    with pytest.raises(AssertionError, match="other factor mode"):
        verify_replay_comparison(reference, comparison, "incremental")
    with pytest.raises(AssertionError, match="orders_sha256"):
        verify_replay_comparison(reference, {**comparison, "orders_sha256": "changed"}, "precomputed")
    with pytest.raises(AssertionError, match="market_inputs_sha256"):
        verify_replay_comparison(reference, {**comparison, "market_inputs_sha256": "changed"}, "precomputed")
    legacy_comparison = dict(reference["execution_comparison"])
    legacy_comparison.pop("market_inputs_sha256")
    verify_replay_comparison(
        {**reference, "execution_comparison": legacy_comparison, "result": result},
        comparison, "precomputed",
    )
    settings["initial_capital_major"] = "2000"
    with pytest.raises(AssertionError, match="configuration_sha256"):
        verify_replay_comparison(reference, replay_comparison(run, result, verification), "precomputed")
