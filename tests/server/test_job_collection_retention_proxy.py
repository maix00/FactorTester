"""Bulk retention deletes must reach the service, not the Manager shell.

``DELETE /api/jobs/artifacts`` (clear every retained result the caller owns)
and ``DELETE /api/jobs`` (clear terminal history) carry no job id, so the
per-job proxy pattern cannot match them.  Before this branch existed the CLI
received an HTML page from the shell instead of JSON.
"""

from types import SimpleNamespace
from urllib.parse import urlparse

import pytest

from server.manager.http import job_proxy_routes
from server.manager.http.gateway import GatewayResponse
from server.manager.domain.federation import ServiceRoute


def _route(server_id="local", port=7999):
    return ServiceRoute(server_id=server_id, role="server", branch="feat",
                        revision="test", port=port, endpoint="", remote=False)


class _Handler(job_proxy_routes.JobProxyRoutesMixin):
    """Real mixin so sibling helpers resolve, with routing stubbed out."""

    def __init__(self, calls, *, session=None, routes=None):
        self.headers = {}
        self._session_value = session
        self._routes = list((_route(),) if routes is None else routes)
        self.sent = []
        self.state = SimpleNamespace(
            server_id="local",
            _local_route=lambda *, port, online: _route(port=port),
            route_request=lambda *a, **k: calls.append(k) or GatewayResponse(
                200, b'{"success": true}', "application/json",
            ),
        )

    def _session(self):
        return self._session_value

    def _visitor_mode(self):
        return None

    def _job_routes(self, parsed, principal=None, *, for_artifact_storage=False):
        return list(self._routes)

    def _send_gateway_response(self, response, **kwargs):
        self.sent.append(kwargs)


def _handler(calls, *, session=None, routes=None):
    return _Handler(calls, session=session, routes=routes)


@pytest.mark.parametrize("path", ["/api/jobs/artifacts", "/api/jobs"])
def test_collection_delete_is_forwarded_with_query(monkeypatch, path):
    calls = []
    monkeypatch.setattr(job_proxy_routes, "json_response", lambda *a, **k: calls.append("json"))
    handler = _handler(calls, session={"username": "alice"})
    assert handler._proxy_job_request(urlparse(f"{path}?workspace_id=w1"), method="DELETE") is True
    assert calls == [{"path": f"{path}?workspace_id=w1", "principal": "alice", "method": "DELETE"}]


def test_storage_read_uses_local_control_plane_without_worker(monkeypatch):
    calls = []
    handler = _handler(calls, session={"username": "alice"}, routes=())
    assert handler._proxy_job_request(urlparse("/api/jobs/storage?limit=2"), method="GET") is True
    assert calls == [{"path": "/api/jobs/storage?limit=2", "principal": "alice", "method": "GET"}]


def test_storage_control_ignores_worker_port_and_selects_storage_server(monkeypatch):
    calls = []
    handler = _handler(calls, session={"username": "alice"},
                       routes=[_route("remote", 8123)])
    assert handler._proxy_job_request(
        urlparse("/api/jobs/artifacts?server_id=remote&cleanup=retry-files"),
        method="DELETE",
    ) is True
    assert calls == [{"path": "/api/jobs/artifacts?server_id=remote&cleanup=retry-files",
                      "principal": "alice", "method": "DELETE"}]


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH"])
def test_collection_paths_reject_methods_other_than_delete(monkeypatch, method):
    seen = []
    monkeypatch.setattr(
        job_proxy_routes, "json_response",
        lambda handler, body, code: seen.append((body.get("error"), code)),
    )
    handler = _handler(seen, session={"username": "alice"})
    assert handler._proxy_job_request(urlparse("/api/jobs/artifacts"), method=method) is True
    assert seen == [("method not allowed", 405)]


def test_collection_delete_requires_login(monkeypatch):
    seen = []
    monkeypatch.setattr(
        job_proxy_routes, "json_response",
        lambda handler, body, code: seen.append((body.get("error"), code)),
    )
    handler = _handler(seen, session=None)
    assert handler._proxy_job_request(urlparse("/api/jobs/artifacts"), method="DELETE") is True
    assert seen == [("login required", 401)]


def test_collection_delete_reports_missing_storage(monkeypatch):
    seen = []
    monkeypatch.setattr(
        job_proxy_routes, "json_response",
        lambda handler, body, code: seen.append((body.get("error"), code)),
    )
    handler = _handler(seen, session={"username": "alice"}, routes=())
    assert handler._proxy_job_request(urlparse("/api/jobs"), method="DELETE") is True
    assert seen == [("retention storage is unavailable", 503)]


def test_per_job_delete_still_uses_the_job_pattern(monkeypatch):
    calls = []
    monkeypatch.setattr(job_proxy_routes, "json_response", lambda *a, **k: calls.append("json"))
    handler = _handler(calls, session={"username": "alice"})
    assert handler._proxy_job_request(
        urlparse("/api/jobs/job-1/artifacts"), method="DELETE",
    ) is True
    assert calls == [{"path": "/api/jobs/job-1/artifacts", "principal": "alice", "method": "DELETE"}]


def test_retired_continue_write_is_not_forwarded(monkeypatch):
    calls = []
    handler = _handler(calls, session={"username": "alice"})

    assert handler._proxy_service_write(
        urlparse("/api/jobs/job-1/continue"), method="POST",
    ) is False
    assert calls == []


@pytest.mark.parametrize("method", ["GET", "DELETE"])
def test_workspace_history_is_forwarded_only_to_selected_storage_server(monkeypatch, method):
    calls = []
    monkeypatch.setattr(job_proxy_routes, "json_response",
                        lambda handler, body, code: calls.append(code))
    handler = _handler(calls, session={"username": "alice"},
                       routes=[_route("local", 8122), _route("remote", 8123)])
    path = "/api/jobs/history?workspace_id=w1"
    assert handler._proxy_job_request(urlparse(path), method=method)
    assert calls.pop() == 400
    selected = path + "&server_id=remote"
    assert handler._proxy_job_request(urlparse(selected), method=method)
    assert handler.sent[-1]["route"].server_id == "remote"
    assert handler.sent[-1]["route"].port == 0
    assert calls == [{"path": selected, "principal": "alice", "method": method}]
