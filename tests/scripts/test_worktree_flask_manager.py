from __future__ import annotations

import os
import hashlib
import json
import sqlite3
import signal
import socket
import sys
import threading
import base64
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import pytest
from tests.manager_browser_fixture import visitor_policy

from server.manager import app as manager_app
from server.manager import runtime as manager
from server.manager.data_plane.context import DataPlaneRuntime
from server.manager.data_plane.server import ClientDataPlaneHTTPServer
from server.manager.objects.adapters.public_research import (
    PublicResearchOriginAdapter,
)
from server.manager.objects.origin import ObjectOriginRegistry
from tools.cli.release.research_reporting.public_research.library import PublicResearchLibrary
from tools.cli.release.research_reporting.public_research.object_store import (
    PublicResearchObjectStore,
)


class _Process:
    next_pid = 100

    def __init__(self, command):
        type(self).next_pid += 1
        self.pid = type(self).next_pid
        self.command = list(command)
        self.returncode = None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = 0
        return 0


@contextmanager
def _running_manager(state):
    manager.Handler.state = state
    server = manager.ThreadingHTTPServer(("127.0.0.1", 0), manager.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@contextmanager
def _running_research_data_plane(state, *, authorization=None):
    store = PublicResearchObjectStore(state.public_research)
    runtime = DataPlaneRuntime(
        server_id=state.server_id,
        transfer_database=state.transfer_database_path,
        staging_root=state.transfer_submission_root,
        origin_resolver=ObjectOriginRegistry(
            adapters={
                "research_asset": PublicResearchOriginAdapter(store, authorization=authorization),
                "research_attachment": PublicResearchOriginAdapter(store, authorization=authorization),
                "research_local_resource": PublicResearchOriginAdapter(store, authorization=authorization),
            },
            fallback=lambda _transfer: (_ for _ in ()).throw(
                FileNotFoundError("research object only")
            ),
        ),
    )
    server = ClientDataPlaneHTTPServer(("127.0.0.1", 0), runtime=runtime)
    endpoint = f"http://127.0.0.1:{server.server_address[1]}"
    state.configure_data_plane(
        client_host="127.0.0.1",
        client_port=server.server_address[1],
        client_control_endpoint="http://127.0.0.1:7998",
        client_data_endpoint=endpoint,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield endpoint
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@contextmanager
def _running_dual_loopback_manager(state):
    """Run the same handler on IPv4 and IPv6 loopback for localhost tests."""
    manager.Handler.state = state
    ipv4 = manager.ThreadingHTTPServer(("127.0.0.1", 0), manager.Handler)
    port = ipv4.server_address[1]
    if not socket.has_ipv6:
        ipv4.server_close()
        pytest.skip("IPv6 is unavailable on this test host")
    try:
        ipv6 = manager.IPv6LoopbackHTTPServer(("::1", port), manager.Handler)
    except OSError as error:
        ipv4.server_close()
        pytest.skip(f"IPv6 loopback cannot bind: {error}")
    threads = [
        threading.Thread(target=server.serve_forever, daemon=True)
        for server in (ipv4, ipv6)
    ]
    for thread in threads:
        thread.start()
    try:
        yield port
    finally:
        for server in (ipv6, ipv4):
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=2)


def test_manager_binds_all_interfaces_for_lan_web_by_default(
    tmp_path, monkeypatch, capsys
) -> None:
    observed = {"events": []}

    class _Server:
        def __init__(self, address, handler):
            observed["address"] = address
            observed["events"].append("bind")

        def serve_forever(self):
            observed["events"].append("serve")
            return None

        def server_close(self):
            return None

    monkeypatch.setattr(manager, "ThreadingHTTPServer", _Server)
    monkeypatch.setattr(manager.ManagerState, "stop_all", lambda self: None)
    monkeypatch.setattr(manager.ManagerState, "start_configured_federation", lambda self: None)
    monkeypatch.setattr(manager.ManagerState, "cleanup_detached_worktrees", lambda self: [])
    monkeypatch.setattr(
        manager.ManagerState,
        "local_internal_addresses",
        lambda self: ["192.168.50.10"],
    )
    monkeypatch.setattr(
        manager.ManagerState,
        "start_data_plane",
        lambda self: observed["events"].append("artifact") or "artifact",
    )
    monkeypatch.setattr(manager_app.webbrowser, "open", lambda _url: None)
    monkeypatch.setattr(
        sys,
        "argv",
        ["server.manager.app", "--repo", str(tmp_path), "--no-browser"],
    )

    assert manager_app.main(runtime_module=manager) == 0
    assert observed["address"] == ("0.0.0.0", 7998)
    assert observed["events"] == ["bind", "artifact", "serve"]
    output = capsys.readouterr().out
    assert "局域网访问: http://192.168.50.10:7998/" in output
    assert "172.18." not in output
    assert "127.0.0.1" not in output


def test_manager_sigterm_runs_child_process_cleanup(tmp_path, monkeypatch) -> None:
    observed = {"events": [], "handler": None}
    previous_handler = object()

    class _Server:
        def __init__(self, _address, _handler):
            observed["events"].append("bind")

        def serve_forever(self):
            observed["events"].append("serve")
            observed["handler"](signal.SIGTERM, None)

        def server_close(self):
            observed["events"].append("close")

    def set_signal(signum, handler):
        assert signum == signal.SIGTERM
        if handler is previous_handler:
            observed["events"].append("restore-sigterm")
        else:
            observed["handler"] = handler
            observed["events"].append("install-sigterm")
        return previous_handler

    monkeypatch.setattr(manager, "ThreadingHTTPServer", _Server)
    monkeypatch.setattr(
        manager.ManagerState,
        "stop_all",
        lambda self: observed["events"].append("stop-all"),
    )
    monkeypatch.setattr(
        manager.ManagerState, "start_configured_federation", lambda self: None,
    )
    monkeypatch.setattr(
        manager.ManagerState, "cleanup_detached_worktrees", lambda self: [],
    )
    monkeypatch.setattr(
        manager.ManagerState,
        "start_data_plane",
        lambda self: "artifact",
    )
    monkeypatch.setattr(manager_app.signal, "signal", set_signal)

    assert manager_app.main([
        "--repo", str(tmp_path),
        "--host", "192.0.2.1",
        "--no-browser",
    ], runtime_module=manager) == 0
    assert observed["events"] == [
        "bind",
        "install-sigterm",
        "serve",
        "stop-all",
        "close",
        "restore-sigterm",
    ]


def test_manager_serves_localhost_over_ipv6(tmp_path, monkeypatch) -> None:
    state = manager.ManagerState(tmp_path, "python")
    monkeypatch.setattr(state, "worktrees", lambda: [])

    with _running_dual_loopback_manager(state) as port:
        with urlopen(f"http://[::1]:{port}/") as response:
            assert response.status == 200
            assert b"<title>TradeResearch</title>" in response.read()


def test_direct_remote_client_cannot_spoof_loopback_forwarded_address() -> None:
    handler = object.__new__(manager.Handler)
    handler.client_address = ("10.98.184.25", 51234)
    handler.headers = {"X-Forwarded-For": "127.0.0.1"}

    assert not handler._is_loopback_client()


def test_loopback_reverse_proxy_can_forward_original_client_address() -> None:
    handler = object.__new__(manager.Handler)
    handler.client_address = ("127.0.0.1", 51234)
    handler.headers = {"X-Forwarded-For": "10.98.184.25"}

    assert not handler._is_loopback_client()


def test_configured_docker_gateway_forwards_one_canonical_client_address(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.setenv(
        "FACTORTESTER_TRUSTED_PROXY_CIDRS", "172.30.186.1/32",
    )
    state = manager.ManagerState(tmp_path, "python")
    handler = object.__new__(manager.Handler)
    handler.state = state
    handler.client_address = ("172.30.186.1", 51234)
    handler.headers = {
        "X-Forwarded-For": "2001:b030:8150:ff07::5",
        "X-Forwarded-Proto": "https",
        "User-Agent": "FactorTester-Swift/1.2",
    }

    assert handler._client_ip() == manager.ipaddress.ip_address(
        "2001:b030:8150:ff07::5"
    )
    assert not handler._is_private_lan_client()
    assert handler._is_https_proxy_request()
    assert handler._device_request_metadata() == {
        "client_type": "swift",
        "client_name": "TradeResearch Swift 1.2",
        "enrollment_ip": "2001:b030:8150:ff07::5",
    }


def test_configured_local_docker_gateway_accepts_factor_client(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.setenv("FACTORTESTER_LOCAL_CLIENT_CIDRS", "172.18.0.1/32")
    state = manager.ManagerState(tmp_path, "python", server_id="local")
    handler = object.__new__(manager.Handler)
    handler.state = state
    handler.client_address = ("172.18.0.1", 51234)
    handler.headers = {"X-FactorTester-Client": "cli"}

    assert handler._is_local_ftclient()

    handler.headers = {}
    assert not handler._is_local_ftclient()

    handler.client_address = ("172.18.0.9", 51234)
    handler.headers = {"X-FactorTester-Client": "cli"}
    assert not handler._is_local_ftclient()

    state.public_server = True
    handler.client_address = ("172.18.0.1", 51234)
    assert not handler._is_local_ftclient()


def test_untrusted_docker_gateway_cannot_spoof_forwarded_metadata(
    tmp_path,
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    handler = object.__new__(manager.Handler)
    handler.state = state
    handler.client_address = ("172.30.186.1", 51234)
    handler.headers = {
        "X-Forwarded-For": "8.8.8.8",
        "X-Forwarded-Proto": "https",
    }

    assert handler._client_ip() == manager.ipaddress.ip_address("172.30.186.1")
    assert handler._is_private_lan_client()
    assert not handler._is_https_proxy_request()


def test_trusted_proxy_rejects_ambiguous_forwarded_address_chain(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.setenv(
        "FACTORTESTER_TRUSTED_PROXY_CIDRS", "172.30.186.1/32",
    )
    state = manager.ManagerState(tmp_path, "python")
    handler = object.__new__(manager.Handler)
    handler.state = state
    handler.client_address = ("172.30.186.1", 51234)
    handler.headers = {
        "X-Forwarded-For": "127.0.0.1, 8.8.8.8",
        "X-Forwarded-Proto": "https, http",
    }

    assert handler._client_ip() == manager.ipaddress.ip_address("172.30.186.1")
    assert not handler._is_https_proxy_request()


def test_invalid_trusted_proxy_configuration_fails_closed(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.setenv(
        "FACTORTESTER_TRUSTED_PROXY_CIDRS",
        "172.30.186.1/32,not-a-network",
    )

    with pytest.raises(
        ValueError, match="FACTORTESTER_TRUSTED_PROXY_CIDRS",
    ):
        manager.ManagerState(tmp_path, "python")


def test_public_network_info_stays_private_behind_loopback_proxy(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.setenv("FACTORTESTER_REQUIRE_LOGIN_FOR_UI", "1")
    monkeypatch.setenv("FACTORTESTER_REQUIRE_DEVICE_AUTH", "1")
    monkeypatch.setenv("FACTORTESTER_PUBLIC_SERVER", "1")
    state = manager.ManagerState(tmp_path, "python", server_id="public-main")

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/server/network-info",
            headers={
                "X-Forwarded-For": "2001:b030:8150:ff07::5",
                "X-Forwarded-Proto": "https",
            },
        )
        with pytest.raises(HTTPError) as denied:
            urlopen(request)

        swift_request = Request(
            f"{base_url}/api/server/network-info",
            headers={
                "X-Forwarded-For": "2001:b030:8150:ff07::5",
                "X-Forwarded-Proto": "https",
                "X-FactorTester-Client": "swift",
            },
        )
        with urlopen(swift_request) as response:
            payload = json.loads(response.read())

    assert denied.value.code == 401
    assert payload["success"] is True


def test_worktree_api_requires_shared_bearer_token(tmp_path, monkeypatch) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.parent.mkdir(parents=True, exist_ok=True)
    state.capability_path.write_text(
        "test-capability", encoding="ascii"
    )
    monkeypatch.setattr(state, "worktrees", lambda: [])

    with _running_manager(state) as base_url:
        with pytest.raises(HTTPError) as denied:
            urlopen(f"{base_url}/api/worktrees")
        assert denied.value.code == 401

        request = Request(
            f"{base_url}/api/worktrees",
            headers={"Authorization": "Bearer test-capability"},
        )
        with urlopen(request) as response:
            assert response.status == 200


def test_manager_login_issues_ui_session_for_api_access(tmp_path, monkeypatch):
    from tests.manager_browser_fixture import manager_identity, sign_in
    fixture = manager_identity(tmp_path, monkeypatch, username="root@1", admin=True)
    state = fixture.state
    monkeypatch.setattr(state, "worktrees", lambda: [])
    with _running_manager(state) as base_url:
        callback = sign_in(base_url)
        assert callback.code == 303 and callback.headers["Location"] == "/app"
        cookies = callback.headers.get_all("Set-Cookie")
        assert any(f"ft-manager-session={fixture.token}; Max-Age=90;" in value for value in cookies)
        assert all("HttpOnly" in value and "SameSite=Lax" in value for value in cookies)
        assert any("tr-oidc-refresh=" in value for value in cookies)
        with urlopen(Request(base_url+"/api/worktrees", headers={"Authorization":"Bearer "+fixture.token})) as response:
            assert response.status == 200
        with urlopen(Request(base_url+"/api/session", headers={"Authorization":"Bearer "+fixture.token})) as response:
            session = json.loads(response.read())
    assert session["username"] == "root@1" and session["role"] == "super_admin"
    assert fixture.exchanges and fixture.exchanges[0][0] == base_url+"/auth/oidc/callback"



def test_manager_login_returns_json_when_authentication_crashes(tmp_path, monkeypatch):
    from server.identity import manager_oidc
    from tests.manager_browser_fixture import manager_identity
    fixture = manager_identity(tmp_path, monkeypatch)
    monkeypatch.setattr(manager_oidc, "oidc_settings", lambda: (_ for _ in ()).throw(ValueError("synthetic configuration unavailable")))
    with _running_manager(fixture.state) as base_url:
        with pytest.raises(HTTPError) as unavailable:
            urlopen(base_url+"/auth/oidc/start")
        assert unavailable.value.code == 503
        assert json.loads(unavailable.value.read()) == {"success":False,"error":"Keycloak login is unavailable"}
        with pytest.raises(HTTPError) as retired:
            urlopen(Request(base_url+"/auth/login", data=b'{"username":"root","password":"synthetic"}',
                            headers={"Content-Type":"application/json"}, method="POST"))
        assert retired.value.code == 410
        assert json.loads(retired.value.read())["code"] == "keycloak_login_required"



def test_job_detail_uses_worker_but_artifact_metadata_uses_manager_repository(
    tmp_path, monkeypatch
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    monkeypatch.setattr(
        state, "session",
        lambda token: {"username": "user@1", "role": "user"} if token == "user-token" else None,
    )
    monkeypatch.setattr(state, "service_ports", lambda: [8141])
    calls = []

    def request(**values):
        calls.append(values)
        return manager.GatewayResponse(
            status=200,
            body=b'{"success":true,"job_id":"job-1"}',
            content_type="application/json",
        )

    monkeypatch.setattr(state.gateway, "request", request)
    monkeypatch.setattr(
        "server.manager.http.job_transfer_routes.JobArtifactCatalog.list",
        lambda _catalog, **_values: [{
            "name": "curve.svg", "file_name": "curve.svg",
            "state": "active", "artifact_role": "output",
        }],
    )
    headers = {"Authorization": "Bearer user-token"}
    with _running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/jobs/job-1?port=8141", headers=headers,
        )) as response:
            detail = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/jobs/job-1/artifacts?port=8141",
            headers=headers,
        )) as response:
            artifacts = json.loads(response.read())

    assert detail["job_id"] == "job-1"
    assert detail["port"] == 8141
    assert artifacts["artifacts"][0]["name"] == "curve.svg"
    assert [item["path"] for item in calls] == ["/api/jobs/job-1"]
    assert all(item["principal"] == "user@1" for item in calls)


@pytest.mark.parametrize(("suffix", "service_path"), [
    ("group-detail", "/get_group_detail"),
    ("group-ranking-detail", "/get_group_ranking_detail"),
    ("group-snapshot", "/get_group_snapshot"),
    ("group-order-flow", "/get_group_order_flow"),
])
def test_retired_group_analysis_routes_do_not_reach_the_job_origin(
    tmp_path, monkeypatch, suffix, service_path,
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    monkeypatch.setattr(
        state, "session",
        lambda token: {"username": "user@1", "role": "user"} if token == "user-token" else None,
    )
    monkeypatch.setattr(state, "service_ports", lambda: [8141, 8180])
    def request(**_):
        pytest.fail("retired group analysis reached the service gateway")

    monkeypatch.setattr(state.gateway, "request", request)
    headers = {
        "Authorization": "Bearer user-token",
        "Content-Type": "application/json",
    }
    with _running_manager(state) as base_url:
        request_value = Request(
            f"{base_url}/api/jobs/job-1/{suffix}?port=8180",
            data=b'{"job_id":"wrong","group_index":2}',
            headers=headers,
            method="POST",
        )
        with pytest.raises(HTTPError) as failed:
            urlopen(request_value)
        assert failed.value.code == 404

    assert not manager.Handler._federation_path_allowed(service_path)


def test_manager_rejects_obsolete_artifact_byte_routes(
    tmp_path, monkeypatch,
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    monkeypatch.setattr(state, "service_ports", lambda: [8141])
    monkeypatch.setattr(
        state.gateway,
        "request",
        lambda **_values: pytest.fail("obsolete byte route reached service port"),
    )
    with _running_manager(state) as base_url:
        for suffix in (
            "equity_curve_report",
            "equity_curve_report/preview",
            "archive",
        ):
            with pytest.raises(HTTPError) as denied:
                urlopen(f"{base_url}/api/jobs/job-1/artifacts/{suffix}")
            assert denied.value.code == 404


def test_job_detail_tries_cached_origin_before_running_ports(tmp_path, monkeypatch) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.job_index.upsert("user@1", [{
        "job_id": "job-cached", "port": 8999, "updated_at": "2026-08-06T00:00:00Z",
    }])
    monkeypatch.setattr(state, "service_ports", lambda: [8141])
    handler = object.__new__(manager.Handler)
    handler.state = state

    ports = handler._job_ports(
        urlparse("/api/jobs/job-cached?port=8141"), "user@1",
    )

    assert ports == [8999, 8141]


def test_public_jobs_use_one_service_database_page(tmp_path, monkeypatch) -> None:
    state = manager.ManagerState(tmp_path, "python")
    calls = []

    monkeypatch.setattr(state, "preferred_service_port", lambda: 8141)

    def service_json(port, path, principal):
        calls.append((port, path, principal))
        return {
            "jobs": [{"job_id": "job-public", "updated_at": 2.0}],
            "page_size": 1,
            "has_more": True,
            "next_cursor": "cursor-next",
        }

    monkeypatch.setattr(state, "service_json", service_json)
    payload = state.aggregate_public_jobs(cursor="cursor-before", limit=20)

    assert payload["jobs"][0]["job_id"] == "job-public"
    assert payload["jobs"][0]["updated_at"] == 2.0
    assert payload["jobs"][0]["port"] == 8141
    assert payload["jobs"][0]["server_id"] == state.server_id
    assert payload["has_more"] is False
    assert payload["next_cursor"] is None
    assert payload["total"] == 1
    assert calls == [(
        8141,
        "/api/jobs?scope=server&limit=20",
        "__public_jobs__",
    )]


def test_local_projection_indexes_public_and_owner_views_from_one_snapshot(
    tmp_path, monkeypatch,
) -> None:
    state = manager.ManagerState(tmp_path, "python", server_id="local-feat")
    monkeypatch.setattr(state, "service_ports", lambda: [8141])
    monkeypatch.setattr(
        state,
        "service_json",
        lambda port, path, principal: {
            "jobs": [{
                "job_id": "job-owner",
                "owner": "alice@1",
                "port": port,
                "updated_at": 2.0,
            }],
        },
    )

    state.refresh_local_job_projection()

    assert state.job_index.list("__public_jobs__")[0]["job_id"] == "job-owner"
    assert state.job_index.list("alice@1")[0]["job_id"] == "job-owner"
    assert [
        event["principal"]
        for event in state.job_index.events_for_peer("local-feat")["events"]
    ] == ["__public_jobs__", "alice@1"]


def test_public_jobs_fall_back_to_manager_cache_when_service_returns_html(
    tmp_path, monkeypatch,
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.job_index.upsert("__public_jobs__", [{
        "job_id": "cached-public",
        "port": 8141,
        "updated_at": "2026-08-06T00:00:00Z",
        "status": "succeeded",
    }])
    monkeypatch.setattr(state, "preferred_service_port", lambda: 8141)

    def stale_service(*_args):
        raise ValueError("service returned an HTML login page")

    monkeypatch.setattr(state, "service_json", stale_service)
    with _running_manager(state) as base_url:
        with urlopen(f"{base_url}/api/jobs?scope=server&limit=20") as response:
            payload = json.loads(response.read())

    assert payload["success"] is True
    assert payload["scope"] == "server"
    assert payload["stale"] is True
    assert payload["jobs"] == [{
        "job_id": "cached-public",
        "port": 8141,
        "updated_at": "2026-08-06T00:00:00Z",
        "status": "succeeded",
    }]


def test_anonymous_server_jobs_are_bounded_to_twenty(
    tmp_path, monkeypatch,
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    calls = []

    def aggregate_public_jobs(*, cursor, limit):
        calls.append((cursor, limit))
        return {
            "public": True,
            "jobs": [],
            "page": 1,
            "total": 0,
            "total_pages": 1,
            "has_more": False,
            "next_cursor": None,
        }

    monkeypatch.setattr(state, "aggregate_public_jobs", aggregate_public_jobs)
    with _running_manager(state) as base_url:
        with urlopen(f"{base_url}/api/jobs?scope=server&limit=100") as response:
            payload = json.loads(response.read())

    assert payload["success"] is True
    assert payload["scope"] == "server"
    assert calls == [("", 20)]


def test_super_admin_server_jobs_use_permissioned_projection(
    tmp_path, monkeypatch,
) -> None:
    from tests.server.test_server_admission import Keycloak, ISSUER
    from server.identity import server_admission as admission
    provider = Keycloak()
    provider.roles = [{"name": "admin_console:manage"}]
    admission.clear_server_admission_cache()
    monkeypatch.setattr(admission, "oidc_settings", lambda: {
        "issuer": ISSUER, "roles_client_id": "tr-manager", "client_id": "tr-manager"})
    monkeypatch.setattr("server.identity.federation_identity_sync.manager_keycloak_admin_adapter", lambda: provider)
    state = manager.ManagerState(tmp_path, "python")
    calls = []
    monkeypatch.setattr(
        state,
        "session",
        lambda token: {
            "username": "admin@1",
            "role": "super_admin",
            "keycloak_subject": "subject", "keycloak_issuer": ISSUER,
            "keycloak_roles": ["admin_console:manage"],
            "capabilities": {"manager": True, "research": True},
        } if token == "admin-token" else None,
    )

    def aggregate_server_jobs(*, principal, cursor, limit, delegated_user_token):
        calls.append((principal, cursor, limit, delegated_user_token))
        return {
            "public": False,
            "jobs": [{"job_id": "admin-job", "port": 8176}],
            "page": 1,
            "total": 1,
            "total_pages": 1,
            "has_more": False,
            "next_cursor": None,
        }

    monkeypatch.setattr(state, "aggregate_server_jobs", aggregate_server_jobs)
    monkeypatch.setattr(
        state,
        "aggregate_public_jobs",
        lambda **_: pytest.fail("super admin must not use public projection"),
    )
    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/jobs?scope=server&limit=100",
            headers={"Authorization": "Bearer admin-token"},
        )
        with urlopen(request) as response:
            payload = json.loads(response.read())

    assert payload["public"] is False
    assert payload["jobs"][0]["job_id"] == "admin-job"
    assert calls == [("admin@1", "", 100, "admin-token")]
    admission.clear_server_admission_cache()


def test_permissioned_server_jobs_forward_verified_token_to_local_service(tmp_path, monkeypatch):
    state = manager.ManagerState(tmp_path, "python")
    calls = []
    monkeypatch.setattr(state, "ordered_job_service_ports", lambda: [8141])

    def service_json(port, path, principal, *, delegated_user_token):
        calls.append((port, path, principal, delegated_user_token))
        return {"jobs": [{"job_id": "job-a", "updated_at": 2}], "total": 35,
                "has_more": True, "next_cursor": "next"}

    monkeypatch.setattr(state, "service_json", service_json)
    page = state.aggregate_server_jobs(principal="admin", limit=20,
                                       delegated_user_token="verified-token")
    assert calls == [(8141, "/api/jobs?scope=server&limit=20", "admin", "verified-token")]
    assert page["total"] == 35 and page["has_more"] and page["next_cursor"] == "next"


def test_service_gateway_delegates_only_to_approved_loopback(monkeypatch):
    import io
    from email.message import Message
    from server.manager.http import gateway as gateway_module

    requests = []

    class Response(io.BytesIO):
        status = 200
        headers = Message()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    def open_request(request, *, timeout):
        requests.append(request)
        return Response(b'{"success":true}')

    monkeypatch.setattr(gateway_module, "urlopen", open_request)
    service = gateway_module.ServiceGateway(available_ports=lambda: [8141],
                                            capability_token=lambda: "service-capability")
    assert service.json(port=8141, path="/api/jobs", principal="admin",
                        delegated_user_token="verified-token")["success"]
    assert requests[0].full_url == "http://127.0.0.1:8141/api/jobs"
    assert requests[0].get_header("Authorization") == "Bearer verified-token"
    with pytest.raises(ValueError):
        service.json(port=8141, path="/api/jobs", principal="admin",
                     delegated_user_token="bad\nheader")
    with pytest.raises(ValueError):
        service.json(port=9999, path="/api/jobs", principal="admin",
                     delegated_user_token="verified-token")


def test_manager_job_scope_proxy_uses_one_preferred_service(
    tmp_path, monkeypatch,
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    calls = []
    monkeypatch.setattr(state, "preferred_service_port", lambda: 8141)

    def service_json(port, path, principal):
        calls.append((port, path, principal))
        return {
            "success": True,
            "scope": "server",
            "jobs": [{"job_id": "job-server", "port": 8176}],
            "page": 1,
            "page_size": 20,
            "total": 21,
            "total_pages": 2,
            "has_more": True,
            "next_cursor": "next",
        }

    monkeypatch.setattr(state, "service_json", service_json)
    with _running_manager(state) as base_url:
        with urlopen(f"{base_url}/api/jobs?scope=server&limit=20") as response:
            payload = json.loads(response.read())

    assert payload["total_pages"] == 1
    assert payload["total"] == 1
    assert payload["has_more"] is False
    assert payload["next_cursor"] is None
    assert payload["jobs"][0]["job_id"] == "job-server"
    assert calls == [(
        8141,
        "/api/jobs?scope=server&limit=20",
        "__public_jobs__",
    )]


def test_manager_account_jobs_use_one_shared_service_projection(
    tmp_path, monkeypatch,
) -> None:
    from tests.manager_browser_fixture import manager_identity
    fixture = manager_identity(tmp_path,monkeypatch,username="user@1")
    state = fixture.state
    calls = []
    monkeypatch.setattr(state, "preferred_service_port", lambda: 8141)
    monkeypatch.setattr(state, "service_ports", lambda: [8141, 8176])
    def service_json(port,path,principal,*,delegated_user_token):
        assert delegated_user_token == fixture.token
        calls.append((port,path,principal))
        return {'success': True,
         'scope': 'mine',
         'jobs': [{'job_id': 'job-8141', 'port': 8141, 'updated_at': '2026-08-06T00:01:00Z'},
                  {'job_id': 'job-8176', 'port': 8176, 'updated_at': '2026-08-06T00:02:00Z'}],
         'page': 1,
         'page_size': 2,
         'total': 2,
         'total_pages': 1,
         'has_more': False,
         'next_cursor': None}
    monkeypatch.setattr(state,"service_json",service_json)

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/jobs?scope=mine&limit=20&page=1",
            headers={"Authorization": "Bearer " + fixture.token},
        )
        with urlopen(request) as response:
            payload = json.loads(response.read())

    assert payload["success"] is True
    assert payload["scope"] == "mine"
    assert payload["total"] == 2
    assert [job["job_id"] for job in payload["jobs"]] == [
        "job-8176", "job-8141",
    ]
    assert [job["port"] for job in payload["jobs"]] == [8176, 8141]
    assert calls == [(
        8141, "/api/jobs?scope=mine&limit=20&page=1", "user@1",
    )]


def test_public_research_attachment_route_accepts_hash_and_encoded_ref(
    tmp_path, monkeypatch,
):
    raw = b"published source"
    digest = hashlib.sha256(raw).hexdigest()
    reference = f"attachment:sha256:{digest}"
    from tests.manager_browser_fixture import manager_identity,register_report,source_authorization
    fixture=manager_identity(tmp_path,monkeypatch,username="owner")
    state=fixture.state
    library=register_report(fixture,"report-attachment-route")
    projection = {
        "schema_version": 2, "report_id": "report-attachment-route",
        "title": "Report", "language": "zh-Hans", "generation": 1,
        "components": [], "bindings": [], "assets": [],
        "local_resources": [], "related_objects": [],
        "attachments": [{
            "attachment_ref": reference, "attachment_kind": "factor_source",
            "filename": "Example.py", "media_type": "text/plain",
            "content_hash": digest,
            "content_base64": base64.b64encode(raw).decode("ascii"),
        }],
        "projection_hash": "hash",
    }
    result = library.sync({
        "report_id": "report-attachment-route", "owner_ref": "owner",
        "projection": projection,
    })
    library.configure(
        owner_ref="owner", report_id="report-attachment-route", projection=None,
        visibility="public", auto_sync=True, relay_local_files=False,
        authorized_users=[],
    )
    with _running_research_data_plane(state, authorization=source_authorization(fixture)), _running_manager(state) as base_url:
        for suffix in (
            digest,
            "attachment%3Asha256%3A" + digest,
        ):
            with urlopen(Request(
                f"{base_url}/api/public-research/{result['publication_id']}"
                f"/attachments/{suffix}",headers={"Authorization":"Bearer "+fixture.token}
            )) as response:
                assert response.read() == raw



def test_public_research_visibility_marks_only_the_owner_for_local_mapping(tmp_path,monkeypatch):
    from tests.manager_browser_fixture import manager_identity,register_report
    fixture=manager_identity(tmp_path,monkeypatch,username="owner")
    library=register_report(fixture,"report-owner-fact")
    projection = {
        "schema_version": 2, "report_id": "report-owner-fact",
        "title": "Owner fact", "language": "zh-Hans", "generation": 1,
        "components": [], "bindings": [], "assets": [],
        "local_resources": [], "related_objects": [], "attachments": [],
        "projection_hash": "hash-owner-fact",
    }
    library.sync({
        "report_id": projection["report_id"], "owner_ref": "owner",
        "profile_ref": "maxa", "projection": projection,
    })
    library.configure(
        owner_ref="owner", report_id=projection["report_id"], projection=None,
        visibility="public", auto_sync=True, relay_local_files=False,
        authorized_users=[],
    )

    fixture.authority.grant(actor="owner",kind="research_report",ref="report-owner-fact",target="other",scopes=["read","use"])
    with fixture.authority.as_user("owner"):
        owner_rows = library.list_visible("owner")
    with fixture.authority.as_user("other"):
        other_rows = library.list_visible("other")
    assert library.list_visible(None) == []  # The obsolete public flag is not a grant.
    assert owner_rows[0]["is_owned"] is True
    assert other_rows[0]["is_owned"] is False



def test_public_research_local_resource_route_requires_no_login_for_public_report(
    tmp_path, monkeypatch,
):
    raw = b"downloadable local evidence"
    digest = hashlib.sha256(raw).hexdigest()
    resource_id = "b" * 24
    from tests.manager_browser_fixture import manager_identity,register_report,source_authorization
    fixture=manager_identity(tmp_path,monkeypatch,username="owner")
    state=fixture.state
    library=register_report(fixture,"report-local-route")
    projection = {
        "schema_version": 2, "report_id": "report-local-route",
        "title": "Report", "language": "zh-Hans", "generation": 1,
        "components": [], "bindings": [], "assets": [],
        "local_resources": [{
            "resource_id": resource_id, "title": "本地证据", "filename": "evidence.txt",
            "media_type": "text/plain", "available": True, "content_hash": digest,
            "content_base64": base64.b64encode(raw).decode("ascii"),
        }],
        "related_objects": [], "attachments": [], "projection_hash": "hash",
    }
    result = library.sync({
        "report_id": "report-local-route", "owner_ref": "owner", "projection": projection,
    })
    library.configure(
        owner_ref="owner", report_id="report-local-route", projection=None,
        visibility="public", auto_sync=True, relay_local_files=False, authorized_users=[],
    )
    with _running_research_data_plane(state, authorization=source_authorization(fixture)), _running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/public-research/{result['publication_id']}"
            f"/local-resources/{resource_id}",headers={"Authorization":"Bearer "+fixture.token}
        )) as response:
            assert response.read() == raw
            assert "attachment" in response.headers["Content-Disposition"]



def test_local_research_resource_route_is_owner_scoped_and_preserves_filename(
    tmp_path, monkeypatch,
):
    from tests.manager_browser_fixture import manager_identity
    fixture=manager_identity(tmp_path,monkeypatch,username="owner@1")
    state,token=fixture.state,fixture.token
    resource_id = "c" * 24
    monkeypatch.setattr(
        state.client_state,
        "local_research_resource",
        lambda principal, local_ref, requested_id: (
            (b"private local resource", "text/plain", "notes.txt")
            if (principal, local_ref, requested_id) == ("owner@1", "record:branch", resource_id)
            else (_ for _ in ()).throw(ValueError("not found"))
        ),
    )
    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/client/research/record%3Abranch/local-resources/{resource_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urlopen(request) as response:
            assert response.read() == b"private local resource"
            assert response.headers["Content-Type"] == "text/plain"
            assert response.headers["Content-Disposition"] == 'attachment; filename="notes.txt"'



def test_local_research_asset_route_is_owner_scoped_and_inline(
    tmp_path, monkeypatch,
):
    from tests.manager_browser_fixture import manager_identity
    fixture=manager_identity(tmp_path,monkeypatch,username="owner@1")
    state,token=fixture.state,fixture.token
    asset_id = "d" * 24
    monkeypatch.setattr(
        state.client_state,
        "local_research_asset",
        lambda principal, local_ref, requested_id: (
            (b"private figure", "image/png", "figure.png")
            if (principal, local_ref, requested_id) == ("owner@1", "record:branch", asset_id)
            else (_ for _ in ()).throw(ValueError("not found"))
        ),
    )
    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/client/research/record%3Abranch/assets/{asset_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urlopen(request) as response:
            assert response.read() == b"private figure"
            assert response.headers["Content-Type"] == "image/png"
            assert response.headers["Content-Disposition"] == 'inline; filename="figure.png"'



def test_public_research_index_and_chapter_routes_are_bounded(tmp_path,monkeypatch):
    from tests.manager_browser_fixture import manager_identity,register_report,source_authorization
    fixture=manager_identity(tmp_path,monkeypatch,username="owner")
    state=fixture.state
    library=register_report(fixture,"report-chapter-route")
    projection = {
        "schema_version": 2, "report_id": "report-chapter-route",
        "title": "章节路由", "language": "zh-Hans", "generation": 2,
        "components": [
            {"component_id": "chapter-a", "parent_id": None, "kind": "chapter",
             "title": "第一章", "body": "", "content": None},
            {"component_id": "entry-a", "parent_id": "chapter-a", "kind": "entry",
             "title": "内容", "body": "正文", "content": None},
            {"component_id": "chapter-b", "parent_id": None, "kind": "chapter",
             "title": "第二章", "body": "", "content": None},
        ],
        "bindings": [], "assets": [], "local_resources": [],
        "related_objects": [], "attachments": [], "projection_hash": "hash",
    }
    result = library.sync({
        "report_id": "report-chapter-route", "owner_ref": "owner",
        "projection": projection,
    })
    library.configure(
        owner_ref="owner", report_id="report-chapter-route", projection=None,
        visibility="public", auto_sync=True, relay_local_files=False,
        authorized_users=[],
    )
    with _running_manager(state) as base_url:
        with urlopen(Request(f"{base_url}/api/public-research/{result['publication_id']}/index",headers={"Authorization":"Bearer "+fixture.token})) as response:
            index = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/public-research/{result['publication_id']}/chapters/chapter-a",headers={"Authorization":"Bearer "+fixture.token}
        )) as response:
            chapter = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/public-research/{result['publication_id']}"
            "/chapters/chapter-a?metadata=1",headers={"Authorization":"Bearer "+fixture.token}
        )) as response:
            metadata = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/public-research/{result['publication_id']}"
            "/chapters/chapter-a/components/entry-a",headers={"Authorization":"Bearer "+fixture.token}
        )) as response:
            component = json.loads(response.read())

    assert [item["component_id"] for item in index["chapters"]] == ["chapter-a", "chapter-b"]
    assert [item["component_id"] for item in chapter["components"]] == ["chapter-a", "entry-a"]
    assert metadata["content_lazy"] is True
    assert metadata["components"][1]["body"] == ""
    assert component["components"][0]["body"] == "正文"



def test_public_research_publish_and_revoke_routes_are_loopback_only(tmp_path,monkeypatch):
    from tests.report_collaboration_fixture import collaboration_environment
    from tests.server.test_couchdb_research_publication import report
    from tools.cli.release.research_reporting.public_research.object_uploads import projection_hash
    from tools.cli.release.research_reporting.couchdb_branch_publication import publication_path
    from tools.cli.http import HttpClientError
    with collaboration_environment(tmp_path,monkeypatch,report_id="report-public-route") as env:
        alice,bob=env.clients['alice'],env.clients['bob']
        projection=report(generation=3,title="公开标题")
        projection['report_id']='report-public-route'
        projection['projection_hash']=projection_hash(projection)
        path=publication_path(env.research_id,'report-public-route')
        published=alice.session.post(path,{'branch_ref':'main','projection':projection,'expected_revision':None})['publication']
        read_path=path+'/'+published['publication_id']
        mirrored=bob.session.get(read_path)['projection']
        assert mirrored['title'] == '公开标题'
        assert projection_hash(mirrored) == published['projection_hash']
        assert bob.session.download(read_path+'/attachments/research_asset/image-1').content == b'picture'
        env.authority.grant(actor='alice',kind='research_report',ref='report-public-route',target='bob',scopes=[])
        with pytest.raises(HttpClientError) as revoked: bob.session.get(read_path)
        assert revoked.value.status == 403
        assert alice.session.get(read_path)['projection']['projection_hash'] == published['projection_hash']
        assert env.couch.head_writes == 1  # Revocation does not delete history or bytes.
        for retired in ('publish','revoke'):
            with pytest.raises(HttpClientError) as old:
                alice.session.post('/api/research-publications/'+retired,{'publication_id':published['publication_id']})
            assert old.value.status == 410



def test_manager_session_survives_restart_in_sqlite_without_storing_raw_token(tmp_path, monkeypatch):
    from tests.manager_browser_fixture import manager_identity
    fixture = manager_identity(tmp_path, monkeypatch, username="admin@1", admin=True)
    first = fixture.state
    first._sessions[first._token_hash("obsolete-local-token")] = ("admin@1","super_admin",float("inf"))
    assert first.session(fixture.token)["username"] == "admin@1"
    restarted = manager.ManagerState(tmp_path,"python",session_db_path=first.sessions_db_path,
                                    server_id=first.server_id,managed_organizations=("fixture-org",))
    assert restarted.session(fixture.token)["keycloak_subject"] == "subject-0"
    assert restarted.session("obsolete-local-token") is None
    if first.sessions_db_path.exists():
        assert fixture.token.encode() not in first.sessions_db_path.read_bytes()
        assert first.sessions_db_path.stat().st_mode & 0o777 == 0o600
    fixture.sessions.pop(fixture.token)
    assert first.session(fixture.token) is None and restarted.session(fixture.token) is None



def test_manager_does_not_import_legacy_sessions_json(tmp_path) -> None:
    state_root = tmp_path / "manager-state"
    state_root.mkdir()
    legacy_path = state_root / "sessions.json"
    legacy_path.write_text(
        json.dumps({
            "schema_version": 2,
            "sessions": {
                "a" * 64: {
                    "principal": "GTHT@legacy@1",
                    "role": "user",
                    "expires_at": manager.time.time() + 3600,
                },
            },
        }),
        encoding="utf-8",
    )

    state = manager.ManagerState(
        tmp_path, "python", state_root=state_root,
        session_db_path=tmp_path / "manager.sqlite",
    )

    assert state._sessions == {}
    assert legacy_path.exists()


def test_active_manager_session_renews_its_idle_expiry(tmp_path, monkeypatch):
    from tests.manager_browser_fixture import manager_identity
    fixture = manager_identity(tmp_path,monkeypatch)
    with _running_manager(fixture.state) as base_url:
        with urlopen(Request(base_url+"/api/session",headers={"Cookie":"tr-oidc-refresh="+fixture.refresh_token})) as response:
            session = json.loads(response.read())
            cookies = response.headers.get_all("Set-Cookie")
        assert session["username"] == "owner" and fixture.refreshes == [fixture.refresh_token]
        assert any("ft-manager-session="+fixture.token in cookie for cookie in cookies)
        assert any("tr-oidc-refresh=synthetic-rotated" in cookie for cookie in cookies)
        fixture.sessions.pop(fixture.token)
        with pytest.raises(HTTPError) as revoked:
            urlopen(Request(base_url+"/api/session",headers={"Authorization":"Bearer "+fixture.token}))
        assert revoked.value.code == 401



def test_manager_serves_content_addressed_release_assets_directly(
    tmp_path,
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    body = b"verified-release-asset"
    digest = hashlib.sha256(body).hexdigest()
    asset = state.release_root / "assets/beta" / f"{digest}.delta"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(body)

    with _running_manager(state) as base_url:
        with urlopen(
            f"{base_url}/api/client/releases/assets/beta/{digest}.delta"
        ) as response:
            received = response.read()

    assert received == body
    assert response.headers["ETag"] == f'"{digest}"'


def test_removed_legacy_manager_page_returns_not_found(
    tmp_path, monkeypatch
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")
    monkeypatch.setattr(
        manager.Handler,
        "_is_loopback_client",
        lambda _self: False,
    )

    with _running_manager(state) as base_url:
        with urlopen(f"{base_url}/") as response:
            assert response.status == 200
        with pytest.raises(HTTPError) as denied:
            urlopen(f"{base_url}/manager-legacy")

    assert denied.value.code == 404


def test_remote_ui_login_requires_https(tmp_path, monkeypatch):
    from tests.manager_browser_fixture import manager_identity
    fixture = manager_identity(tmp_path,monkeypatch)
    monkeypatch.setattr(manager.Handler,"_client_ip",lambda _self:manager.ipaddress.ip_address("8.8.8.8"))
    with _running_manager(fixture.state) as base_url:
        with pytest.raises(HTTPError) as denied: urlopen(base_url+"/auth/oidc/start")
        assert denied.value.code == 400 and "trusted HTTPS or private LAN" in denied.value.read().decode()
    assert fixture.exchanges == []



def test_public_manager_redirects_to_minimal_login_page_without_registration(tmp_path,monkeypatch):
    from tests.manager_browser_fixture import manager_identity,redirect
    fixture=manager_identity(tmp_path,monkeypatch,public=True)
    with _running_manager(fixture.state) as base_url:
        with urlopen(base_url+"/app") as response:
            body=response.read().decode()
            assert "<title>TradeResearch</title>" in body and 'register-form' not in body
        with urlopen(base_url+"/api/public/entry") as response:
            entry=json.loads(response.read())
        assert entry["authentication_provider"] == "keycloak" and entry["public_registration_enabled"] is False
        assert entry["compliance_notice"] == manager.PUBLIC_DEVICE_COMPLIANCE_NOTICE
        with pytest.raises(HTTPError) as api_denied: urlopen(base_url+"/api/jobs?scope=mine")
        assert api_denied.value.code == 401
        login=redirect(base_url+"/login?next=/app")
        assert login.headers["Location"] == "/auth/oidc/start?next=/app"
        with pytest.raises(HTTPError) as registration:
            urlopen(Request(base_url+"/auth/register",data=b'{"username":"new","password":"synthetic"}',
                method="POST",headers={"Content-Type":"application/json"}))
        assert registration.value.code == 410 and json.loads(registration.value.read())["code"] == "keycloak_registration_required"



def test_public_manager_login_returns_the_authenticated_shell(tmp_path, monkeypatch):
    from tests.manager_browser_fixture import manager_identity,sign_in
    fixture=manager_identity(tmp_path,monkeypatch,username="user@1",public=True)
    with _running_manager(fixture.state) as base_url:
        callback=sign_in(base_url)
        assert callback.headers["Location"] == "/app"
        with urlopen(Request(base_url+"/app",headers={"Authorization":"Bearer "+fixture.token})) as response:
            assert b"<title>TradeResearch</title>" in response.read()
        with urlopen(Request(base_url+"/api/session",headers={"Authorization":"Bearer "+fixture.token})) as response:
            assert json.loads(response.read())["username"] == "user@1"



def test_public_unregistered_device_goes_directly_to_compliance_page(tmp_path,monkeypatch):
    from tests.manager_browser_fixture import manager_identity,redirect
    fixture=manager_identity(tmp_path,monkeypatch,public=True)
    fixture.state.require_device_auth=True
    monkeypatch.setattr(manager.Handler,"_client_ip",lambda _self:manager.ipaddress.ip_address("8.8.8.8"))
    with _running_manager(fixture.state) as base_url:
        with urlopen(base_url+"/app") as response:
            body=response.read().decode()
            assert "<title>TradeResearch</title>" in body and 'register-form' not in body
        with urlopen(base_url+"/api/public/entry") as response: entry=json.loads(response.read())
        assert entry["compliance_notice"] == manager.PUBLIC_DEVICE_COMPLIANCE_NOTICE
        assert entry["require_device_auth"] is True and entry["public_registration_enabled"] is False
        with urlopen(base_url+"/api/device/summary") as response: summary=json.loads(response.read())
        assert summary["public_device_total_count"] == summary["public_user_count"] == 0
        assert summary["count_basis"] == "enabled_device_records"
        assert "devices" not in summary and "users" not in summary
        english=Request(base_url+"/compliance",headers={"Accept-Language":"en-US,en;q=0.9"})
        with urlopen(english) as response: compliance=response.read().decode()
        assert '<html lang="zh-Hans">' in compliance and manager.PUBLIC_DEVICE_COMPLIANCE_NOTICE in compliance
        assert "login-form" not in compliance and "register-form" not in compliance
        assert "白名单用户" not in manager.PUBLIC_DEVICE_COMPLIANCE_NOTICE
        assert redirect(base_url+"/login?next=/app").headers["Location"] == "/auth/oidc/start?next=/app"
        with pytest.raises(HTTPError) as denied:
            urlopen(Request(base_url+"/api/session",headers=_visitor_request_headers("101.133.144.27:7998")))
        assert denied.value.code == 401



def _visitor_request_headers(host: str, *, cookie: str = "") -> dict[str, str]:
    headers = {
        "Host": host,
        "X-Forwarded-Proto": "https",
        "X-Forwarded-For": "8.8.8.8",
    }
    if cookie:
        headers["Cookie"] = cookie
    return headers


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def test_ngrok_root_redirects_to_ip_compliance_with_visitor_grant(
    tmp_path, monkeypatch, visitor_policy,
) -> None:
    monkeypatch.setenv("FACTORTESTER_REQUIRE_LOGIN_FOR_UI", "1")
    monkeypatch.setenv("FACTORTESTER_REQUIRE_DEVICE_AUTH", "1")
    monkeypatch.setenv("FACTORTESTER_PUBLIC_SERVER", "1")
    monkeypatch.setenv(
        "FACTORTESTER_MANAGER_PUBLIC_ENDPOINT",
        "https://101.133.144.27:7998",
    )
    monkeypatch.setenv(
        "FACTORTESTER_PUBLIC_VISITOR_ORIGINS",
        "https://eloquence-drizzly-fencing.ngrok-free.dev",
    )
    state = manager.ManagerState(tmp_path, "python", server_id="public-main")

    opener = build_opener(_NoRedirect())
    with _running_manager(state) as base_url:
        ingress = Request(
            f"{base_url}/",
            headers=_visitor_request_headers(
                "eloquence-drizzly-fencing.ngrok-free.dev",
            ),
        )
        with pytest.raises(HTTPError) as redirected:
            opener.open(ingress)
        assert redirected.value.code == 303
        location = redirected.value.headers["Location"]
        assert location.startswith(
            "https://101.133.144.27:7998/compliance?"
        )
        query = parse_qs(urlparse(location).query)
        grant = query["grant"][0]
        assert "eloquence-drizzly-fencing.ngrok-free.dev" not in location

        target = Request(
            f"{base_url}/compliance?grant={grant}&next=%2F",
            headers=_visitor_request_headers("101.133.144.27:7998"),
        )
        with urlopen(target) as response:
            target_body = response.read().decode("utf-8")

        direct_ip = Request(
            f"{base_url}/compliance",
            headers=_visitor_request_headers("101.133.144.27:7998"),
        )
        with urlopen(direct_ip) as response:
            direct_body = response.read().decode("utf-8")

        visitor = Request(
            f"{base_url}/visitor?grant={grant}&next=%2F",
            headers=_visitor_request_headers("101.133.144.27:7998"),
        )
        with pytest.raises(HTTPError) as redeemed:
            opener.open(visitor)
        assert redeemed.value.code == 303
        visitor_cookie = redeemed.value.headers["Set-Cookie"].split(";", 1)[0]

        consumed = Request(
            f"{base_url}/compliance?grant={grant}",
            headers=_visitor_request_headers("101.133.144.27:7998"),
        )
        with urlopen(consumed) as response:
            consumed_body = response.read().decode("utf-8")

        visitor_login = Request(
            f"{base_url}/login?next=/jobs",
            headers=_visitor_request_headers(
                "101.133.144.27:7998",
                cookie=visitor_cookie,
            ),
        )
        with pytest.raises(HTTPError) as visitor_login_redirect:
            opener.open(visitor_login)
        assert visitor_login_redirect.value.code == 303
        assert visitor_login_redirect.value.headers['Location'] == '/auth/oidc/start?next=/jobs'

    assert 'class="visitor-entry"' in target_body
    assert f"grant={grant}" in target_body
    assert 'class="visitor-entry"' not in direct_body
    assert 'class="visitor-entry"' not in consumed_body


def test_public_session_without_current_origin_device_key_redirects_via_ingress(tmp_path,monkeypatch,visitor_policy):
    from tests.manager_browser_fixture import manager_identity,redirect
    monkeypatch.setenv("FACTORTESTER_MANAGER_PUBLIC_ENDPOINT","https://101.133.144.27:7998")
    monkeypatch.setenv("FACTORTESTER_PUBLIC_VISITOR_ORIGINS","https://eloquence-drizzly-fencing.ngrok-free.dev")
    fixture=manager_identity(tmp_path,monkeypatch,username="alice@default",server_id="public-main",public=True)
    fixture.state.require_device_auth=True
    with _running_manager(fixture.state) as base_url:
        ingress=redirect(Request(base_url+"/jobs",headers=_visitor_request_headers(
            "eloquence-drizzly-fencing.ngrok-free.dev",cookie="ft-manager-session="+fixture.token)))
        assert ingress.headers["Location"].startswith("https://101.133.144.27:7998/compliance?")
        query=parse_qs(urlparse(ingress.headers["Location"]).query)
        assert query["grant"] and query["next"] == ["/jobs"]
        request=Request(base_url+"/api/session",headers=_visitor_request_headers(
            "101.133.144.27:7998",cookie="ft-manager-session="+fixture.token))
        with urlopen(request) as response:
            assert json.loads(response.read())["username"] == "alice@default"
        # Interactive Keycloak identity is sufficient on a new device; a revoked
        # session must never be revived from an obsolete local device session.
        fixture.sessions.pop(fixture.token)
        with pytest.raises(HTTPError) as revoked: urlopen(request)
        assert revoked.value.code == 401



def test_visitor_entry_redirects_to_ip_and_limits_anonymous_capabilities(
    tmp_path, monkeypatch, visitor_policy,
) -> None:
    monkeypatch.setenv("FACTORTESTER_REQUIRE_LOGIN_FOR_UI", "1")
    monkeypatch.setenv("FACTORTESTER_REQUIRE_DEVICE_AUTH", "1")
    monkeypatch.setenv("FACTORTESTER_PUBLIC_SERVER", "1")
    monkeypatch.setenv(
        "FACTORTESTER_MANAGER_PUBLIC_ENDPOINT",
        "https://101.133.144.27:7998",
    )
    monkeypatch.setenv(
        "FACTORTESTER_PUBLIC_VISITOR_ORIGINS",
        "https://eloquence-drizzly-fencing.ngrok-free.dev",
    )
    state = manager.ManagerState(tmp_path, "python", server_id="public-main")
    calls = []

    def aggregate_public_jobs(*, cursor, limit):
        calls.append((cursor, limit))
        return {
            "public": True,
            "jobs": [{"job_id": "job-1"}, {"job_id": "job-2"}],
            "page": 1,
            "total": 99,
            "total_pages": 5,
            "has_more": True,
            "next_cursor": "beyond-20",
        }

    monkeypatch.setattr(state, "aggregate_public_jobs", aggregate_public_jobs)
    opener = build_opener(_NoRedirect())
    ingress_headers = _visitor_request_headers(
        "eloquence-drizzly-fencing.ngrok-free.dev",
    )

    with _running_manager(state) as base_url:
        with pytest.raises(HTTPError) as issued:
            opener.open(Request(
                f"{base_url}/compliance?next=/jobs",
                headers=ingress_headers,
            ))
        assert issued.value.code == 303
        issued_location = issued.value.headers["Location"]
        assert issued_location.startswith(
            "https://101.133.144.27:7998/compliance?"
        )
        assert "eloquence-drizzly-fencing.ngrok-free.dev" not in issued_location
        target_query = parse_qs(urlparse(issued_location).query)
        grant = target_query["grant"][0]

        with pytest.raises(HTTPError) as redeemed:
            opener.open(Request(
                f"{base_url}/visitor?grant={grant}&next=%2Fjobs",
                headers=_visitor_request_headers("101.133.144.27:7998"),
            ))
        assert redeemed.value.code == 303
        assert redeemed.value.headers["Location"] == "/jobs"
        cookie = redeemed.value.headers["Set-Cookie"].split(";", 1)[0]
        assert cookie.startswith("ft-manager-visitor=")

        shell = Request(
            f"{base_url}/",
            headers=_visitor_request_headers(
                "101.133.144.27:7998", cookie=cookie,
            ),
        )
        with urlopen(shell) as response:
            assert response.status == 200
            assert b"<title>TradeResearch</title>" in response.read()

        jobs = Request(
            f"{base_url}/api/jobs?scope=server&limit=100",
            headers=_visitor_request_headers(
                "101.133.144.27:7998", cookie=cookie,
            ),
        )
        with urlopen(jobs) as response:
            payload = json.loads(response.read())
        assert payload["success"] is True
        assert [item["job_id"] for item in payload["jobs"]] == [
            "job-1", "job-2",
        ]
        assert payload["total"] == 2
        assert payload["total_pages"] == 1
        assert payload["has_more"] is False
        assert payload["next_cursor"] is None
        assert calls == [("", 20)]

        artifact_access = Request(
            f"{base_url}/api/jobs/example/artifacts/result.json/access",
            headers=_visitor_request_headers(
                "101.133.144.27:7998", cookie=cookie,
            ),
            method="POST",
        )
        with pytest.raises(HTTPError) as artifact_denied:
            urlopen(artifact_access)
        assert artifact_denied.value.code == 403
        assert "访客模式不能下载生成物" in artifact_denied.value.read().decode()

        login = Request(
            f"{base_url}/auth/login",
            data=b'{"username":"alice","password":"secret"}',
            headers={
                **_visitor_request_headers("101.133.144.27:7998", cookie=cookie),
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with pytest.raises(HTTPError) as login_denied:
            urlopen(login)
        login_payload = json.loads(login_denied.value.read())
        assert login_denied.value.code == 410
        assert login_payload["code"] == "keycloak_login_required"

        login_page = Request(
            f"{base_url}/login?next=/jobs",
            headers=_visitor_request_headers(
                "101.133.144.27:7998", cookie=cookie,
            ),
        )
        with pytest.raises(HTTPError) as account_login:
            opener.open(login_page)
        assert account_login.value.code == 303
        assert account_login.value.headers['Location'] == '/auth/oidc/start?next=/jobs'

        with pytest.raises(HTTPError) as manual:
            opener.open(Request(
                f"{base_url}/visitor?visitor=1",
                headers=_visitor_request_headers("101.133.144.27:7998"),
            ))
        assert manual.value.code == 303
        assert manual.value.headers["Location"].startswith("/compliance?")


def test_public_compliance_page_bootstraps_device_login_with_visible_status():
    from server.manager.http.pages import compliance_page
    body=compliance_page("/app").decode()
    for value in ('id="device-auth-status"','role="status"','aria-live="polite"',
                  "正在确认访问状态", "请使用账户登录", "连接暂时不可用", "暂时无法连接服务"):
        assert value in body
    for value in ('window.addEventListener("online",authenticate)', 'document.addEventListener("visibilitychange"',
                  "MAX_AUTHENTICATION_RUNS=2", "scheduleAuthenticationRetry", "transientFailure",
                  'window.addEventListener("load",startAuthentication', 'redirect:"error"',
                  'mode:"same-origin"', 'credentials:"same-origin"', "window.isSecureContext===false",
                  "challengeNetworkFailed", "verifyNetworkFailed", 'window.location.replace(verified.login_url||nextPath)'):
        assert value in body
    assert 'if(error?.status===403)break;' in body
    assert 'const nextPath="/app"' in body


def test_public_device_auth_auto_logs_bound_user_and_blocks_account_switch(tmp_path,monkeypatch):
    from tests.manager_browser_fixture import manager_identity,sign_in
    from tests.server.test_device_oidc_authorization import KEY,DEVICE
    from server.identity import keycloak_device
    fixture=manager_identity(tmp_path,monkeypatch,username="alice@default",server_id="public-main",public=True)
    state=fixture.state
    state.require_device_auth=True
    monkeypatch.setattr(state.device_registry,"verify",lambda **_values:{"username":"alice@default","device_id":DEVICE,"public_key":KEY})
    monkeypatch.setattr(state.device_registry,"key_binding",lambda **_values:{"public_key":KEY,"enabled":True})
    monkeypatch.setattr(keycloak_device,"oidc_settings",lambda:{"issuer":fixture.authority.issuer})
    allowed={"use":True}
    expected=keycloak_device.device_resource_ref(server_id=state.server_id,identity_id="stable-0",device_id=DEVICE,public_key=KEY)
    def decisions(token,*,resource_type,refs,scope,use_cache):
        assert token == fixture.token and resource_type == "device" and scope == "use" and use_cache is False
        assert refs == [(expected,expected)]
        return {expected} if allowed["use"] else set()
    monkeypatch.setattr(keycloak_device,"keycloak_authorized_objects",decisions)
    with _running_manager(state) as base_url:
        def handoff():
            with urlopen(Request(base_url+"/api/device/challenge",data=b"{}",method="POST",
                headers={"Content-Type":"application/json"})) as response:
                challenge=json.loads(response.read())
            with urlopen(Request(base_url+"/api/device/verify",data=json.dumps({
                "challenge_id":challenge["challenge_id"],"device_id":DEVICE,"public_key":KEY,
                "signature":"registry-verified-test-proof","username":"other"}).encode(),method="POST",
                headers={"Content-Type":"application/json"})) as response:
                value=json.loads(response.read())
                assert response.headers.get("Set-Cookie") is None
            assert value["requires_keycloak"] is True and "token" not in value and "username" not in value
            return value["login_url"]
        callback=sign_in(base_url,start_path=handoff())
        assert callback.headers["Location"] == "/app"
        assert any("ft-manager-session="+fixture.token in value for value in callback.headers.get_all("Set-Cookie"))
        fixture.exchange_token="synthetic-token-1"
        mismatch=sign_in(base_url,start_path=handoff())
        assert mismatch.headers["Location"] == "/app?auth_error=device"
        fixture.exchange_token=fixture.token
        allowed["use"]=False
        revoked=sign_in(base_url,start_path=handoff())
        assert revoked.headers["Location"] == "/app?auth_error=device"



def test_device_session_is_bound_to_its_issuing_origin(tmp_path):
    from tests.server.test_device_oidc_authorization import KEY,DEVICE
    from server.manager.domain.devices import device_public_key_digest
    state=manager.ManagerState(tmp_path,"python",server_id="public-main")
    def ticket():
        return state.device_challenges.issue_device_login_ticket(username="alice@default",device_id=DEVICE,
            origin="https://101.133.144.27:7998",public_key=KEY)
    with pytest.raises(PermissionError):
        state.device_challenges.consume_device_login_ticket(ticket(),origin="https://eloquence-drizzly-fencing.ngrok-free.dev")
    value=ticket()
    assert state.device_challenges.consume_device_login_ticket(value,origin="https://101.133.144.27:7998") == (
        "alice@default",DEVICE,device_public_key_digest(KEY))
    with pytest.raises(PermissionError):
        state.device_challenges.consume_device_login_ticket(value,origin="https://101.133.144.27:7998")



def test_direct_https_manager_accepts_public_ui_login_and_marks_cookie_secure(
    tmp_path, monkeypatch,
) -> None:
    manager.ManagerState(tmp_path, "python")
    handler = object.__new__(manager.Handler)
    handler.server = type("TLSServer", (), {"tls_enabled": True})()
    handler.client_address = ("8.8.8.8", 443)
    handler.headers = {}

    assert handler._has_secure_ui_transport()
    assert "Secure;" in handler._session_cookie("session-token")


def test_private_lan_ui_can_login_over_direct_http(tmp_path, monkeypatch):
    from tests.manager_browser_fixture import manager_identity,sign_in
    fixture = manager_identity(tmp_path,monkeypatch,username="root@1",admin=True)
    monkeypatch.setattr(manager.Handler,"_client_ip",lambda _self:manager.ipaddress.ip_address("10.98.184.25"))
    monkeypatch.setattr(fixture.state,"worktrees",lambda:[])
    with _running_manager(fixture.state) as base_url:
        assert sign_in(base_url).headers["Location"] == "/app"
        with urlopen(Request(base_url+"/api/worktrees",headers={"Authorization":"Bearer "+fixture.token})) as response:
            assert response.status == 200
    assert fixture.exchanges[0][0].startswith("http://127.0.0.1:")



def test_capability_token_is_created_atomically_with_owner_only_mode(
    tmp_path, monkeypatch
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    monkeypatch.setattr(Path, "chmod", lambda self, mode: None)
    previous_umask = os.umask(0)
    try:
        token = state.capability_token()
    finally:
        os.umask(previous_umask)

    assert token
    assert state.capability_path.stat().st_mode & 0o777 == 0o600


def test_worktree_api_uses_opaque_instance_id_without_absolute_path(
    tmp_path, monkeypatch
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")
    source = tmp_path / "private" / "issue-141"
    worktree = manager.Worktree(
        path=source,
        branch="fix/issue-141-secure-manager",
        head="abcdef12",
        label="fix/issue-141-secure-manager",
        port=8141,
    )
    monkeypatch.setattr(state, "worktrees", lambda: [worktree])
    monkeypatch.setattr(manager, "port_in_use", lambda _port: False)

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/worktrees",
            headers={"Authorization": "Bearer test-capability"},
        )
        with urlopen(request) as response:
            raw = response.read().decode("utf-8")

    payload = json.loads(raw)
    item = payload["worktrees"][0]
    assert item["instance_id"].startswith("worktree-")
    assert item["branch"] == "fix/issue-141-secure-manager"
    assert item["head"] == "abcdef12"
    assert "path" not in item
    assert str(source) not in raw


def test_mutation_rejects_legacy_path_and_port_payload(tmp_path, monkeypatch) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")
    called = []
    monkeypatch.setattr(
        state,
        "restart_bundle",
        lambda path, port: called.append((path, port)) or "restarted",
    )

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/restart-bundle",
            data=urlencode({"path": str(tmp_path), "port": "8141"}).encode(),
            headers={
                "Authorization": "Bearer test-capability",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        with pytest.raises(HTTPError) as denied:
            urlopen(request)

    assert denied.value.code == 400
    assert called == []


@pytest.mark.parametrize(
    "action",
    [
        "start", "stop", "restart-api", "restart-bundle", "force-stop",
        "vibe/start", "vibe/stop",
    ],
)
def test_every_mutation_requires_bearer_capability(tmp_path, action) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/{action}",
            data=urlencode({"instance_id": "untrusted"}).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with pytest.raises(HTTPError) as denied:
            urlopen(request)

    assert denied.value.code == 401


def test_mutation_resolves_opaque_instance_id_server_side(tmp_path, monkeypatch) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")
    source = tmp_path / "private" / "issue-141"
    worktree = manager.Worktree(
        path=source,
        branch="fix/issue-141-secure-manager",
        head="abcdef12",
        label="fix/issue-141-secure-manager",
        port=8141,
    )
    monkeypatch.setattr(state, "worktrees", lambda: [worktree])
    called = []
    monkeypatch.setattr(
        state,
        "restart_bundle",
        lambda path, port: called.append((path, port)) or "restarted",
    )
    instance_id = state.instance_id(worktree)

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/restart-bundle",
            data=urlencode({"instance_id": instance_id}).encode(),
            headers={
                "Authorization": "Bearer test-capability",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        with urlopen(request) as response:
            raw = response.read().decode("utf-8")

    assert called == [(source, 8141)]
    assert json.loads(raw) == {
        "success": True,
        "instance_id": instance_id,
        "message": "restarted",
    }
    assert str(source) not in raw


def test_async_mutation_responds_before_the_destructive_action(
    tmp_path,
    monkeypatch,
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")
    source = tmp_path / "private" / "issue-141"
    worktree = manager.Worktree(
        path=source,
        branch="fix/issue-141-secure-manager",
        head="abcdef12",
        label="fix/issue-141-secure-manager",
        port=8141,
    )
    monkeypatch.setattr(state, "worktrees", lambda: [worktree])
    called = []
    scheduled = []
    monkeypatch.setattr(
        state,
        "restart_bundle",
        lambda path, port: called.append((path, port)) or "restarted",
    )
    monkeypatch.setattr(
        state,
        "submit_action",
        lambda operation, label: scheduled.append((operation, label)),
    )
    instance_id = state.instance_id(worktree)

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/restart-bundle",
            data=urlencode({"instance_id": instance_id}).encode(),
            headers={
                "Authorization": "Bearer test-capability",
                "Content-Type": "application/x-www-form-urlencoded",
                "Prefer": "respond-async",
            },
            method="POST",
        )
        with urlopen(request) as response:
            raw = response.read().decode("utf-8")
            assert response.status == 202

    assert json.loads(raw) == {
        "success": True,
        "submitted": True,
        "instance_id": instance_id,
    }
    assert called == []
    operation, label = scheduled[0]
    assert label == f"/restart-bundle {instance_id}"
    operation()
    assert called == [(source, 8141)]


def test_mutation_error_does_not_disclose_managed_path(tmp_path, monkeypatch) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")
    source = tmp_path / "private" / "issue-141"
    worktree = manager.Worktree(
        path=source,
        branch="fix/issue-141-secure-manager",
        head="abcdef12",
        label="fix/issue-141-secure-manager",
        port=8141,
    )
    monkeypatch.setattr(state, "worktrees", lambda: [worktree])

    def fail(_path, _port):
        raise RuntimeError(f"failed under {source}")

    monkeypatch.setattr(state, "restart_bundle", fail)
    instance_id = state.instance_id(worktree)

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/restart-bundle",
            data=urlencode({"instance_id": instance_id}).encode(),
            headers={
                "Authorization": "Bearer test-capability",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        with pytest.raises(HTTPError) as failed:
            urlopen(request)
        raw = failed.value.read().decode("utf-8")

    assert failed.value.code == 409
    assert str(source) not in raw


def test_worktree_api_does_not_leak_filesystem_paths(
    tmp_path, monkeypatch
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")
    source = tmp_path / "private" / "issue-141"
    worktree = manager.Worktree(
        path=source,
        branch="fix/issue-141-secure-manager",
        head="abcdef12",
        label="fix/issue-141-secure-manager",
        port=8141,
    )
    monkeypatch.setattr(state, "worktrees", lambda: [worktree])
    monkeypatch.setattr(manager, "port_in_use", lambda _port: False)

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/worktrees",
            headers={"Authorization": "Bearer test-capability"},
        )
        with urlopen(request) as response:
            payload = json.loads(response.read())

    raw = json.dumps(payload)
    assert str(source) not in raw
    assert str(manager.VIBE_TRADING_ROOT) not in raw
    assert "path" not in payload["worktrees"][0]
    assert payload["worktrees"][0]["instance_id"] == state.instance_id(worktree)


def test_loopback_same_origin_does_not_authorize_manager_action(
    tmp_path, monkeypatch
) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")
    source = tmp_path / "private" / "issue-141"
    worktree = manager.Worktree(
        path=source,
        branch="fix/issue-141-secure-manager",
        head="abcdef12",
        label="fix/issue-141-secure-manager",
        port=8141,
    )
    monkeypatch.setattr(state, "worktrees", lambda: [worktree])
    called = []
    monkeypatch.setattr(
        state,
        "start",
        lambda path, port: called.append((path, port)) or "started",
    )

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/start",
            data=urlencode({
                "instance_id": state.instance_id(worktree),
            }).encode(),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Origin": base_url,
            },
            method="POST",
        )
        with pytest.raises(HTTPError) as denied:
            urlopen(request)

    assert denied.value.code == 401
    assert called == []


@pytest.mark.parametrize("branch", ["main", "master"])
def test_primary_branch_uses_fixed_port_8000(tmp_path, monkeypatch, branch) -> None:
    worktree = tmp_path / "repo"
    worktree.mkdir()
    porcelain = (
        f"worktree {worktree}\n"
        "HEAD abcdef1234567890\n"
        f"branch refs/heads/{branch}\n\n"
    )
    monkeypatch.setattr(
        manager.subprocess,
        "check_output",
        lambda *args, **kwargs: porcelain,
    )

    result = manager.ManagerState(worktree, "python").worktrees()

    assert len(result) == 1
    assert result[0].branch == branch
    assert result[0].port == 8000


def test_service_load_projects_live_daemon_health() -> None:
    assert manager.ManagerState._load_from_health({
        "active_executors": 2,
        "active_planners": 1,
        "queue_depth": 4,
    }) == {
        "load": 10.0,
        "active_jobs": 3,
        "queue_depth": 4,
    }


def test_detached_manager_exposes_configured_fixed_service_instance(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.setattr(
        manager.ManagerState,
        "_worktree_entries",
        lambda self: [
            {
                "worktree": str(tmp_path),
                "HEAD": "e5707434d001991c89871f743a0583086d393c6e",
            },
        ],
    )
    monkeypatch.setattr(
        manager.ManagerState,
        "_revision_for_path",
        lambda self, path=None: "e" * 40,
    )
    state = manager.ManagerState(
        tmp_path,
        "python",
        server_role="main",
        fixed_port=8000,
        fixed_branch="main",
    )

    result = state.worktrees()

    assert [(item.branch, item.port, item.path) for item in result] == [
        ("main", 8000, tmp_path.resolve()),
    ]
    assert state.worktree_for_instance(state.instance_id(result[0])) == result[0]


def test_federation_registration_advertises_online_issue_worktree_ports(
    tmp_path, monkeypatch,
) -> None:
    state = manager.ManagerState(
        tmp_path,
        "python",
        server_role="feat",
        server_id="local-feat",
    )
    routes = [
        manager.ServiceRoute(
            server_id="local-feat", role="feat", branch="fix/issue-141-demo",
            revision="a" * 40, port=8141, online=True,
        ),
        manager.ServiceRoute(
            server_id="local-feat", role="feat", branch="fix/issue-152-demo",
            revision="b" * 40, port=8152, online=True,
        ),
        manager.ServiceRoute(
            server_id="local-feat", role="feat", branch="fix/issue-160-demo",
            revision="c" * 40, port=8160, online=False,
        ),
    ]
    monkeypatch.setattr(
        state,
        "local_service_routes",
        lambda include_offline=True: routes if include_offline else routes[:2],
    )

    payload = state.federation_registration_payload(
        "http://local.example:7998",
    )

    assert state.advertised_federation_ports() == (8141, 8152)
    assert [item["port"] for item in payload["ports"]] == [8141, 8152]
    assert "artifact_endpoint" not in payload


def test_federation_attachment_allows_automatic_port_discovery(
    tmp_path, monkeypatch,
) -> None:
    state = manager.ManagerState(tmp_path, "python", server_role="feat")
    monkeypatch.setattr(
        state,
        "local_service_routes",
        lambda include_offline=True: [],
    )
    started = []
    monkeypatch.setattr(
        state,
        "start_federation_announcer",
        lambda **kwargs: started.append(kwargs),
    )

    result = state.update_federation_config({
        "enabled": True,
        "bootstrap_url": "http://10.77.0.2:17998/api/federation/register",
        "public_endpoint": "https://local.example:7998",
        "registration_token": "registration-token",
        "ports": [],
    })

    assert result["config"]["ports"] == []
    assert started[0]["bootstrap_url"] == (
        "http://10.77.0.2:17998/api/federation/register"
    )
    assert started[0]["ports"] == ()
    assert "artifact_endpoint" not in started[0]


def test_federation_attachment_repairs_stale_wireguard_public_endpoint(
    tmp_path, monkeypatch,
) -> None:
    state = manager.ManagerState(
        tmp_path,
        "python",
        server_role="feat",
        server_id="local-feat",
    )
    state.manager_public_endpoint = "http://192.168.1.10:7998"
    started = []
    monkeypatch.setattr(
        state,
        "start_federation_announcer",
        lambda **kwargs: started.append(kwargs),
    )

    result = state.update_federation_config({
        "enabled": True,
        "bootstrap_url": "http://10.77.0.2:17998/api/federation/register",
        "public_endpoint": "http://10.77.0.3:7998",
        "registration_token": "registration-token",
        "ports": [],
    })

    assert result["config"]["public_endpoint"] == (
        "http://192.168.1.10:7998"
    )
    assert started[0]["endpoint"] == "http://192.168.1.10:7998"


def test_cleanup_detached_worktrees_removes_snapshots_and_prunes(tmp_path, monkeypatch) -> None:
    detached = tmp_path / ".workspace" / "manager-sources" / "detached"
    detached.mkdir(parents=True)
    porcelain = (
        f"worktree {tmp_path}\n"
        "HEAD e5707434d001991c89871f743a0583086d393c6e\n"
        "branch refs/heads/main\n\n"
        f"worktree {detached}\n"
        "HEAD 689e141e78c90d5cbb6d7b96e236919056db7525\n"
        "detached\n\n"
    )
    commands = []
    monkeypatch.setattr(
        manager.subprocess,
        "check_output",
        lambda *args, **kwargs: porcelain,
    )
    monkeypatch.setattr(
        manager.subprocess,
        "run",
        lambda command, **kwargs: commands.append(command),
    )
    state = manager.ManagerState(tmp_path, "python")

    removed = state.cleanup_detached_worktrees()

    assert removed == [detached.resolve()]
    assert commands[0][:4] == ["git", "worktree", "remove", "--force"]
    assert commands[1] == ["git", "worktree", "prune", "--expire", "now"]


def test_cleanup_detached_worktrees_skips_bare_repository_marker(tmp_path, monkeypatch) -> None:
    detached = tmp_path / ".workspace" / "manager-sources" / "detached"
    detached.mkdir(parents=True)
    bare = tmp_path / "repo.git"
    porcelain = (
        f"worktree {tmp_path}\n"
        "HEAD e5707434d001991c89871f743a0583086d393c6e\n"
        "branch refs/heads/main\n\n"
        f"worktree {bare}\n"
        "bare\n\n"
        f"worktree {detached}\n"
        "HEAD 689e141e78c90d5cbb6d7b96e236919056db7525\n"
        "detached\n\n"
    )
    commands = []
    monkeypatch.setattr(
        manager.subprocess,
        "check_output",
        lambda *args, **kwargs: porcelain,
    )
    monkeypatch.setattr(
        manager.subprocess,
        "run",
        lambda command, **kwargs: commands.append(command),
    )
    state = manager.ManagerState(tmp_path, "python")

    assert state.cleanup_detached_worktrees() == [detached.resolve()]
    assert commands[0][-1] == str(detached.resolve())
    assert commands[1] == ["git", "worktree", "prune", "--expire", "now"]


def test_cleanup_detached_worktrees_leaves_missing_paths_to_prune(tmp_path, monkeypatch) -> None:
    missing = tmp_path / ".workspace" / "manager-sources" / "missing-detached"
    porcelain = (
        f"worktree {tmp_path}\n"
        "HEAD e5707434d001991c89871f743a0583086d393c6e\n"
        "branch refs/heads/main\n\n"
        f"worktree {missing}\n"
        "HEAD 689e141e78c90d5cbb6d7b96e236919056db7525\n"
        "detached\n\n"
    )
    commands = []
    monkeypatch.setattr(
        manager.subprocess,
        "check_output",
        lambda *args, **kwargs: porcelain,
    )
    monkeypatch.setattr(
        manager.subprocess,
        "run",
        lambda command, **kwargs: commands.append(command),
    )
    state = manager.ManagerState(tmp_path, "python")

    assert state.cleanup_detached_worktrees() == []
    assert commands == [["git", "worktree", "prune", "--expire", "now"]]


def test_cleanup_detached_worktrees_preserves_active_manager_source(
    tmp_path, monkeypatch,
) -> None:
    repository = tmp_path / "repo"
    repository.mkdir()
    active_source = repository / ".workspace" / "manager-sources" / ("a" * 40)
    active_source.mkdir(parents=True)
    product_docs = active_source / "product_docs"
    product_docs.mkdir()
    (product_docs / "getting-started.md").write_text(
        "## Getting started {#getting-started}\n\nTemporary manager fixture.\n",
        encoding="utf-8",
    )
    (product_docs / "manifest.json").write_text(
        json.dumps({
            "schema_version": 1,
            "title": "Fixture docs",
            "default_page": "getting-started",
            "sections": [{
                "id": "guide",
                "title": "Guide",
                "pages": [{
                    "slug": "getting-started",
                    "title": "Getting started",
                    "summary": "Fixture",
                    "kind": "guide",
                    "source": "getting-started.md",
                }],
            }],
        }),
        encoding="utf-8",
    )
    porcelain = (
        f"worktree {repository}\n"
        "HEAD e5707434d001991c89871f743a0583086d393c6e\n"
        "branch refs/heads/main\n\n"
        f"worktree {active_source}\n"
        "HEAD 689e141e78c90d5cbb6d7b96e236919056db7525\n"
        "detached\n\n"
    )
    commands = []
    monkeypatch.setattr(manager, "_REPO_ROOT", active_source)
    monkeypatch.setattr(
        manager.subprocess,
        "check_output",
        lambda *args, **kwargs: porcelain,
    )
    monkeypatch.setattr(
        manager.subprocess,
        "run",
        lambda command, **kwargs: commands.append(command),
    )
    state = manager.ManagerState(repository, "python")

    assert state.cleanup_detached_worktrees() == []
    assert commands == [["git", "worktree", "prune", "--expire", "now"]]


def test_cleanup_detached_worktrees_preserves_external_release(
    tmp_path, monkeypatch,
) -> None:
    repository = tmp_path / "repo"
    repository.mkdir()
    release = tmp_path / "deploy" / "releases" / ("b" * 40)
    release.mkdir(parents=True)
    porcelain = (
        f"worktree {repository}\n"
        "HEAD e5707434d001991c89871f743a0583086d393c6e\n"
        "branch refs/heads/main\n\n"
        f"worktree {release}\n"
        f"HEAD {'b' * 40}\n"
        "detached\n\n"
    )
    commands = []
    monkeypatch.setattr(
        manager.subprocess,
        "check_output",
        lambda *args, **kwargs: porcelain,
    )
    monkeypatch.setattr(
        manager.subprocess,
        "run",
        lambda command, **kwargs: commands.append(command),
    )
    state = manager.ManagerState(repository, "python")

    assert state.cleanup_detached_worktrees() == []
    assert release.exists()
    assert commands == [["git", "worktree", "prune", "--expire", "now"]]


def test_worktrees_hide_immutable_manager_source_cache(tmp_path, monkeypatch) -> None:
    repository = tmp_path / "repo"
    repository.mkdir()
    manager_source = repository / ".workspace" / "manager-sources" / ("a" * 40)
    manager_source.mkdir(parents=True)
    service = repository / ".workspace" / "fix" / "issue-141-client"
    service.mkdir(parents=True)
    porcelain = (
        f"worktree {repository}\n"
        "HEAD e5707434d001991c89871f743a0583086d393c6e\n"
        "branch refs/heads/main\n\n"
        f"worktree {manager_source}\n"
        f"HEAD {'a' * 40}\n"
        "detached\n\n"
        f"worktree {service}\n"
        "HEAD 689e141e78c90d5cbb6d7b96e236919056db7525\n"
        "branch refs/heads/fix/issue-141-client\n\n"
    )
    monkeypatch.setattr(
        manager.subprocess,
        "check_output",
        lambda *args, **kwargs: porcelain,
    )

    worktrees = manager.ManagerState(repository, "python").worktrees()

    assert [item.branch for item in worktrees] == ["main", "fix/issue-141-client"]
    assert [item.port for item in worktrees] == [8000, 8141]


def test_worktrees_skip_bare_repository_entry(tmp_path, monkeypatch) -> None:
    repository = tmp_path / "repo"
    repository.mkdir()
    porcelain = (
        f"worktree {repository}.git\n"
        "bare\n\n"
        f"worktree {repository}\n"
        "HEAD e5707434d001991c89871f743a0583086d393c6e\n"
        "branch refs/heads/main\n\n"
    )
    monkeypatch.setattr(
        manager.subprocess,
        "check_output",
        lambda *args, **kwargs: porcelain,
    )

    worktrees = manager.ManagerState(repository, "python").worktrees()

    assert [(item.branch, item.port) for item in worktrees] == [("main", 8000)]


def test_explicit_service_stop_clears_restart_intent(tmp_path, monkeypatch) -> None:
    path = tmp_path / "issue-141-service"
    path.mkdir()
    (path / "start_server.py").write_text("", encoding="ascii")
    (path / "scripts").mkdir()
    (path / "scripts" / "research_job_planner.py").write_text(
        "", encoding="ascii",
    )
    worktree = manager.Worktree(
        path=path,
        branch="fix/issue-141-service",
        head="abc12345",
        label="fix/issue-141-service",
        port=8141,
    )

    monkeypatch.setattr(
        manager.subprocess,
        "Popen",
        lambda command, **_kwargs: _Process(command),
    )
    monkeypatch.setattr(
        manager.subprocess, "check_output", lambda *args, **kwargs: "abc123\n",
    )
    monkeypatch.setattr(manager, "port_in_use", lambda _port: False)
    monkeypatch.setattr(
        manager.ManagerState, "worktrees", lambda _self: [worktree],
    )
    monkeypatch.setattr(
        manager.ManagerState,
        "_terminate",
        staticmethod(lambda process: setattr(process, "returncode", 0)),
    )

    state = manager.ManagerState(
        path, "python", state_root=tmp_path / "manager-state",
    )
    state.start(path, 8141)
    state.stop(path, force=True)

    restarted = manager.ManagerState(
        path, "python", state_root=tmp_path / "manager-state",
    )
    assert restarted.restore_desired_services() == []
    assert not restarted.is_running(path)


def test_service_env_adds_repo_harness_without_losing_pythonpath(
    tmp_path,
    monkeypatch,
) -> None:
    existing = os.pathsep.join(["/existing/one", "/existing/two"])
    monkeypatch.setenv("PYTHONPATH", existing)
    monkeypatch.setattr(
        manager.subprocess,
        "check_output",
        lambda *args, **kwargs: "abc123\n",
    )
    state = manager.ManagerState(tmp_path, "python")

    env, _, _ = state._service_env(tmp_path, 8000)

    entries = env["PYTHONPATH"].split(os.pathsep)
    assert entries == ["/existing/one", "/existing/two"]
    assert env["FACTORTESTER_SERVICE_HOST"] == "127.0.0.1"


def test_federation_settings_offer_only_online_service_ports(
    tmp_path, monkeypatch,
) -> None:
    from tests.manager_browser_fixture import manager_identity
    fixture=manager_identity(tmp_path,monkeypatch,username="admin@default",admin=True)
    state, token = fixture.state, fixture.token
    routes = [
        manager.ServiceRoute(
            server_id=state.server_id,
            role="feat",
            branch="fix/issue-141-online",
            revision="a" * 40,
            port=8141,
            endpoint="http://127.0.0.1:7998",
            online=True,
        ),
        manager.ServiceRoute(
            server_id=state.server_id,
            role="feat",
            branch="fix/issue-999-offline",
            revision="b" * 40,
            port=8999,
            endpoint="http://127.0.0.1:7998",
            online=False,
        ),
    ]
    monkeypatch.setattr(
        state,
        "local_service_routes",
        lambda *, include_offline=True: (
            routes if include_offline else [route for route in routes if route.online]
        ),
    )

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/federation/config",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urlopen(request) as response:
            payload = json.loads(response.read())

    assert [item["port"] for item in payload["available_ports"]] == [8141]


def test_manager_starts_and_stops_vibe_on_fixed_port(tmp_path, monkeypatch) -> None:
    vibe_root = tmp_path / "Vibe-Trading-Integration"
    executable = vibe_root / ".conda" / "bin" / "vibe-trading"
    executable.parent.mkdir(parents=True)
    executable.write_text("", encoding="ascii")
    created = []

    def fake_popen(command, **kwargs):
        process = _Process(command)
        created.append((process, kwargs))
        return process

    monkeypatch.setattr(manager, "VIBE_TRADING_ROOT", vibe_root)
    monkeypatch.setattr(manager, "port_in_use", lambda port: False)
    monkeypatch.setattr(manager.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        manager.ManagerState,
        "_terminate",
        staticmethod(lambda process: setattr(process, "returncode", 0)),
    )
    state = manager.ManagerState(tmp_path, "python")

    message = state.start_vibe()

    assert "started Vibe-Trading" in message
    assert state.vibe_running()
    assert created[0][0].command == [
        str(executable),
        "serve",
        "--host", "127.0.0.1",
        "--port", "7899",
    ]
    assert created[0][1]["cwd"] == vibe_root
    assert state.stop_vibe() == "stopped Vibe-Trading"
    assert not state.vibe_running()


def test_worktree_api_exposes_vibe_status(tmp_path, monkeypatch) -> None:
    state = manager.ManagerState(tmp_path, "python")
    state.capability_path.write_text("test-capability", encoding="ascii")
    monkeypatch.setattr(state, "worktrees", lambda: [])
    monkeypatch.setattr(state, "vibe_running", lambda: False)
    monkeypatch.setattr(manager, "port_in_use", lambda _port: False)

    with _running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/worktrees",
            headers={"Authorization": "Bearer test-capability"},
        )
        with urlopen(request) as response:
            payload = json.loads(response.read())

    assert payload["vibe_trading"] == {
        "instance_id": "service-vibe-trading",
        "port": 7899,
        "running": False,
        "port_in_use": False,
    }
