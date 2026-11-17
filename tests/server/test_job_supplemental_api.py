from __future__ import annotations

import hashlib
import time

import orjson
import pytest
from flask import Flask, g, session

import settings as Settings
from server.jobs.models import JobRecord
from server.jobs.repository import JobRepository
from server.jobs.states import JobStatus
from server.modules.research import research_bp


def test_supplemental_adapters_are_owned_by_job_domain():
    import importlib

    from server.jobs.supplemental.registry import adapter

    for kind in (
        "custom_python_analysis",
        "report_output_generation",
    ):
        assert adapter(kind).kind == kind
    with pytest.raises(ValueError, match="unsupported supplemental kind"):
        adapter("backtest_strategy_analysis")
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(
            "server.modules.research.supplemental.backtest_strategy_analysis"
        )


ISSUER = "https://identity.invalid/realms/traderesearch"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", tmp_path / "jobs.sqlite")
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    _parent(JobRepository(), tmp_path / "artifacts")
    app = Flask(__name__)
    app.secret_key = "supplemental"
    app.register_blueprint(research_bp)

    @app.before_request
    def bind_verified_session():
        if session.get("manager_gateway_public_jobs"):
            return
        g.keycloak_user_session = {
            "username": "alice", "keycloak_issuer": ISSUER, "keycloak_subject": "alice-id",
        }
        g.keycloak_access_token = "verified-test-token"
        g.manager_admission_verified = True

    return app.test_client()


def _parent(repository: JobRepository, root) -> None:
    repository.create(JobRecord(
        job_id="parent-1", run_id="run-1", owner="alice",
        owner_issuer=ISSUER, owner_subject="alice-id",
        workspace_id="workspace-1", kind="backtest",
        status=JobStatus.SUBMITTED, deployment_id="test",
        job_spec={"run_spec": {"schema_version": 1}},
        run_spec_hash="run-spec-hash", created_at=time.time(),
    ))
    repository.transition("parent-1", JobStatus.PLANNING)
    repository.set_execution_plan(
        "parent-1", plan={"runner": "test"}, notices=[],
        requires_confirmation=False,
    )
    repository.transition("parent-1", JobStatus.RUNNING)
    source = {
        "artifact_version": 1,
        "strategies": {
            "strategy-1": {
                "identity": {
                    "strategy_id": "strategy-1", "group_index": 0,
                    "product_path_selection_id": "products-1",
                    "strategy_configuration_id": "config-1",
                },
                "result_group": {
                    "strategy_id": "strategy-1", "metrics_key": "strategy-1",
                    "timestamps": [1704067200000, 1704153600000],
                    "total_equity": [100.0, 101.0],
                },
                "position_curve": {}, "notional_curve": {},
                "margin_curve": {}, "fill_turnover": {},
            },
        },
        "metrics": {"strategy-1": {"Total Return": 0.01}},
        "detail_context": {},
    }
    raw = orjson.dumps(source)
    target = root / "parent-1" / "strategy-analysis-source.json"
    target.parent.mkdir(parents=True)
    target.write_bytes(raw)
    repository.record_artifact(
        job_id="parent-1", name="strategy_analysis_source",
        relative_path="parent-1/strategy-analysis-source.json",
        content_type="application/json",
        content_hash=hashlib.sha256(raw).hexdigest(), size_bytes=len(raw),
    )
    repository.transition(
        "parent-1", JobStatus.SUCCEEDED, result_summary={"success": True},
    )


def test_supplemental_routes_create_single_flight_and_page(client):
    from server.jobs.dispatch.celery_app import execute_dispatch_payload
    from server.jobs.dispatch.executor_app import executor
    from server.jobs.dispatch.outbox import DispatchOutbox
    from tests.server.test_ic_result_semantic_tabs import _result_with_cached_ic_categories

    repository = JobRepository()
    repository.create(JobRecord(
        job_id="ic-parent", run_id="ic-run", owner="alice",
        owner_issuer=ISSUER, owner_subject="alice-id", workspace_id="workspace-1",
        kind="ic", status=JobStatus.RUNNING, deployment_id="test",
        job_spec={"run_spec": {"schema_version": 1}},
    ))
    repository.transition(
        "ic-parent", JobStatus.SUCCEEDED, result_summary=_result_with_cached_ic_categories(),
    )
    path = "/api/jobs/ic-parent/supplementals"
    request = {"kind": "report_output_generation", "params": {"output_requests": ["ic_series"]}}
    created = client.post(path, json=request, environ_overrides={"SERVER_PORT": "8141"})
    duplicate = client.post(path, json=request, environ_overrides={"SERVER_PORT": "8141"})
    listed = client.get(path, query_string={"search": "report_output", "limit": 10})

    assert created.status_code == 201, created.get_json()
    assert duplicate.status_code == 202
    assert created.get_json()["job"]["status"] == "queued"
    assert duplicate.get_json()["job"]["job_id"] == created.get_json()["job"]["job_id"]
    payload = listed.get_json()
    assert payload["total"] == 1
    assert payload["jobs"][0]["supplemental_kind"] == "report_output_generation"
    assert payload["jobs"][0]["target"]["outputs"] == [
        {"name": "ic_series", "label": "IC 序列", "label_en": "IC time series"},
    ]
    child_id = created.get_json()["job"]["job_id"]
    dispatch = DispatchOutbox(Settings.CACHE_DB_PATH).get((child_id, 1))
    assert dispatch.message.service_port == 8141
    outcome = execute_dispatch_payload(
        dispatch.message.to_dict(), executor=executor, repository=repository,
        target_deployment=dispatch.message.deployment_id, target_port=8141,
    )
    child = repository.require(child_id)
    assert outcome["status"] == "succeeded", child.error
    assert child.result_summary["output_requests"] == ["ic_series"]
    names = {item["name"] for item in repository.list_artifacts(job_id=child_id, owner="alice")}
    assert {"ic_series_data", "ic_series_report", "ic_series_receipt"} <= names
    assert "ic_statistics_data" not in names


def test_queued_report_payload_validates_before_reading_legacy_backtest_source():
    from types import SimpleNamespace

    from server.jobs.supplemental.report_output_generation import execute

    cancel = SimpleNamespace(is_set=lambda: False)
    with pytest.raises(ValueError, match="requires one of analyses: backtest"):
        execute({"output_requests": ["equity_curve"], "sources": {"result": {}}}, None, cancel)


def test_retired_strategy_analysis_preserves_saved_results(client):
    repository = JobRepository()
    repository.create(JobRecord(
        job_id="saved-analysis", run_id="run-1", owner="alice",
        owner_issuer=ISSUER, owner_subject="alice-id", workspace_id="workspace-1",
        kind="backtest", status=JobStatus.RUNNING, deployment_id="test",
        job_role="supplemental", parent_job_id="parent-1",
        supplemental_kind="backtest_strategy_analysis",
        supplemental_identity="saved-strategy-identity",
        job_spec={"supplemental_payload": {"analysis_tab": "overview", "strategy_id": "strategy-1"}},
    ))
    artifact_name = "strategy-analysis--strategy-strategy-1--overview"
    repository.transition("saved-analysis", JobStatus.SUCCEEDED, result_summary={"artifact_name": artifact_name})
    from server.jobs.artifacts import artifact_root, load_json_artifact

    report = {"summary": {"Total Return": 0.01}}
    raw = orjson.dumps(report)
    relative = "parent-1/saved-strategy-overview.json"
    (artifact_root() / relative).write_bytes(raw)
    repository.record_derived_artifact(
        job_id="parent-1", name=artifact_name, relative_path=relative,
        content_type="application/json", content_hash=hashlib.sha256(raw).hexdigest(),
        size_bytes=len(raw),
    )
    path = "/api/jobs/parent-1/supplementals"
    saved = client.get(path + "/saved-analysis")
    assert saved.status_code == 200, saved.get_json()
    assert saved.get_json()["result_summary"]["artifact_name"] == (
        "strategy-analysis--strategy-strategy-1--overview"
    )
    assert saved.get_json()["recoverable"] is False
    assert client.get(path).get_json()["total"] == 1
    artifacts = client.get("/api/jobs/parent-1/artifacts").get_json()["artifacts"]
    stored, = (item for item in artifacts if item["name"] == artifact_name)
    assert load_json_artifact(relative, stored["content_hash"]) == report
    response = client.post(path, json={
        "kind": "backtest_strategy_analysis", "params": {"strategy_id": "strategy-1"},
    })
    assert response.status_code == 400
    assert client.get(path).get_json()["total"] == 1


def test_visitor_cannot_submit_supplemental(client):
    with client.session_transaction() as session:
        session["username"] = "visitor:test"
        session["manager_gateway_public_jobs"] = True

    response = client.post("/api/jobs/parent-1/supplementals", json={
        "kind": "backtest_strategy_analysis", "params": {},
    })

    assert response.status_code == 403


def test_old_backtest_report_can_be_read_but_cannot_be_regenerated(client):
    from server.jobs.artifacts import artifact_root, load_json_artifact

    raw = orjson.dumps({"series": [{"values": [1, 2, 3]}]})
    relative = "parent-1/equity-curve-data.json"
    (artifact_root() / relative).write_bytes(raw)
    JobRepository().record_derived_artifact(
        job_id="parent-1", name="equity_curve_data", relative_path=relative,
        content_type="application/json", content_hash=hashlib.sha256(raw).hexdigest(),
        size_bytes=len(raw),
    )
    response = client.post("/api/jobs/parent-1/supplementals", json={
        "kind": "report_output_generation",
        "params": {"output_requests": ["equity_curve"]},
    })
    assert response.status_code == 400
    assert "unavailable for parent kind backtest" in response.get_json()["error"]
    assert client.get("/api/jobs/parent-1/supplementals").get_json()["total"] == 0
    artifacts = client.get("/api/jobs/parent-1/artifacts").get_json()["artifacts"]
    saved, = (item for item in artifacts if item["name"] == "equity_curve_data")
    assert load_json_artifact(relative, saved["content_hash"]) == {"series": [{"values": [1, 2, 3]}]}


def test_native_backtest_does_not_enqueue_historical_report_builders(client):
    from server.services.nautilus_bridge.job_executor import NAUTILUS_BACKTEST_RUNNER_PATH
    from server.services.research_run_identity import NAUTILUS_RUN_SPEC_VERSION

    repository = JobRepository()
    parent = repository.create(JobRecord(
        job_id="native-parent", run_id="native-run", owner="alice",
        owner_issuer=ISSUER, owner_subject="alice-id",
        workspace_id="workspace-1", kind="backtest",
        status=JobStatus.SUBMITTED, deployment_id="test",
        runner_path=NAUTILUS_BACKTEST_RUNNER_PATH,
        job_spec={"run_spec": {"run_spec_version": NAUTILUS_RUN_SPEC_VERSION}},
    ))
    repository.transition(parent.job_id, JobStatus.PLANNING)
    repository.set_execution_plan(
        parent.job_id, plan={"kind": "nautilus_strategy_family"}, notices=[],
        requires_confirmation=False,
    )
    repository.transition(parent.job_id, JobStatus.RUNNING)
    repository.transition(parent.job_id, JobStatus.SUCCEEDED, result_summary={"success": True})

    response = client.post(f"/api/jobs/{parent.job_id}/supplementals", json={
        "kind": "report_output_generation", "params": {"output_requests": ["equity_curve"]},
    })

    assert response.status_code == 400, response.get_json()
    assert "unavailable for parent kind backtest" in response.get_json()["error"]
    assert client.get(f"/api/jobs/{parent.job_id}/supplementals").get_json()["total"] == 0



def test_custom_analysis_snapshots_keep_each_version(client, monkeypatch):
    from server.jobs.artifacts import resolve_artifact_path
    from server.jobs.dispatch.celery_app import execute_dispatch_payload
    from server.jobs.dispatch.executor_app import executor
    from server.jobs.dispatch.outbox import DispatchOutbox

    monkeypatch.setattr(
        "server.jobs.supplemental.custom_python_analysis.run_custom_python",
        lambda source, _: {"result": source, "logs": []},
    )
    repository = JobRepository()
    repository.create(JobRecord(
        job_id="custom-parent", run_id="run-custom", owner="alice",
        owner_issuer=ISSUER, owner_subject="alice-id",
        workspace_id="workspace-1", kind="backtest", status=JobStatus.RUNNING,
        deployment_id="test", job_spec={"run_spec": {"schema_version": 1}},
    ))
    repository.transition("custom-parent", JobStatus.SUCCEEDED, result_summary={"success": True})
    base = "/api/jobs/custom-parent"
    created = client.post(f"{base}/custom-analyses", json={
        "title": "Analysis", "source": "result = 1",
    })
    assert created.status_code == 201
    original = created.get_json()["analysis"]
    tab = original["tab_id"]
    listed = client.get(f"{base}/custom-analyses").get_json()
    assert listed["can_manage"] is True and listed["can_run"] is True
    assert listed["analyses"][0] == original
    request = {"kind": "custom_python_analysis", "params": {
        "tab_id": tab, "expected_updated_at": original["updated_at"],
    }}

    def submit():
        return client.post(
            f"{base}/supplementals", json=request, environ_overrides={"SERVER_PORT": "8141"},
        )

    first_response = submit()
    assert first_response.status_code == 201, first_response.get_json()
    first_id = first_response.get_json()["job"]["job_id"]
    change = client.patch(f"{base}/custom-analyses/{tab}", json={
        "source": "result = 2", "expected_updated_at": original["updated_at"],
    })
    assert change.status_code == 200
    stale = client.patch(f"{base}/custom-analyses/{tab}", json={
        "source": "result = 3", "expected_updated_at": original["updated_at"],
    })
    assert stale.status_code == 409 and stale.get_json()["code"] == "custom_analysis_changed"
    assert submit().status_code == 409
    request["params"]["expected_updated_at"] = change.get_json()["analysis"]["updated_at"]
    assert submit().status_code == 409  # the previous source version is still queued

    dispatch = DispatchOutbox(Settings.CACHE_DB_PATH).get((first_id, 1))
    outcome = execute_dispatch_payload(
        dispatch.message.to_dict(), executor=executor, repository=repository,
        target_deployment=dispatch.message.deployment_id, target_port=8141,
    )
    first = repository.require(first_id)
    assert outcome["status"] == "succeeded", first.error
    assert first.result_summary["title"] == "Analysis"
    result = repository.load_artifact(
        job_id=first_id, owner="alice", name=first.result_summary["artifact_name"],
    )
    assert result is not None
    path = resolve_artifact_path(result["relative_path"], expected_hash=result["content_hash"])
    assert orjson.loads(path.read_bytes())["result"] == "result = 1"


    second_response = submit()
    assert second_response.status_code == 201, second_response.get_json()
    second = repository.require(second_response.get_json()["job"]["job_id"])
    first_snapshot = first.job_spec["supplemental_payload"]
    second_snapshot = second.job_spec["supplemental_payload"]
    assert first_snapshot["source_artifact_name"] != second_snapshot["source_artifact_name"]
    for snapshot, source in ((first_snapshot, "result = 1"), (second_snapshot, "result = 2")):
        path = resolve_artifact_path(
            snapshot["source_relative_path"], expected_hash=snapshot["source_content_hash"],
        )
        assert path.read_text() == source
