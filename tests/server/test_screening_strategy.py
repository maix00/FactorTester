"""Normal schema/configuration -> frozen source -> default worker decisions."""

from copy import deepcopy
import json
from pathlib import Path
import os
import pytest
from server.services.screening_strategy_templates import (
    screening_catalog,
    normalize_binding,
    REVISION,
)
from server.services.screening_strategy_runs import (
    freeze_configuration,
    validate_frozen,
)
from server.services.screening_strategy_runner import execute

PROVIDER = Path(
    os.environ.get(
        "TR_SCREENING_TEST_PROVIDER_ROOT",
        str(Path.home() / ".hermes/workspace/fund_scraper"),
    )
)
VERSION = "48bcd86f688871c3e742"


def configuration(**changes):
    template = screening_catalog()["items"][0]
    params = {
        f["key"]: f["default"]
        for f in template["configuration_schema"]["fields"]
        if "default" in f
    }
    params.update(
        source_snapshot_ref="fund-product:" + VERSION,
        decision_at="2026-12-04T12:30:00+08:00",
    )
    params.update(changes)
    return dict(
        configuration_id="configuration:screening",
        revision=1,
        fingerprint="frozen-test",
        payload=dict(
            schema_version=3,
            shared={"factors": []},
            ui={},
            analyses={
                "screening": {
                    "strategy_bindings": [
                        dict(
                            binding_id="binding:screening",
                            strategy_id="screening:test",
                            template_ref=template["template_ref"],
                            revision_ref=REVISION,
                            parameters=params,
                        )
                    ]
                }
            },
        ),
    )


@pytest.fixture
def frozen(monkeypatch):
    if not (
        PROVIDER / "out/research/fund_product/versions" / VERSION / "monitor.json"
    ).is_file():
        pytest.skip("real private source fixture is not installed on this device")
    monkeypatch.setenv("TR_SCREENING_PROVIDER_ROOT", str(PROVIDER))
    monkeypatch.setenv("TR_SCREENING_PROVIDER_OWNER", "local-research")
    return freeze_configuration(configuration(), "local-research")


def test_schema_and_invalid_cross_component_parameters():
    c = configuration()
    b = c["payload"]["analyses"]["screening"]["strategy_bindings"][0]
    normalized = normalize_binding(b)
    assert len(normalized["components"]) == 6
    assert not b.get("factor_bindings") and not b.get("product_group_ref")
    for key, value in [
        ("observe__fraction", 0.5),
        ("rank__revision", "operational-events.v1"),
        ("capacity__fraction", True),
        ("capacity__fraction", float("nan")),
        ("capacity__fraction", 0),
    ]:
        bad = deepcopy(b)
        bad["parameters"][key] = value
        with pytest.raises(ValueError):
            normalize_binding(bad)
    bad = deepcopy(b)
    bad["factor_bindings"] = {"signal": "dummy"}
    with pytest.raises(ValueError):
        normalize_binding(bad)


def test_real_default_matches_existing_independent_pool_and_source_unchanged(frozen):
    path = PROVIDER / "out/research/fund_product/versions" / VERSION
    before = (path / "receipt.json").read_bytes()
    result = execute(frozen)
    previous = json.loads((path / "pools.json").read_bytes())["scenarios"][
        "diversified"
    ]["arms"]["direct_watch"]
    assert (
        result["state_counts"]
        == previous["state_counts"]
        == dict(base=141, selected=149, watch=3607, excluded=0)
    )
    assert result["target_products"] == previous["target_products"]
    assert {m["product_ref"]: m["pool"] for m in result["members"]} == {
        p: s["pool"] for p, s in previous["states"].items()
    }
    assert len(result["members"]) == 3897
    assert (
        not result["orders"]
        and not result["orders_emitted"]
        and not result["qualification_certified"]
    )
    assert all(m["evidence_refs"] for m in result["members"])
    assert (path / "receipt.json").read_bytes() == before


def test_parameter_change_and_immutable_retry(frozen, monkeypatch):
    first = execute(frozen)
    monkeypatch.setenv("TR_SCREENING_PROVIDER_ROOT", "/no-longer-installed")
    # Frozen execution never reopens mutable configuration, catalog latest or source files.
    from server.services import screening_strategy_templates as templates

    monkeypatch.setattr(
        templates, "_TEMPLATE", dict(revision_ref="later-unrelated-revision")
    )
    assert execute(frozen) == first
    changed = deepcopy(frozen)
    p = changed["strategy_plan"][0]["parameters"]
    p["capacity__fraction"] = 0.25
    raw = {
        k: v
        for k, v in changed["strategy_plan"][0].items()
        if k
        in ["binding_id", "strategy_id", "template_ref", "revision_ref", "parameters"]
    }
    changed["strategy_plan"] = [normalize_binding(raw)]
    changed["configuration"]["analyses"]["screening"]["strategy_bindings"] = [raw]
    second = execute(changed)
    assert second["state_counts"]["selected"] < first["state_counts"]["selected"]
    assert second["state_counts"]["watch"] == first["state_counts"]["watch"]
    assert execute(frozen) == first
    bad = deepcopy(frozen)
    bad["screening_input"]["monitor"]["rows"][0]["current_comparable"] = True
    with pytest.raises(ValueError, match="hash"):
        execute(bad)
    bad = deepcopy(frozen)
    bad["strategy_plan"][0]["revision_ref"] = "latest"
    with pytest.raises(ValueError, match="revision"):
        execute(bad)


@pytest.mark.parametrize("retention", ["summary", "full"])
def test_real_default_worker_job_and_persisted_readback(
    frozen, tmp_path, monkeypatch, retention
):
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    from server.jobs.dispatch.executor_app import executor
    from server.jobs.dispatch.worker import DispatchWorker
    from server.jobs.dispatch.contract import DispatchMessage
    from server.jobs.models import JobRecord
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.states import JobStatus
    from server.services.screening_strategy_runs import build_execution_plan
    from server.services.research_run_identity import hash_run_spec

    repo = JobRepository(tmp_path / "jobs.db")
    artifact_registrations = []
    original_record_artifact = repo.record_artifact

    def record_artifact(**kwargs):
        artifact_registrations.append(kwargs["name"])
        return original_record_artifact(**kwargs)

    monkeypatch.setattr(repo, "record_artifact", record_artifact)
    h = hash_run_spec(frozen)
    payload = {"run_spec": frozen, "_owner": "local-research"}
    plan = build_execution_plan(payload)
    assert not plan["requires_confirmation"] and not plan["resolved"]["orders_allowed"]
    job = repo.create(
        JobRecord(
            job_id="screening-real",
            retention_mode=retention,
            run_id="screening-frozen",
            workspace_id="screening",
            owner="local-research",
            owner_issuer="urn:isolated-test",
            owner_subject="fixture-local-research-not-keycloak-validated",
            kind="screening",
            status=JobStatus.SUBMITTED,
            deployment_id="isolated-local",
            service_port=8001,
            run_spec_hash=h,
            runner_path="server.services.screening_strategy_runner:run_screening",
            job_spec=payload,
        )
    )
    message = DispatchMessage(
        job.job_id, 1, job.deployment_id, h, job.job_spec_hash, 8001
    )
    assert repo.claim_planning(job.job_id, 1)
    from server.jobs.dispatch.celery_app import execute_plan_payload

    assert (
        execute_plan_payload(message.to_dict(), repository=repo)["status"] == "planned"
    )
    outcome = DispatchWorker(repo).execute(message, executor)
    assert outcome["status"] == "succeeded"
    assert repo.progress(job.job_id, 1)["percent"] == 100.0
    assert artifact_registrations == ["result"]
    assert len(list((tmp_path / "artifacts").rglob("*.json"))) == 1
    stored = JobRepository(tmp_path / "jobs.db").require(
        job.job_id, owner="local-research"
    )
    assert stored.result_summary["state_counts"]["selected"] == 149
    assert (
        stored.result_summary["member_count"] == 3897
        and stored.result_summary["orders"] == []
    )
    from server.jobs.artifacts import load_json_artifact

    a = next(
        a
        for a in repo.list_artifacts(job_id=job.job_id, owner="local-research")
        if a["name"] == "result"
    )
    full = load_json_artifact(a["relative_path"], a["content_hash"])
    assert (
        len(full["members"]) == 3897 and len(json.dumps(stored.result_summary)) < 4096
    )
    import settings

    monkeypatch.setattr(settings, "CACHE_DB_PATH", tmp_path / "jobs.db")
    next_configuration = configuration(decision_at="2026-12-04T13:30:00+08:00")
    next_configuration["payload"]["analyses"]["screening"]["previous_job_id"] = (
        job.job_id
    )
    next_spec = freeze_configuration(next_configuration, "local-research")
    assert (
        next_spec["screening_input"]["previous_job_ref"]["decision_sha256"]
        == full["decision_sha256"]
    )
    restored = execute(next_spec)
    assert all(m["previous_pool"] is not None for m in restored["members"])
    assert not any(m["held_before"] for m in restored["members"])
    assert restored["state_counts"] == full["state_counts"]
    assert DispatchWorker(repo).execute(message, executor)["status"] == "duplicate"
    (tmp_path / "readable-result.json").write_text(json.dumps(full, ensure_ascii=False))


def test_ordinary_saved_configuration_parameter_edit_and_run_freeze(
    frozen, tmp_path, monkeypatch
):
    import settings
    from server.services import research_configurations, research_runs
    from server.modules.research.research_jobs import (
        _prepare_local_research_run_request,
    )

    monkeypatch.setattr(settings, "CACHE_DB_PATH", tmp_path / "normal-runs.db")
    owner = "local-research"
    workspace = "screening-normal-config"
    c = research_configurations.create_workspace_configuration(
        owner=owner, workspace_id=workspace, payload=configuration()["payload"]
    )
    request = dict(
        workspace_id=workspace,
        configuration_revision=c["revision"],
        analyses=["screening"],
    )
    prepared = _prepare_local_research_run_request(request, owner=owner)
    assert not prepared["run_spec"].get("trial_binding")
    run = research_runs.create_run(
        owner=owner,
        workspace_id=workspace,
        configuration_id=c["configuration_id"],
        configuration_revision=c["revision"],
        run_spec=prepared["run_spec"],
    )
    old = execute(prepared["run_spec"])
    edited = deepcopy(c["payload"])
    edited["analyses"]["screening"]["strategy_bindings"][0]["parameters"][
        "capacity__fraction"
    ] = 0.25
    c2 = research_configurations.update_workspace_configuration(
        owner=owner,
        workspace_id=workspace,
        expected_revision=c["revision"],
        payload=edited,
    )
    second = _prepare_local_research_run_request(
        {**request, "configuration_revision": c2["revision"]}, owner=owner
    )
    assert (
        execute(second["run_spec"])["state_counts"]["selected"]
        < old["state_counts"]["selected"]
    )
    assert execute(prepared["run_spec"]) == old
    assert run["run_spec_hash"] != research_runs.hash_run_spec(second["run_spec"])


def test_source_owner_and_clock_rejection(frozen, monkeypatch):
    monkeypatch.setenv("TR_SCREENING_PROVIDER_OWNER", "another-owner")
    with pytest.raises(PermissionError):
        freeze_configuration(configuration(), "local-research")
    monkeypatch.setenv("TR_SCREENING_PROVIDER_OWNER", "local-research")
    with pytest.raises(ValueError, match="observation"):
        freeze_configuration(
            configuration(decision_at="2026-12-04T08:10:04.620013+08:00"),
            "local-research",
        )


def test_normal_http_run_submission_and_default_dispatch(frozen, tmp_path, monkeypatch):
    """Local identity fixture only; no claim of real Keycloak/AMQP acceptance."""
    from flask import Flask
    from types import SimpleNamespace
    import settings
    from server.modules.research import research_bp, research_jobs
    from server.services import research_configurations
    from server.jobs.models import SchedulingEntitlement
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.dispatch.contract import DispatchMessage
    from server.jobs.dispatch.celery_app import (
        execute_plan_payload,
        execute_dispatch_payload,
    )
    from server.jobs.dispatch.executor_app import executor

    monkeypatch.setattr(settings, "CACHE_DB_PATH", tmp_path / "http-screening.db")
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.setattr(research_jobs, "require_user", lambda: "local-research")
    monkeypatch.setattr(
        research_jobs, "entitlement_for_owner", lambda owner: SchedulingEntitlement()
    )
    monkeypatch.setattr(
        "server.identity.keycloak_authorization.keycloak_request_identity",
        lambda: SimpleNamespace(
            username="local-research",
            issuer="urn:isolated-test",
            subject="fixture-not-real-keycloak",
        ),
    )
    c = research_configurations.create_workspace_configuration(
        owner="local-research",
        workspace_id="http-screening",
        payload=configuration()["payload"],
    )
    app = Flask(__name__)
    app.secret_key = "isolated-test-only"
    app.register_blueprint(research_bp)
    with app.test_client() as client:
        response = client.post(
            "/api/runs",
            json=dict(
                workspace_id="http-screening",
                configuration_revision=c["revision"],
                analyses=["screening"],
            ),
        )
        assert response.status_code == 202, response.get_json()
        data = response.get_json()
        assert len(data["jobs"]) == 1
        repo = JobRepository()
        job = repo.require(data["jobs"][0]["job_id"], owner="local-research")
        message = DispatchMessage(
            job.job_id,
            1,
            job.deployment_id,
            job.run_spec_hash,
            job.job_spec_hash,
            job.service_port,
        )
        assert repo.claim_planning(job.job_id, 1)
        assert (
            execute_plan_payload(message.to_dict(), repository=repo)["status"]
            == "planned"
        )
        assert (
            execute_dispatch_payload(
                message.to_dict(), repository=repo, executor=executor
            )["status"]
            == "succeeded"
        )
        stored = repo.require(job.job_id, owner="local-research")
        assert stored.result_summary["member_count"] == 3897
        assert (
            stored.result_summary["orders"] == []
            and not stored.result_summary["orders_emitted"]
        )


def test_alternate_component_and_state_input_are_separate(
    frozen, tmp_path, monkeypatch
):
    from server.services.screening_strategy_source import digest

    alternative = deepcopy(frozen)
    raw = deepcopy(
        alternative["configuration"]["analyses"]["screening"]["strategy_bindings"][0]
    )
    raw["parameters"]["rank__revision"] = "drawdown.v1"
    raw["parameters"]["observe__revision"] = "data-only.v1"
    alternative["strategy_plan"] = [normalize_binding(raw)]
    alternative["configuration"]["analyses"]["screening"]["strategy_bindings"] = [raw]
    original = execute(frozen)
    second = execute(alternative)
    assert (
        second["components"]["rank"] == "drawdown.v1"
        and second["components"]["observe"] == "data-only.v1"
    )
    assert second["target_products"] != original["target_products"]
    assert second["state_counts"] == original["state_counts"]
    # A prior research state is independent of strategy parameters and never a holding.
    alternative["screening_input"]["previous_states"] = {
        m["product_ref"]: {k: v for k, v in m.items() if k != "product_ref"}
        for m in original["members"]
    }
    alternative["screening_input_sha256"] = digest(alternative["screening_input"])
    replay = execute(alternative)
    assert all(m["previous_pool"] is not None for m in replay["members"])
    assert (
        not any(m["held_before"] for m in replay["members"]) and replay["orders"] == []
    )


def test_screening_template_lookup_preserves_frozen_revision_and_copy():
    from server.services.screening_strategy_templates import REF, REVISION, screening_template
    value = screening_template(REF, REVISION)
    assert value["revision_ref"] == REVISION
    value["configuration_schema"]["fields"].clear()
    assert screening_template(REF)["configuration_schema"]["fields"]
    assert screening_template(REF, "unknown-revision") is None
    assert screening_template("other-template", REVISION) is None


def test_saved_snapshot_execution_plan_resolves_and_runs_without_bar_bundles(frozen, tmp_path, monkeypatch):
    """Real source freezer/binder and saved-plan reader; deterministic identity grants."""
    from dataclasses import asdict, replace
    from types import SimpleNamespace
    import settings
    from server.identity import keycloak_authorization as auth
    from server.services import execution_plans, research_configurations
    from server.manager.services.execution_plan_resolution import resolve
    from server.modules.research.research_jobs import _prepare_research_run_request
    from server.modules.nautilus_workbench import execution_nodes
    from server.jobs.dispatch.node_service import ExecutionNodeService
    from server.jobs.repository.sqlite import JobRepository
    from tests.server.test_execution_data_binding import _target

    monkeypatch.setattr(settings, 'CACHE_DB_PATH', tmp_path / 'snapshot-plan.sqlite')
    owner = 'local-research'
    service = ExecutionNodeService(JobRepository(), manager_id='manager-a')
    target = asdict(replace(_target(), test_types=('screening',)))
    service.register(target['node_id'], dict(target=target, service_port=18500, offers=[], runtime_adapters={}))
    monkeypatch.setattr(execution_nodes, 'node_service', lambda: service)
    monkeypatch.setattr(auth, 'keycloak_request_identity', lambda: SimpleNamespace(username=owner, token='fixture-only'))
    monkeypatch.setattr(auth, 'keycloak_authorized_objects', lambda *args, **kwargs: {target['node_id']})
    plan = dict(plan_version=2, run_spec=dict(analyses=['screening'], retention_mode='full', output_requests=[],
                configuration=configuration()['payload']), execution=dict(mode='auto', manager_id='manager-a', bundles=[]))
    c = research_configurations.create_workspace_configuration(owner=owner, workspace_id='snapshot-plan', payload=execution_plans.encode(plan))
    resolved = resolve(SimpleNamespace(server_id='manager-a'), owner=owner,
                       request=dict(workspace_id='snapshot-plan', execution_plan=plan))
    assert resolved['binding']['inputs'] == []
    assert resolved['binding']['snapshot_identity']['content_hash'] == frozen['screening_input_sha256']
    prepared = _prepare_research_run_request(dict(workspace_id='snapshot-plan', configuration_revision=c['revision'],
        analyses=['screening'], expected_execution_binding_ref=resolved['binding_ref']), owner=owner)
    assert prepared['execution_binding'] == resolved['binding']
    assert prepared['execution_selection'] == plan['execution']
    assert '_execution_plan' not in prepared['run_spec']['configuration']['ui']
    assert prepared['run_spec']['screening_input_sha256'] == frozen['screening_input_sha256']
    # A currently ungranted target remains unavailable; no legacy owner/ACL fallback.
    monkeypatch.setattr(auth, 'keycloak_authorized_objects', lambda *args, **kwargs: set())
    with pytest.raises(PermissionError, match='no authorized online snapshot target'):
        resolve(SimpleNamespace(server_id='manager-a'), owner=owner,
                request=dict(workspace_id='snapshot-plan', execution_plan=plan))
