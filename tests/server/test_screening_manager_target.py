"""Control-context routing units; actual OAuth/AMQP acceptance is separate."""

import subprocess
import sys
import sqlite3

import pytest

from server.manager.services.test_authoring import (
    TestAuthoringError as AuthoringError,
    TestAuthoringService as AuthoringService,
)


def test_screening_enters_existing_dispatch_outbox(tmp_path):
    from server.jobs.dispatch.outbox import DispatchOutbox
    from server.jobs.repository.sqlite import JobRepository

    path = tmp_path / "outbox.sqlite"
    outbox = DispatchOutbox(path)
    outbox.ensure_schema()
    row = dict(kind="screening", job_id="screening-unit", attempt=1,
               run_spec_hash="a" * 64, job_spec_hash="b" * 64,
               deployment_id="isolated-unit", service_port=18500, job_role="primary",
               runner_path="server.services.screening_strategy_runner:run_screening")
    with sqlite3.connect(path) as connection:
        JobRepository._enqueue_dispatch(connection, row)
        JobRepository._enqueue_dispatch(connection, row)
        JobRepository._enqueue_dispatch(connection, {**row, "job_id": "wrong-runner", "runner_path": "unregistered:runner"})
        JobRepository._enqueue_dispatch(connection, {**row, "job_id": "wrong-role", "job_role": "supplemental"})
    assert outbox.counts()["pending"] == 1
    assert outbox.get(("screening-unit", 1)).message.service_port == 18500


@pytest.mark.parametrize("remote", [False, True])
def test_retry_delegates_verified_bearer_only_to_local_service(remote):
    from io import BytesIO
    from types import SimpleNamespace
    from urllib.parse import urlsplit
    from server.manager.http.job_proxy_routes import JobProxyRoutesMixin
    from server.manager.http.gateway import GatewayResponse

    calls = []
    route = SimpleNamespace(remote=remote)

    class Handler(JobProxyRoutesMixin):
        headers = {"Content-Length": "2"}
        rfile = BytesIO(b"{}")
        state = SimpleNamespace(
            route_request=lambda *args, **kwargs: (
                calls.append(kwargs) or GatewayResponse(202, b"{}", "application/json")
            ),
        )

        def _proxy_node_job_control(self, *_args, **_kwargs): return False
        def _session(self): return {"username": "unit-only"}
        def _visitor_mode(self): return None
        def _service_route(self, _parsed): return route
        def _forwarded_service_path(self, parsed): return parsed.path
        def _bearer_token(self): return "unit-not-a-real-credential"
        def _send_gateway_response(self, *_args, **_kwargs): pass

    assert Handler()._proxy_service_write(urlsplit("/api/jobs/old-job/retry"), method="POST")
    assert calls[0]["delegated_user_token"] == ("" if remote else "unit-not-a-real-credential")


@pytest.mark.parametrize("principal,public,expected", [
    ("source-owner", False, 200), ("other", False, 404), ("other", True, 404),
])
def test_screening_detail_never_uses_broad_gateway_input_lookup(
    monkeypatch, principal, public, expected,
):
    from types import SimpleNamespace
    from flask import Flask, session
    from server.modules.research.job_api import support

    job = SimpleNamespace(kind="screening", owner="source-owner",
                          status=SimpleNamespace(value="succeeded"))
    repo = SimpleNamespace(load_detail=lambda *_args, **_kwargs: {"job": job})
    monkeypatch.setattr(support, "repository", lambda: repo)
    monkeypatch.setattr(support, "require_user", lambda: principal)
    app = Flask(__name__)
    app.secret_key = "unit-context-only"
    with app.test_request_context():
        session["manager_gateway_public_jobs" if public else "manager_gateway"] = True
        detail, error = support.require_job_detail("screening-unit")
        if expected == 200:
            assert detail["job"] is job and error is None
        else:
            assert detail is None and error[1] == 404


def test_screening_uses_published_local_target_not_flask_default(monkeypatch):
    from flask import jsonify, request
    from server.modules.research import research_jobs

    monkeypatch.setattr(
        research_jobs, "submit_research_run",
        lambda: jsonify(port=request.environ["SERVER_PORT"]),
    )
    service = AuthoringService()
    service.local_service_port = lambda: 18500
    value = service.write(
        "POST", "/api/runs", owner="unit-only",
        payload={"analyses": ["screening"], "port": 9999},
    )
    assert value.payload["port"] == "18500"


@pytest.mark.parametrize("port", [None, 0, -1, 65536])
def test_screening_requires_an_actual_local_target(port):
    service = AuthoringService()
    service.local_service_port = lambda: port
    with pytest.raises(AuthoringError, match="local screening service is unavailable"):
        service.write("POST", "/api/runs", owner="unit-only",
                      payload={"analyses": ["screening"]})


def test_fund_only_node_imports_with_zero_futures(tmp_path):
    """Real cold source import, empty normal catalogue, no invented Products."""
    for folder in ("main_mink", "main_dayk"):
        (tmp_path / folder).mkdir()
    code = """
from pathlib import Path
import sys
from scripts import data_dir
root = Path(sys.argv[1])
data_dir.DATA_DIR = str(root)
data_dir.CACHE_DB_PATH = root / 'empty.sqlite'
from sources.LocalCNFutures.product_catalog import sync_product_catalog
sync_product_catalog(data_dir=root, db_path=data_dir.CACHE_DB_PATH)
from sources.LocalCNFutures import CNFutures as source
assert source.CNFUTURES == []
assert source.CNFuturesDayNightTimeCategory.objs == []
print('empty-source-import-ok')
"""
    result = subprocess.run([sys.executable, "-c", code, str(tmp_path)],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "empty-source-import-ok" in result.stdout
