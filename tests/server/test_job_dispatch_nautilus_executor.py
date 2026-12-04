from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest


from server.jobs.artifacts import resolve_artifact_path
from server.jobs.assurance import canonical_hash
from server.jobs.dispatch import DispatchMessage, DispatchOutbox
from server.jobs.dispatch.worker import DispatchWorker
from server.jobs.models import JobRecord
from server.jobs.repository.sqlite import JobRepository
from server.jobs.states import JobStatus
from server.services.nautilus_bridge.job_executor import NautilusJobExecutor
from server.services.research_run_identity import hash_run_spec


def test_queued_job_runs_through_nautilus_executor_adapter(tmp_path):
    run_spec = {"run_spec_version": 10}
    plan = {"plan_version": 1, "kind": "backtest"}
    job_spec = {"owner": "owner", "run_spec": run_spec}
    repository = JobRepository(tmp_path / "jobs.db")
    record = JobRecord(
        job_id="job-nautilus-queue",
        run_id="run-nautilus-queue",
        owner="owner",
        workspace_id="workspace",
        kind="backtest",
        status=JobStatus.SUBMITTED,
        owner_issuer="https://identity.example/realms/research",
        owner_subject="owner-subject",
        deployment_id="local-feature",
        service_port=8001,
        runner_path="server.services.nautilus_bridge.job_executor:execute_nautilus_job",
        job_spec=job_spec,
        run_spec_hash=hash_run_spec(run_spec),
        execution_plan=plan,
        execution_plan_hash=canonical_hash(plan),
    )
    repository.create(record)
    repository.transition(record.job_id, JobStatus.PLANNING)
    repository.transition(record.job_id, JobStatus.QUEUED)
    outbox = DispatchOutbox(tmp_path / "jobs.db")
    message = outbox.get((record.job_id, 1)).message

    calls = []

    def runner(payload, sink, cancel_event):
        calls.append(payload)
        sink.emit_progress(1, 2, "event_replay", percent=50.0)
        sink.emit_result({"success": True, "orders": 3})

    worker = DispatchWorker(repository)
    result = worker.execute(message, NautilusJobExecutor(runner))
    assert result["status"] == "succeeded"
    assert len(calls) == 1
    terminal = repository.require(record.job_id)
    assert terminal.status is JobStatus.SUCCEEDED
    assert terminal.result_summary == {"success": True, "orders": 3}
    assert repository.progress(record.job_id, 1)["percent"] == 100.0


@pytest.mark.parametrize(("historical_singleton", "save_factor_series", "interrupt_registration"), [
    (True, False, False),
    (False, False, False),
    (False, True, False),
    (False, True, True),
])
def test_real_strategy_replay_runs_through_dispatch_worker(
    tmp_path, monkeypatch, historical_singleton, save_factor_series, interrupt_registration,
):
    from tests.nautilus_strategy_job_fixture import strategy_job_inputs

    job_spec, plan, _ = strategy_job_inputs(tmp_path, monkeypatch)
    if historical_singleton:
        plan["strategy"], = plan.pop("strategy_families")
    run_spec = job_spec["run_spec"]
    if save_factor_series:
        run_spec["output_requests"] = [*run_spec["output_requests"], "backtest_factor_series"]
    repository = JobRepository(tmp_path / "jobs.db")
    record = JobRecord(
        job_id="job-nautilus-replay", run_id="run-nautilus-replay",
        owner="owner", workspace_id="workspace", kind="backtest",
        status=JobStatus.SUBMITTED,
        owner_issuer="https://identity.example/realms/research",
        owner_subject="owner-subject", deployment_id="local-feature",
        service_port=8001,
        runner_path="server.services.nautilus_bridge.job_executor:execute_nautilus_job",
        job_spec={"owner": "owner", **job_spec},
        run_spec_hash=hash_run_spec(run_spec),
        execution_plan=plan, execution_plan_hash=canonical_hash(plan),
    )
    repository.create(record)
    repository.transition(record.job_id, JobStatus.PLANNING)
    repository.transition(record.job_id, JobStatus.QUEUED)
    message = DispatchOutbox(tmp_path / "jobs.db").get((record.job_id, 1)).message

    if interrupt_registration:
        with repository._connection() as conn:
            conn.execute("""
                CREATE TRIGGER fail_factor_manifest BEFORE INSERT ON research_job_artifacts
                WHEN NEW.name='factor_series_manifest.json'
                BEGIN SELECT RAISE(ABORT, 'test registration failure'); END
            """)

    result = DispatchWorker(repository).execute(message, NautilusJobExecutor())
    terminal = repository.require(record.job_id)
    if interrupt_registration:
        assert terminal.status is JobStatus.FAILED
        assert "test registration failure" in terminal.error["message"]
        assert not repository.list_artifacts(job_id=record.job_id, owner=record.owner)
        return
    assert result["status"] == "succeeded", terminal.error
    assert terminal.status is JobStatus.SUCCEEDED
    assert terminal.execution_plan == plan
    assert terminal.result_summary["bars"] == 16
    assert terminal.result_summary["orders"] > 0
    assert "reports_dir" not in terminal.result_summary
    artifacts = {
        item["name"]: item for item in repository.list_artifacts(
            job_id=record.job_id, owner=record.owner,
        )
    }
    receipt_metadata = artifacts.pop("nautilus_receipt.json")
    assert receipt_metadata["content_type"] == "application/json"
    receipt_path = resolve_artifact_path(
        receipt_metadata["relative_path"], expected_hash=receipt_metadata["content_hash"],
    )
    assert receipt_path.parent.parent.name == record.job_id
    assert not (receipt_path.parent.parent / ".nautilus-replay-scratch" / "work").exists()
    receipt = json.loads(receipt_path.read_text())
    assert receipt == terminal.result_summary["reports"]
    if save_factor_series:
        for name in ("factor_series.jsonl.gz", "factor_series_manifest.json"):
            factor = artifacts.pop(name)
            factor_path = resolve_artifact_path(
                factor["relative_path"], expected_hash=factor["content_hash"],
            )
            assert factor_path.parent == receipt_path.parent.with_name(
                f"{receipt_path.parent.name}-factors",
            )
    assert set(artifacts) == {"orders.csv", "fills.csv"}
    assert set(artifacts) == {item["name"] for item in receipt["artifacts"]}
    for item in receipt["artifacts"]:
        artifact = artifacts[item["name"]]
        assert artifact["size_bytes"] == item["size_bytes"]
        assert artifact["content_hash"] == item["sha256"]
        with resolve_artifact_path(artifact["relative_path"]).open("rb") as handle:
            assert hashlib.file_digest(handle, "sha256").hexdigest() == item["sha256"]


@pytest.mark.parametrize("bound", [False, True])
@pytest.mark.parametrize(("frozen_budget", "effective_budget"), [
    (None, 128), (64, 64), (256, 128), (True, None), (0, None),
])
def test_formal_job_stages_frozen_products_instead_of_prebuilt_catalog(
    tmp_path, monkeypatch, bound, frozen_budget, effective_budget,
):
    from server.services.nautilus_bridge.job_executor import _StrategyRunner

    product = "Product/Futures/ContinuousSeries/_products/T.CFE::primary_raw"
    run_spec = {"configuration": {
        "shared": {"product_selections": {"scope": {"paths": [product]}}},
        "analyses": {"backtest": {
            "groups": [{"id": "strategy", "product_scope_ref": "scope"}],
            "execution": {"nautilus_contract": {
                "settings": {"data_source_ref": "LocalCNFuturesContractMIN1"},
                "source_adapter": {"frequency": "MIN1", "adapter_id": "frozen-adapter"},
            }},
        }},
    }}
    binding = {
        "target": {"manager_id": "manager", "node_id": "node"},
        "inputs": [{"runtime_adapter": {"frequency": "MIN1"}}],
    } if bound else {}
    record = SimpleNamespace(
        job_id="old-plan", attempt=2, owner="owner",
        job_spec={"execution_binding": binding, "run_spec": run_spec},
        execution_plan={"resolved": {
            "catalog_inputs": {"T": {"catalog_dir": "/outside/catalog-root"}},
            "max_input_bars": frozen_budget,
            "catalog_staging": [{"role": "execution", "paths": ["/obsolete"]}],
            "source_adapter": {"member_key": "stale-member", "frequency": "DAY1"},
        }},
    )
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path))
    monkeypatch.setenv("TR_MAX_INPUT_BARS", "128")
    captured = []

    def replay(*, plan, **kwargs):
        captured.append(plan)
        return {"bars": 1}

    monkeypatch.setattr(
        "server.services.nautilus_bridge.replay.run_spec.run_strategy_family_run_spec", replay,
    )
    results, errors = [], []
    _StrategyRunner(record, SimpleNamespace(repository=object()))(
        {}, SimpleNamespace(
            emit_result=results.append,
            emit_error=lambda message, **_: errors.append(message),
        ), None,
    )
    if effective_budget is None:
        assert not results and not captured
        assert len(errors) == 1 and "frozen Bar input budget" in errors[0]
        return
    assert not errors
    assert results == [{"bars": 1}]
    plan, = captured
    assert "catalog_inputs" not in plan
    assert plan["max_input_bars"] == effective_budget
    assert record.execution_plan["resolved"]["max_input_bars"] == frozen_budget
    assert record.execution_plan["resolved"]["catalog_staging"] == [
        {"role": "execution", "paths": ["/obsolete"]},
    ]
    if bound:
        assert plan["execution_binding"] == binding
        assert plan["source_adapter"] == {"frequency": "MIN1"}
    else:
        assert "execution_binding" not in plan
        assert plan["source_adapter"] == {
            "member_key": "LocalCNFuturesContractMIN1",
            "frequency": "MIN1", "adapter_id": "frozen-adapter",
        }
    assert [(item["role"], item["paths"]) for item in plan["catalog_staging"]] == [
        ("signal", [product]), ("execution", [product]),
    ]


def test_durable_job_never_opens_prebuilt_catalog_without_frozen_scope(tmp_path, monkeypatch):
    from server.services.nautilus_bridge.job_executor import _StrategyRunner

    record = SimpleNamespace(
        job_id="old-path-only", attempt=1, owner="owner",
        job_spec={"run_spec": {"configuration": {
            "shared": {"product_selections": {}}, "analyses": {"backtest": {}},
        }}},
        execution_plan={"catalog_inputs": {"T": {"catalog_dir": str(tmp_path / "untrusted")}}},
    )
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.setattr(
        "server.services.nautilus_bridge.replay.run_spec.run_strategy_family_run_spec",
        lambda **_: pytest.fail("a path-only Job must never enter the native replay runner"),
    )
    errors = []
    _StrategyRunner(record, SimpleNamespace(repository=object()))(
        {}, SimpleNamespace(emit_error=lambda message, **_: errors.append(message)), None,
    )
    assert len(errors) == 1
    assert "requires frozen signal and execution product scopes" in errors[0]
