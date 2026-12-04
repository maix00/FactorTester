"""Real HTTP/Job repository; deterministic introspection fixture.

Actual Keycloak + native execution is covered by verify_remote_node_job.
"""
from dataclasses import asdict
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
import threading
import urllib.error

import pytest

from server.jobs.assurance import canonical_hash
from server.jobs.dispatch.node_service import ExecutionNodeService
from server.jobs.dispatch.remote import RemoteJobRepository
from server.jobs.models import JobRecord
from server.jobs.repository.sqlite import JobRepository
from server.jobs.states import JobStatus
from server.manager.http.peer_handler import PeerControlHandler
from server.manager.storage.transfers.node_identities import NodeIdentityRegistry
from server.identity.service_access import ServiceHTTPClient, ServiceTokenVerifier
from tests.server.test_execution_data_binding import _offer, _requirement, _target


@pytest.fixture(params=["peer", "manager"])
def transport(tmp_path, monkeypatch, request):
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    repo = JobRepository(tmp_path / "manager.sqlite")
    import time
    class IdentityFixture:
        def client_credentials(self, **kwargs):
            return {"access_token":"fixture-node-token", "expires_in":60}
        def introspect(self, token):
            return {"active":token=="fixture-node-token", "iss":"https://identity.invalid/realms/test",
                    "aud":["manager-a"],"exp":time.time()+60,"sub":"node-service",
                    "tr_node_id":"node-b","scope":"tr:execution:node"}
    identity=IdentityFixture()
    state=SimpleNamespace(session=lambda _token:None,server_id="manager-a",job_repository=repo,
        execution_token_verifier=ServiceTokenVerifier(identity,issuer="https://identity.invalid/realms/test",audience="manager-a"))
    if request.param == "manager":
        from server.manager.http.write_routes import WriteRoutesMixin
        from server.manager.http.federation.execution_nodes import ExecutionNodeRoutesMixin
        from http.server import BaseHTTPRequestHandler

        class Handler(WriteRoutesMixin, ExecutionNodeRoutesMixin, BaseHTTPRequestHandler):
            def _redirect_plain_http_to_https(self):
                return False
            def _proxy_keycloak(self, *_args, **_kwargs):
                return False
            def _public_login_gate(self, *_args, **_kwargs):
                raise AssertionError("node must use scoped service authentication")
    else:
        class Handler(PeerControlHandler):
            pass
    Handler.state = state
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    client = ServiceHTTPClient(f"http://127.0.0.1:{server.server_port}", oidc=identity)
    descriptor = {"target": asdict(_target()), "service_port": 8000,
                  "offers": [asdict(_offer())], "runtime_adapters": {_offer().source_ref: {
        "member_key": "minute", "adapter_id": "native-v1", "frequency": "MIN1",
        "instrument_scope": "physical_contract", "clock_policy": "bar-end"}}}
    remote = RemoteJobRepository(client, descriptor)
    route = remote.register()
    service = ExecutionNodeService(repo, manager_id="manager-a")
    binding = service.bind(target=descriptor["target"], requirements=[asdict(_requirement())],
        selections={_requirement().requirement_ref: _offer().source_ref}, test_type="backtest")
    yield repo, remote, service, binding, route
    server.shutdown(); server.server_close(); thread.join()


def _job(repo, binding):
    run_spec = {"data_requirements": [asdict(_requirement())]}
    repo.create(JobRecord(job_id="node-test", run_id="run", owner="alice", workspace_id="ws",
        owner_issuer="https://identity.invalid/realms/transport", owner_subject="subject-alice",
        kind="backtest", status=JobStatus.SUBMITTED, deployment_id=binding["route_id"],
        service_port=8000, source_revision="test-build", job_spec={"run_spec":run_spec, "execution_binding": binding},
        run_spec_hash=canonical_hash(run_spec)))
    repo.claim_planning("node-test", 1)


def test_signed_job_plan_claim_progress_and_terminal_share_one_authority(transport):
    repo, remote, _, binding, _ = transport
    _job(repo, binding); remote.attempts["node-test"] = 1
    assert remote.load("node-test").status is JobStatus.PLANNING
    remote.set_execution_plan("node-test", plan={"kind":"backtest"}, notices=[], requires_confirmation=False)
    assert remote.claim_attempt("node-test", 1).status is JobStatus.RUNNING
    assert remote.claim_attempt("node-test", 1) is None
    assert remote.heartbeat_attempt("node-test", 1, "ignored")
    assert not remote.cancel_requested("node-test", 1)
    assert remote.record_progress("node-test", 1, sequence=1, phase="replay", completed=1,total=2,percent=50)
    assert remote.transition("node-test", JobStatus.SUCCEEDED, result_summary={"ok":True}).status is JobStatus.SUCCEEDED
    assert repo.require("node-test").result_summary == {"ok":True}
    assert not hasattr(remote, "db_path")


def test_empty_descriptor_registration_replaces_offers_without_discovering_sources(transport, monkeypatch):
    from sources import registry

    repo, remote, service, _, route = transport
    assert service.directory()[0]["capabilities"]["offers"]
    remote.descriptor = {**remote.descriptor, "offers": [], "runtime_adapters": {}}
    monkeypatch.setattr(registry, "installed_bundles", lambda **_kwargs: pytest.fail(
        "heartbeat must not activate installed source discovery"))
    assert remote.register() == route
    row, = service.directory()
    assert row["online"] is True
    assert row["capabilities"]["offers"] == []
    assert row["capabilities"]["runtime_adapters"] == {}
    with pytest.raises(ValueError):
        service.bind(target=remote.descriptor["target"], requirements=[asdict(_requirement())],
                     selections={_requirement().requirement_ref: _offer().source_ref}, test_type="backtest")


def test_remote_plan_uses_frozen_sources_and_cannot_store_catalog_paths(transport):
    repo, remote, _, binding, _ = transport
    _job(repo, binding)
    remote.attempts["node-test"] = 1
    local_catalogs = {"T.CFE": {"catalog_dir": "/fixture/not-a-frozen-source"}}
    for injected in ({"catalog_inputs": local_catalogs},
                     {"resolved": {"catalog_inputs": local_catalogs}}):
        with pytest.raises(urllib.error.HTTPError) as denied:
            remote.set_execution_plan(
                "node-test", plan={"kind": "nautilus_strategy_family", **injected},
                notices=[], requires_confirmation=False,
            )
        with denied.value:
            assert denied.value.code == 409
            assert b"stage catalogs from frozen Bundle inputs" in denied.value.read()
        assert repo.require("node-test").status is JobStatus.PLANNING

    remote.descriptor["catalog_inputs"] = local_catalogs
    saved = remote.set_execution_plan(
        "node-test", plan={"kind": "nautilus_strategy_family"},
        notices=[], requires_confirmation=False,
    )
    assert "catalog_inputs" not in saved.execution_plan
    assert saved.execution_plan["execution_binding"] == saved.job_spec["execution_binding"]
    assert canonical_hash(saved.execution_plan["execution_binding"]) == canonical_hash(binding)


def test_wrong_node_and_other_manager_are_rejected_before_job_access(transport, tmp_path):
    repo, remote, service, binding, _ = transport
    _job(repo, binding)
    with pytest.raises(PermissionError):
        service.operation("node-c", {"job_id":"node-test","attempt":1,"action":"load"})
    from dataclasses import replace
    descriptor = {**remote.descriptor, "target": {**remote.descriptor["target"], "manager_id":"manager-other"}}
    with pytest.raises(urllib.error.HTTPError) as error:
        remote.client.post_json("/api/federation/execution/register", descriptor)
    with error.value:
        assert error.value.code == 403
    with pytest.raises(PermissionError):
        service.operation("node-b", {"job_id":"node-test","attempt":2,"action":"load"})


def test_node_result_bytes_are_verified_and_registered(transport, tmp_path):
    repo, remote, _, binding, _ = transport
    _job(repo, binding);remote.attempts["node-test"]=1
    remote.set_execution_plan("node-test", plan={"kind":"backtest"}, notices=[], requires_confirmation=False)
    remote.claim_attempt("node-test",1)
    path=tmp_path/"orders.csv";path.write_text("a,b\n1,2\n")
    remote._upload("node-test",path,"orders.csv")
    artifacts=repo.list_artifacts(job_id="node-test",owner="alice")
    assert artifacts[0]["size_bytes"] == path.stat().st_size
    with pytest.raises(urllib.error.HTTPError) as denied:
        remote._upload("node-test",path,"../outside.csv")
    denied.value.close()


def test_complete_result_upload_retries_registration(transport, tmp_path, monkeypatch):
    repo, remote, service, binding, _ = transport
    _job(repo, binding)
    remote.attempts["node-test"] = 1
    remote.set_execution_plan("node-test", plan={"kind": "backtest"}, notices=[], requires_confirmation=False)
    remote.claim_attempt("node-test", 1)
    result = tmp_path / "factor_series_manifest.json"
    result.write_bytes(b'{"padding":"' + b"x" * (300 * 1024) + b'"}')
    register = repo.record_artifact

    def unavailable(**metadata):
        raise ValueError("test artifact registry unavailable")

    monkeypatch.setattr(repo, "record_artifact", unavailable)
    with pytest.raises(urllib.error.HTTPError) as failed:
        remote._upload("node-test", result, result.name)
    with failed.value:
        assert failed.value.code == 409
    assert not repo.list_artifacts(job_id="node-test", owner="alice")

    monkeypatch.setattr(repo, "record_artifact", register)
    remote._upload("node-test", result, result.name)
    artifact, = repo.list_artifacts(job_id="node-test", owner="alice")
    assert artifact["name"] == result.name
    assert artifact["content_type"] == "application/json"
    assert artifact["size_bytes"] == result.stat().st_size

    size = result.stat().st_size
    duplicate = {"job_id": "node-test", "attempt": 1, "name": result.name,
                 "data": "", "offset": size, "size": size, "sha256": "1" * 64}
    with pytest.raises(ValueError, match="result hash mismatch"):
        service.report_file("node-b", duplicate)
    with pytest.raises(ValueError, match="registered result bytes are immutable"):
        service.report_file("node-b", {**duplicate, "size": size + 1, "data": "IQ=="})
    remote._upload("node-test", result, result.name)


def test_report_retry_can_publish_its_verified_files_after_factor_upload(transport, tmp_path, monkeypatch):
    repo, remote, service, binding, _ = transport
    _job(repo, binding)
    remote.attempts["node-test"] = 1
    remote.set_execution_plan("node-test", plan={"kind": "backtest"}, notices=[], requires_confirmation=False)
    remote.claim_attempt("node-test", 1)

    from server.jobs.storage import couchdb_reports

    reports = []
    monkeypatch.setattr(couchdb_reports, "publish_job_report",
                        lambda **report: reports.append(report) or "report:node-test:1")
    reports_dir = tmp_path / "node-report"
    reports_dir.mkdir()
    source = reports_dir / "orders.csv"
    source.write_text("client_order_id,status\norders-1,ACCEPTED\n")
    assert remote.publish_report(job_id="node-test", reports_dir=reports_dir) == "report:node-test:1"
    remote._upload("node-test", source, "factor_series.jsonl.gz")

    assert remote.publish_report(job_id="node-test", reports_dir=reports_dir) == "report:node-test:1"
    assert [entry["file_names"] for entry in reports] == [["orders.csv"], ["orders.csv"]]
    assert repo.require("node-test").report_ref == "report:node-test:1"

    job = {"job_id": "node-test", "attempt": 1}
    for files, expected in (
        (["orders.csv", "orders.csv"], "bounded verified"),
        (["unregistered.json"], "unverified files"),
        (["../orders.csv"], "bounded verified"),
    ):
        with pytest.raises(ValueError, match=expected):
            service.publish_report("node-b", {**job, "files": files})


def test_execution_api_rejects_invalid_oidc_bearer(transport):
    from urllib.request import Request, urlopen
    _, remote, _, _, _=transport
    request=Request(remote.client.endpoint+"/api/federation/execution/register",data=b"{}",method="POST",
        headers={"Authorization":"Bearer invalid-token","Content-Type":"application/json"})
    with pytest.raises(urllib.error.HTTPError) as error:
        urlopen(request)
    with error.value:
        assert error.value.code==403


def test_saved_automatic_binding_is_revalidated_even_without_client_hash(transport, monkeypatch):
    from server.modules.research import research_jobs
    from server.modules.nautilus_workbench import execution_nodes
    from server.identity import keycloak_authorization as authz
    from server.services.research_run_context import RunRequestError
    _, _, service, binding, _ = transport
    product = _requirement().product_ref
    prepared = {'owner':'alice','analyses':['backtest'],
        'execution_selection':{'mode':'auto','manager_id':'manager-a','resolved_ref':'obsolete'},
        'run_spec':{'data_requirements':[asdict(_requirement())],
            'configuration':{'shared':{'product_selections':{'scope':{'paths':[product]}}}}}}
    monkeypatch.setattr(execution_nodes,'node_service',lambda:service)
    monkeypatch.setattr(authz, 'keycloak_request_identity', lambda: SimpleNamespace(username='alice', token='user-token'))
    monkeypatch.setattr(authz, 'keycloak_authorized_many', lambda _token, *, permissions, use_cache:
        {(uri, scope): True for uri, _name, scope in permissions} if use_cache is False else {})
    monkeypatch.setattr(research_jobs,'_prepare_local_research_run_request',lambda *a,**k:prepared)
    with pytest.raises(RunRequestError) as error:
        research_jobs._prepare_research_run_request({},owner='alice')
    assert error.value.status_code == 409
    assert error.value.details['code'] == 'execution_binding_changed'
    prepared['execution_selection']['resolved_ref']=canonical_hash(binding)
    assert research_jobs._prepare_research_run_request({},owner='alice')['execution_binding']==binding


@pytest.mark.parametrize("confirmed", [0, 1, 4, "3", None])
def test_result_upload_rejects_invalid_manager_offset(tmp_path, confirmed):
    path = tmp_path / "orders.csv"
    path.write_bytes(b"abc")
    calls = []

    def acknowledge(_route, payload):
        calls.append(payload)
        assert len(calls) == 1
        return {"offset": confirmed}

    remote = RemoteJobRepository(SimpleNamespace(post_json=acknowledge), {})
    remote.attempts["job"] = 1
    with pytest.raises(ValueError, match="invalid result upload offset"):
        remote._upload("job", path, path.name)


def test_result_upload_handles_empty_optional_ledger(transport, tmp_path):
    repo, remote, _, binding, _ = transport
    _job(repo, binding)
    remote.attempts["node-test"] = 1
    remote.set_execution_plan("node-test", plan={"kind": "backtest"}, notices=[], requires_confirmation=False)
    remote.claim_attempt("node-test", 1)
    path = tmp_path / "orders.csv"
    path.touch()

    remote._upload("node-test", path, path.name)

    artifact, = repo.list_artifacts(job_id="node-test", owner="alice")
    assert artifact["size_bytes"] == 0


def test_screening_snapshot_control_and_data_planes_share_authority(transport, monkeypatch, tmp_path):
    """Real HTTP with fixture introspection, not a real Keycloak/queue claim."""
    import hashlib
    import json
    import orjson
    from pathlib import Path
    from server.jobs.snapshot_inputs import requirement
    repo, remote, service, _, _ = transport
    descriptor = {**remote.descriptor, "target": {**remote.descriptor["target"],
        "test_types": ["screening"]}, "offers": [], "runtime_adapters": {}}
    remote.descriptor = descriptor
    remote.register()
    source = dict(contract="screening-source-input.v1", source_snapshot_ref="fund-product:unit",
                  provider_bundle={"snapshot_id": "unit"}, rows=[{"value": "x" * 1000000}])
    run_spec = {"screening_input": source, "screening_input_sha256": hashlib.sha256(
        json.dumps(source, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()}
    binding = service.bind_snapshot(target=descriptor["target"], test_type="screening",
                                    identity=requirement(run_spec, "alice"))
    job = repo.create(JobRecord(job_id="snapshot-http", run_id="run", owner="alice", workspace_id="ws",
        owner_issuer="urn:fixture", owner_subject="subject-alice", kind="screening",
        status=JobStatus.SUBMITTED, deployment_id=binding["route_id"], service_port=8000,
        job_spec={"run_spec": run_spec, "execution_binding": binding}))
    repo.claim_planning(job.job_id, 1)
    remote.attempts[job.job_id] = 1
    projected = remote.load(job.job_id)
    assert "screening_input" not in projected.job_spec["run_spec"]
    with pytest.raises(PermissionError):
        service.operation("node-c", {"job_id": job.job_id, "attempt": 1, "action": "load"})
    # This single-process fixture shares a root; actual node isolation needs
    # the separate-container acceptance and is not claimed by this test.
    with remote.source_context(projected):
        assert projected.job_spec == job.job_spec
        assert hashlib.sha256(orjson.dumps(projected.job_spec, option=orjson.OPT_SORT_KEYS)).hexdigest() == job.job_spec_hash
    assert "screening_input_ref" in projected.job_spec["run_spec"]
    remote.set_execution_plan(job.job_id, plan={"kind": "screening"}, notices=[], requires_confirmation=False)
    assert remote.claim_attempt(job.job_id, 1).status is JobStatus.RUNNING
    terminal = remote.transition(job.job_id, JobStatus.SUCCEEDED, result_summary={"orders": []})
    assert terminal.status is JobStatus.SUCCEEDED
    assert "run_spec" not in terminal.execution_plan
    assert len(orjson.dumps(asdict(terminal))) < 16000
    assert repo.require(job.job_id).job_spec == job.job_spec
