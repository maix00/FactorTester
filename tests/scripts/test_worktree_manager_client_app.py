from __future__ import annotations

import inspect
import json
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import pytest

from server.manager import runtime as manager
from server.manager.http import catalog_routes
from server.manager.http.job_proxy_routes import _SERVICE_WRITE_PATTERNS
from server.manager.services.client_state import ClientStateService
from server.manager.services.factor_source_hydration import FactorSourceHydrator
from server.manager.services.test_authoring import (
    TestAuthoringResponse as _TestAuthoringResponse,
)
from server.manager.services.test_authoring import (
    TestAuthoringService,
)
from server.manager.storage.control_db import ControlDatabaseUnavailable
from server.manager.storage.preferences import UserPreferenceStore
from server.manager.http.gateway import GatewayResponse
from server.manager.domain.federation import ServiceRoute
from server.manager import web_assets as research_static
from server.modules.custom_factors import factor_set_registry
from server.services.factor_source_catalog import FactorSourceCatalog
from server.services.factor_source_manifest import FactorSourceManifest
from server.services import research_configurations

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def running_manager(state):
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


def authenticated_state(tmp_path):
    state = manager.ManagerState(
        tmp_path,
        "python",
        session_db_path=tmp_path / "manager-sessions.sqlite",
    )
    state._sessions[state._token_hash("user-token")] = (
        "user@1", "user", float("inf"),
    )
    # This route harness isolates HTTP routing from the OIDC provider. Its
    # old password-session tuples are test inputs, never a production bypass.
    def verified_session(token):
        row = state._sessions.get(state._token_hash(token))
        if not row:
            return None
        username, role = row[:2]
        return {"username": username, "role": role, "alias": username,
                "keycloak_subject": "test-subject:" + username,
                "keycloak_issuer": "https://test.invalid/realms/routes",
                "keycloak_roles": ["admin_console:manage"] if role == "super_admin" else []}
    state.session = verified_session
    return state



@pytest.mark.parametrize(
    ("path", "method_name"),
    (
        (
                "/api/factor-library/family-sources/public/MmClose2High/versions/current",
            "version",
        ),
        (
            (
                    "/api/factor-library/family-sources/custom/SubordinateFactor"
                "/versions/current?owner_username=GTHT%40child%401"
            ),
            "version",
        ),
        (
            (
                    "/api/factor-library/family-sources/custom/Momentum/versions"
                "?owner_username=GTHT%40child%401"
            ),
            "versions",
        ),
    ),
)
def test_factor_family_source_detail_uses_manager_catalog_without_gateway(
    tmp_path, monkeypatch, path: str, method_name: str,
) -> None:
    state = authenticated_state(tmp_path)
    calls = []

    class RejectGlobalApplicationLock:
        def __enter__(self):
            raise AssertionError("source object reads must not stall the application lock")

        def __exit__(self, *_args):
            return False

    def read(_catalog, principal, kind, factor_id, *args, **kwargs):
        calls.append((principal, kind, factor_id, args, kwargs))
        return {"success": True, "source_code": "available", "versions": []}

    # This is the HTTP/catalog wiring test. Current-family authorization and
    # tombstone/byte resolution are covered by test_factor_family_current.
    monkeypatch.setattr(
        "server.manager.services.factor_family_current.ensure_current_family",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        manager.Handler, "_require_factor_source_read",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(FactorSourceCatalog, method_name, read)
    state.application_request_lock = RejectGlobalApplicationLock()
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail("factor source must not use a business port"),
    )
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}{path}",
            headers={"Authorization": "Bearer user-token"},
        )) as response:
            value = json.loads(response.read())

    assert value["success"] is True
    assert calls[0][:3] in {
        ("user@1", "public", "MmClose2High"),
        ("user@1", "custom", "SubordinateFactor"),
        ("user@1", "custom", "Momentum"),
    }


@pytest.mark.parametrize(
    ("path", "expected_ref"),
    (
        (
            "/api/factor-library/family-sources/public/MmClose2High/versions/current",
            "public:MmClose2High",
        ),
        (
            (
                "/api/factor-library/family-sources/custom/SubordinateFactor"
                "/versions/current?owner_username=child%401"
            ),
            "child@1:SubordinateFactor",
        ),
    ),
)
def test_missing_factor_source_is_hydrated_once_before_detail_retry(
    tmp_path, monkeypatch, path: str, expected_ref: str,
) -> None:
    state = authenticated_state(tmp_path)
    calls = []
    hydrated = []

    def read(*_args, **_kwargs):
        calls.append(True)
        if len(calls) == 1:
            raise FileNotFoundError("missing")
        return {"success": True, "source_code": "available"}

    def hydrate(_hydrator, factor_ref, *, principal, fingerprint=""):
        assert fingerprint == "", "current source fallback must not pin a historical version"
        hydrated.append((factor_ref, principal))
        return True

    monkeypatch.setattr(
        "server.manager.services.factor_family_current.ensure_current_family",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(FactorSourceCatalog, "version", read)
    monkeypatch.setattr(FactorSourceHydrator, "hydrate", hydrate)
    monkeypatch.setattr(
        manager.Handler, "_require_factor_source_read",
        lambda *_args, **_kwargs: None,
    )
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}{path}",
            headers={"Authorization": "Bearer user-token"},
        )) as response:
            value = json.loads(response.read())

    assert value["source_code"] == "available"
    assert hydrated == [(expected_ref, "user@1")]
    assert len(calls) == 2


def test_factor_source_detail_does_not_hydrate_an_unreadable_owner(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        "server.identity.keycloak_authorization.keycloak_factor_source_permission",
        lambda *_args, **_kwargs: False,
    )
    def reject_source(*_args, **_kwargs):
        raise PermissionError("forbidden")

    def reject_hydration(*_args, **_values):
        raise AssertionError("an unreadable source must not be hydrated")

    monkeypatch.setattr(FactorSourceCatalog, "version", reject_source)
    monkeypatch.setattr(FactorSourceHydrator, "hydrate", reject_hydration)
    with running_manager(state) as base_url, pytest.raises(HTTPError) as raised:
        urlopen(Request(
            f"{base_url}/api/factor-library/family-sources/custom/Secret"
            "/versions/current?owner_username=unreadable%401",
            headers={"Authorization": "Bearer user-token"},
        ))

    assert raised.value.code == 403


def test_strategy_library_patch_uses_manager_application_route(tmp_path, monkeypatch) -> None:
    state = authenticated_state(tmp_path)
    state.account_domain_sync = None
    monkeypatch.setattr(
        state.client_state, "_refresh_account_domain_async",
        lambda *_args, **_kwargs: None,
    )
    from server.identity.keycloak_authorization import VerifiedRequestIdentity
    monkeypatch.setattr(
        "server.identity.keycloak_authorization.keycloak_request_identity",
        lambda: VerifiedRequestIdentity(
            token="user-token", issuer="https://test.invalid/realms/routes",
            subject="test-subject:user@1", username="user@1",
        ),
    )
    monkeypatch.setattr(
        "server.identity.keycloak_authorization.ensure_keycloak_resource",
        lambda **_values: "test-resource",
    )
    monkeypatch.setattr(
        "server.identity.keycloak_authorization.keycloak_authorized_many",
        lambda _token, *, permissions, **_values: {
            (uri, scope): True for uri, _name, scope in permissions
        },
    )
    headers = {
        "Authorization": "Bearer user-token",
        "Content-Type": "application/json",
    }
    with running_manager(state) as base_url:
        try:
            created_response = urlopen(Request(
                f"{base_url}/api/strategy-library/strategies",
                data=json.dumps({
                    "name": "Route strategy",
                    "entrypoint": "Demo",
                    "source_code": (
                        "from nautilus_trader.trading import Strategy\n"
                        "class Demo(Strategy):\n"
                        "    def on_bar(self, bar):\n"
                        "        return None\n"
                    ),
                }).encode(),
                method="POST",
                headers=headers,
            ))
        except HTTPError as error:
            pytest.fail(error.read().decode("utf-8", errors="replace"))
        with created_response as response:
            created = json.loads(response.read())
        strategy_ref = quote(created["strategy"]["strategy_ref"], safe="")
        with urlopen(Request(
            f"{base_url}/api/strategy-library/strategies/{strategy_ref}",
            data=b'{"visibility":"public"}',
            method="PATCH",
            headers=headers,
        )) as response:
            value = json.loads(response.read())

    assert created["success"] is True
    assert response.status == 200
    assert value["strategy"]["visibility"] == "public"


def test_manager_session_can_resume_authorized_maintenance_on_selected_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(state, "preferred_service_port", lambda: 8141)
    monkeypatch.setattr(state, "service_ports", lambda: [8141])
    calls = []

    def request(**values):
        calls.append(values)
        return manager.GatewayResponse(
            status=200,
            body=b'{"success":true,"resume":{"packet_bytes":512}}',
            content_type="application/json",
        )

    monkeypatch.setattr(state.gateway, "request", request)
    body = b'{"role":"server_maintenance"}'
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/agent-flow/agents/root/resume?port=8141",
            data=body,
            method="POST",
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            value = json.loads(response.read())

    assert value["resume"]["packet_bytes"] == 512
    assert calls == [{
        "port": 8141,
        "path": "/api/agent-flow/agents/root/resume",
        "principal": "user@1",
        "method": "POST",
        "body": body,
        "content_type": "application/json",
        "delegated_user_token": "user-token",
    }]


def test_test_configuration_writes_are_manager_owned_without_service_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    calls = []

    class Authoring:
        @staticmethod
        def handles(path, method):
            return path == "/api/test-authoring/workspaces/workspace-one/configuration" and method == "PUT"

        @staticmethod
        def write(method, path, *, owner, payload):
            calls.append({
                "method": method, "path": path, "owner": owner,
                "payload": payload,
            })
            return _TestAuthoringResponse({
                "success": True,
                "configuration": {"revision": 2},
            })

    state.test_authoring = Authoring()
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail("authoring must not use a service gateway"),
    )
    monkeypatch.setattr(
        state, "service_ports",
        lambda: pytest.fail("authoring must not inspect service ports"),
    )
    body = b'{"expected_revision":1,"payload":{}}'
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/test-authoring/workspaces/workspace-one/configuration?port=8141",
            data=body,
            method="PUT",
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            value = json.loads(response.read())

    assert value["configuration"]["revision"] == 2
    assert calls == [{
        "method": "PUT",
        "path": "/api/test-authoring/workspaces/workspace-one/configuration",
        "owner": "user@1",
        "payload": {"expected_revision": 1, "payload": {}},
    }]


def test_configuration_snapshot_is_manager_owned_without_service_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    calls = []
    service = TestAuthoringService()
    state.test_authoring = service

    def create_snapshot(**values):
        calls.append(values)
        return {
            "snapshot_id": "snapshot-one",
            "snapshot_revision": 1,
        }

    from server.services import research_configuration_snapshots
    monkeypatch.setattr(
        research_configuration_snapshots, "create_snapshot", create_snapshot,
    )
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail("snapshot must not use a service gateway"),
    )
    monkeypatch.setattr(
        state, "service_ports",
        lambda: pytest.fail("snapshot must not inspect service ports"),
    )
    body = json.dumps({
        "source_workspace_id": "workspace-one",
        "source_configuration_id": "configuration-one",
        "source_configuration_revision": 2,
        "name": "preview-one",
    }).encode()
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/test-authoring/workspaces/workspace-one/configuration-snapshots",
            data=body,
            method="POST",
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            value = json.loads(response.read())

    assert value["snapshot"] == {
        "snapshot_id": "snapshot-one",
        "snapshot_revision": 1,
    }
    assert calls == [{
        "owner": "user@1",
        "workspace_id": "workspace-one",
        "source_workspace_id": "workspace-one",
        "source_configuration_id": "configuration-one",
        "source_configuration_revision": 2,
        "name": "preview-one",
    }]


def test_workspace_draft_delete_is_manager_owned_without_service_port(
    monkeypatch,
) -> None:
    service = TestAuthoringService()
    calls = []
    from server.services import research_workspaces

    monkeypatch.setattr(
        research_workspaces,
        "delete_draft_workspace",
        lambda **values: calls.append(values) or {"deleted": True},
    )
    assert service.handles("/api/test-authoring/workspaces/workspace-one", "DELETE") is True
    assert service.handles("/api/workspaces/workspace-one", "DELETE") is False
    assert service.handles("/api/backtest/settings/ic_test", "GET") is False
    assert service.handles("/api/testers/modules", "GET") is False
    response = service.write(
        "DELETE", "/api/test-authoring/workspaces/workspace-one",
        owner="user@1", payload={},
    )

    assert response.payload == {
        "success": True, "deleted": True,
    }
    assert calls == [{"workspace_id": "workspace-one", "owner": "user@1"}]


def test_configuration_schema_is_available_without_execution_service(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail("settings must not use a service gateway"),
    )
    monkeypatch.setattr(
        state, "service_ports",
        lambda: pytest.fail("configuration schema must not inspect service ports"),
    )
    headers = {"Authorization": "Bearer user-token"}
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/test-authoring/configuration-schema?locale=zh",
            headers=headers,
        )) as response:
            contract = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/jobs/artifact-capabilities?port=8141",
            headers=headers,
        )) as response:
            outputs = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/product-library/data-source-categories?port=8141",
            headers=headers,
        )) as response:
            categories = json.loads(response.read())

    assert contract["success"] is True
    assert contract["configuration_schema_version"] == 3
    assert contract["schema"]["type"] == "object"
    assert outputs["outputs"]
    assert isinstance(categories["categories"], list)


def test_test_workbench_first_load_is_concurrent_and_service_port_free(
    tmp_path, monkeypatch,
) -> None:
    """The Manager must survive the real Promise.all first-page load.

    These endpoints import overlapping FactorTester packages.  Running them
    on separate request threads used to expose partially initialized modules
    or Python module-lock deadlocks on the first visit only.
    """
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail("authoring must not use a service gateway"),
    )
    monkeypatch.setattr(
        state, "service_ports",
        lambda: pytest.fail("authoring must not inspect service ports"),
    )
    paths = (
        "/api/test-authoring/configuration-schema?locale=zh",
        "/api/factor-library/families",
        "/api/factor-library/factors",
        "/api/product-library/product-groups",
        "/api/test-authoring/workspaces",
        "/api/test-authoring/configuration-templates",
        "/api/jobs/artifact-capabilities",
        "/api/product-library/data-source-categories",
        "/api/test-authoring/workspace-summaries",
    )

    with running_manager(state) as base_url:
        def fetch(path: str) -> tuple[int, dict]:
            with urlopen(Request(
                f"{base_url}{path}",
                headers={"Authorization": "Bearer user-token"},
            ), timeout=15) as response:
                return response.status, json.loads(response.read())

        with ThreadPoolExecutor(max_workers=len(paths)) as pool:
            responses = list(pool.map(fetch, paths))

    assert [status for status, _payload in responses] == [200] * len(paths)
    assert all(payload.get("success") is not False for _status, payload in responses)


def test_legacy_product_group_creation_does_not_reach_business_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.gateway,
        "request",
        lambda **_values: pytest.fail(
            "legacy product-group writes must not reach a business port"
        ),
    )
    body = b'{"name":"Group One","paths":["Products/Futures/CNFutures/_products/A.DCE"]}'
    with running_manager(state) as base_url:
        with pytest.raises(HTTPError) as exc_info:
            urlopen(Request(
                f"{base_url}/api/product-groups?port=8141",
                data=body,
                method="POST",
                headers={
                    "Authorization": "Bearer user-token",
                    "Content-Type": "application/json",
                },
            ))

    assert exc_info.value.code == 404


def test_run_submission_skips_route_without_data_capability(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.test_authoring,
        "prepare_run_context",
        lambda payload, owner: {
            "schema_version": 1,
            "owner": owner,
            "run_spec_hash": "a" * 64,
            "prepared": {
                "workspace_id": payload["workspace_id"],
                "analyses": payload["analyses"],
            },
        },
    )
    routes = [
        manager.ServiceRoute(
            server_id="near-no-data", role="feat", branch="feat",
            revision="a", port=8141, latency_ms=1, online=True,
        ),
        manager.ServiceRoute(
            server_id="far-with-data", role="main", branch="main",
            revision="b", port=8000, latency_ms=5, online=True,
        ),
    ]
    monkeypatch.setattr(
        state, "service_routes", lambda include_offline=True: routes,
    )
    calls = []

    def route_request(route, **values):
        calls.append((route.server_id, values["path"]))
        if route.server_id == "near-no-data":
            return manager.GatewayResponse(
                status=422,
                body=(
                    b'{"success":false,"code":"data_capability_unavailable",'
                    b'"requirements":[{"product":"AG.SHF"}]}'
                ),
                content_type="application/json",
            )
        return manager.GatewayResponse(
            status=202,
            body=b'{"success":true,"run_id":"run-1"}',
            content_type="application/json",
        )

    monkeypatch.setattr(state, "route_request", route_request)
    body = b'{"workspace_id":"workspace-1","analyses":["backtest"]}'
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/runs",
            data=body,
            method="POST",
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            value = json.loads(response.read())

    assert value["success"] is True
    assert value["server_id"] == "far-with-data"
    assert value["execution_server_id"] == "far-with-data"
    assert response.headers["X-FactorTester-Service-Server"] == "far-with-data"
    assert calls == [
        ("near-no-data", "/api/runs/capability-preview"),
        ("far-with-data", "/api/runs/capability-preview"),
        ("far-with-data", "/api/runs"),
    ]


def test_run_submission_honours_the_requested_business_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.test_authoring,
        "prepare_run_context",
        lambda payload, owner: {"owner": owner, "prepared": payload},
    )
    routes = [
        manager.ServiceRoute(
            server_id="feat-8141", role="feat", branch="feat",
            revision="a", port=8141, latency_ms=1, online=True,
        ),
        manager.ServiceRoute(
            server_id="main-8000", role="main", branch="main",
            revision="b", port=8000, latency_ms=2, online=True,
        ),
    ]
    monkeypatch.setattr(
        state, "service_routes", lambda include_offline=True: routes,
    )
    calls = []

    def route_request(route, **values):
        assert values["delegated_user_token"] == "user-token"
        calls.append((route.server_id, route.port, values["path"]))
        return manager.GatewayResponse(
            status=(200 if values["path"].endswith("capability-preview") else 202),
            body=b'{"success":true,"run_id":"run-1"}',
            content_type="application/json",
        )

    monkeypatch.setattr(state, "route_request", route_request)
    body = b'{"workspace_id":"workspace-1","analyses":["backtest"]}'
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/runs?port=8000",
            data=body,
            method="POST",
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            value = json.loads(response.read())

    assert value["execution_server_id"] == "main-8000"
    assert value["execution_port"] == 8000
    assert calls == [
        ("main-8000", 8000, "/api/runs/capability-preview"),
        ("main-8000", 8000, "/api/runs"),
    ]


def test_remote_run_submission_uses_manager_frozen_authoring_context(
    tmp_path, monkeypatch,
) -> None:
    """A remote executor must not need the origin Manager's workspace DB."""
    state = authenticated_state(tmp_path)
    route = manager.ServiceRoute(
        server_id="remote-main", role="main", branch="main",
        revision="remote-revision", port=8000, latency_ms=5,
        online=True, remote=True,
        endpoint="http://10.77.0.1:7998",
        peer_control_endpoint="https://10.77.0.1:17998",
        proxy_token="peer-token",
    )
    monkeypatch.setattr(
        state, "service_routes", lambda include_offline=True: [route],
    )
    prepared_calls = []

    def prepare_run_context(payload, *, owner, strategy_library=None):
        prepared_calls.append((dict(payload), owner))
        return {
            "schema_version": 1,
            "owner": owner,
            "run_spec_hash": "a" * 64,
            "prepared": {
                "workspace_id": payload["workspace_id"],
                "analyses": payload["analyses"],
            },
        }

    monkeypatch.setattr(
        state.test_authoring, "prepare_run_context", prepare_run_context,
        raising=False,
    )
    forwarded = []

    monkeypatch.setattr(state.federation_registry, "servers", lambda **_: [{
        "server_id": "remote-main", "role": "main",
        "transfer_node": {"peer_control_endpoint": "https://10.77.0.1:17998"},
    }])
    def public_data(selected, **values):
        assert selected.server_id == "remote-main"
        assert values["delegated_user_token"] == "user-token"
        forwarded.append(values)
        if values["operation"] == "targets":
            return {"targets": []}
        assert values["payload"]["request"]["_manager_run_context"]["owner"] == "user@1"
        return {"response": {"success": True, "run_id": "remote-run"}, "status": 202}
    monkeypatch.setattr(state.federation_gateway, "public_data", public_data)
    body = json.dumps({
        "workspace_id": "origin-workspace",
        "configuration_revision": 7,
        "analyses": ["ic"],
        # A client-provided reserved value must never reach the executor.
        "_manager_run_context": {"owner": "attacker"},
    }).encode()
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/runs?server_id=remote-main&port=8000",
            data=body,
            method="POST",
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            value = json.loads(response.read())

    assert response.status == 202
    assert value["run_id"] == "remote-run"
    assert prepared_calls == [({
        "workspace_id": "origin-workspace",
        "configuration_revision": 7,
        "analyses": ["ic"],
        "_execution_capability_directory": [],
    }, "user@1")]
    assert [value["operation"] for value in forwarded] == ["targets", "submit"]


def test_job_output_generation_uses_supplemental_route_and_forwards_body(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(state, "service_ports", lambda: [8141])
    calls = []

    def request(**values):
        calls.append(values)
        return manager.GatewayResponse(
            status=200,
            body=b'{"success":true,"artifacts":[]}',
            content_type="application/json",
        )

    monkeypatch.setattr(state.gateway, "request", request)
    body = b'{"kind":"report_output_generation","params":{"output_requests":["equity_curve"]}}'
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/jobs/job-one/supplementals?port=8141",
            data=body,
            method="POST",
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            value = json.loads(response.read())
        with pytest.raises(HTTPError) as rejected:
            urlopen(Request(
                f"{base_url}/api/jobs/job-one/artifacts/result?port=8141",
                data=body,
                method="POST",
                headers={
                    "Authorization": "Bearer user-token",
                    "Content-Type": "application/json",
                },
            ))

    assert value["success"] is True
    assert rejected.value.code == 404
    assert calls == [{
        "port": 8141,
        "path": "/api/jobs/job-one/supplementals",
        "principal": "user@1",
        "method": "POST",
        "body": body,
        "content_type": "application/json",
    }]


def test_job_supplementals_route_by_parent_storage_server_not_historical_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(state, "service_ports", lambda: [8141])
    state.job_index.upsert("user@1", [{
        "job_id": "parent-one",
        "port": 8999,
        "storage_server_id": state.server_id,
        "updated_at": 10.0,
    }])
    calls = []

    def request(**values):
        calls.append(values)
        return manager.GatewayResponse(
            status=201,
            body=b'{"success":true,"created":true}',
            content_type="application/json",
        )

    monkeypatch.setattr(state.gateway, "request", request)
    body = b'{"kind":"backtest_strategy_analysis","params":{"analysis_tab":"returns"}}'
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/jobs/parent-one/supplementals?port=8999",
            data=body,
            method="POST",
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            value = json.loads(response.read())

    assert value["created"] is True
    assert calls == [{
        "port": 8141,
        "path": "/api/jobs/parent-one/supplementals",
        "principal": "user@1",
        "method": "POST",
        "body": body,
        "content_type": "application/json",
    }]


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    (
        ("GET", "/custom-analyses", None),
        ("POST", "/custom-analyses", b'{"title":"A","source":"result = 1"}'),
        ("PATCH", "/custom-analyses/tab-one", b'{"title":"B","source":"result = 2"}'),
        ("DELETE", "/custom-analyses/tab-one", None),
    ),
)
def test_job_custom_analysis_routes_use_parent_storage_server(
    tmp_path, monkeypatch, method: str, suffix: str, body: bytes | None,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(state, "service_ports", lambda: [8141])
    state.job_index.upsert("user@1", [{
        "job_id": "parent-one",
        "port": 8999,
        "storage_server_id": state.server_id,
        "updated_at": 10.0,
    }])
    calls = []

    def request(**values):
        calls.append(values)
        return manager.GatewayResponse(
            status=200,
            body=b'{"success":true,"analyses":[]}',
            content_type="application/json",
        )

    monkeypatch.setattr(state.gateway, "request", request)
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/jobs/parent-one{suffix}?port=8999",
            data=body,
            method=method,
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            assert json.loads(response.read())["success"] is True

    expected = {
        "port": 8141,
        "path": f"/api/jobs/parent-one{suffix}",
        "principal": "user@1",
        "method": method,
    }
    if body is not None:
        expected.update({"body": body, "content_type": "application/json"})
    assert calls == [expected]


@pytest.mark.parametrize(
    ("path", "body"),
    (
        ("/api/jobs/job-one/approve", b"{}"),
        ("/api/jobs/job-one/cancel", b"{}"),
        ("/api/jobs/job-one/retry", b"{}"),
    ),
)
def test_job_lifecycle_writes_use_selected_service_port(
    tmp_path, monkeypatch, path: str, body: bytes,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(state, "preferred_service_port", lambda: 8141)
    monkeypatch.setattr(state, "service_ports", lambda: [8141])
    calls = []

    def request(**values):
        calls.append(values)
        return manager.GatewayResponse(
            status=200,
            body=b'{"success":true,"job_id":"job-two"}',
            content_type="application/json",
        )

    monkeypatch.setattr(state.gateway, "request", request)
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}{path}?port=8141",
            data=body,
            method="POST",
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
        )) as response:
            value = json.loads(response.read())

    assert value["success"] is True
    assert calls == [{
        "port": 8141,
        "path": path,
        "principal": "user@1",
        "method": "POST",
        "body": body,
        "content_type": "application/json",
        "delegated_user_token": "user-token",
    }]


def test_run_workspace_clone_stays_in_manager(tmp_path, monkeypatch) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        "server.manager.http.research_object_routes.research_runs.load_run",
        lambda **_values: {
            "run_spec_hash": "a" * 64,
            "run_spec": {"configuration": {
                "schema_version": research_configurations.SCHEMA_VERSION,
            }},
        },
    )
    monkeypatch.setattr(
        "server.manager.http.research_object_routes."
        "research_workspaces.create_workspace",
        lambda **values: {"workspace_id": "workspace-one", **values},
    )
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail(
            "workspace clone must not use a business port",
        ),
    )
    with running_manager(state) as base_url, urlopen(Request(
        f"{base_url}/api/runs/run-one/clone-workspace?port=8141",
        data=b"{}",
        method="POST",
        headers={
            "Authorization": "Bearer user-token",
            "Content-Type": "application/json",
        },
    )) as response:
        value = json.loads(response.read())

    assert value["source_run_id"] == "run-one"
    assert value["workspace"]["owner"] == "user@1"


@pytest.mark.parametrize(
    ("path", "patch_target", "result_key"),
    (
        (
            "/api/trial-plans/direct/abc",
            "direct_trial_plan_registry.load",
            "trial_plan",
        ),
        (
            "/api/run-specs/abc",
            "research_runs.load_run_spec",
            "run_spec",
        ),
    ),
)
def test_research_objects_read_manager_database_without_business_port(
    tmp_path, monkeypatch, path: str, patch_target: str, result_key: str,
) -> None:
    state = authenticated_state(tmp_path)
    observed = []
    monkeypatch.setattr(
        f"server.manager.http.research_object_routes.{patch_target}",
        lambda **values: observed.append(values) or {"object": "available"},
    )
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail(
            "durable research objects must not use a business port",
        ),
    )
    with running_manager(state) as base_url, urlopen(Request(
        f"{base_url}{path}?port=8141",
        headers={"Authorization": "Bearer user-token"},
    )) as response:
        value = json.loads(response.read())

    assert value[result_key] == {"object": "available"}
    assert observed[0]["owner"] == "user@1"


def test_research_evidence_facets_read_manager_database(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        "server.manager.http.research_object_routes.list_facets",
        lambda **values: [{"owner": values["owner"]}],
    )
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail("Evidence must not use a business port"),
    )
    with running_manager(state) as base_url, urlopen(Request(
        f"{base_url}/api/research-evidence/facets?port=8141",
        headers={"Authorization": "Bearer user-token"},
    )) as response:
        value = json.loads(response.read())

    assert value["facets"] == [{"owner": "user@1"}]




def test_job_progress_stream_is_relayed_through_manager(tmp_path, monkeypatch) -> None:
    captured = {}

    class StreamHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            captured["path"] = self.path
            captured["principal"] = self.headers.get("X-FactorTester-Principal")
            captured["capability"] = self.headers.get("X-FactorTester-Manager")
            body = b"event: progress\ndata: {\"completed\":1}\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format, *_args):
            return

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), StreamHandler)
    thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    thread.start()
    port = upstream.server_address[1]
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(state, "service_ports", lambda: [port])
    try:
        with running_manager(state) as base_url:
            with urlopen(Request(
                f"{base_url}/api/jobs/job-one/stream?port={port}",
                headers={"Authorization": "Bearer user-token"},
            )) as response:
                body = response.read().decode("utf-8")
                routed_port = response.headers["X-FactorTester-Service-Port"]
    finally:
        upstream.shutdown()
        upstream.server_close()
        thread.join(timeout=2)

    assert routed_port == str(port)
    assert "event: progress" in body
    assert captured["path"] == "/api/jobs/job-one/stream"
    assert captured["principal"] == "user@1"
    assert captured["capability"] == state.capability_token()


def test_profiles_and_workspace_are_local_manager_projections(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    ensured = []
    monkeypatch.setattr(
        state.client_state, "ensure_self_profile", ensured.append,
    )
    monkeypatch.setattr(
        state.client_state, "profiles",
        lambda principal: [{"profile_id": "maxa", "principal": principal}],
    )
    monkeypatch.setattr(
        state.client_state, "workspace",
        lambda principal: {"principal_ref": principal, "schema_version": 1},
    )
    headers = {"Authorization": "Bearer user-token"}
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/client/profiles", headers=headers,
        )) as response:
            profiles = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/client/workspace", headers=headers,
        )) as response:
            workspace = json.loads(response.read())

    assert profiles["profiles"][0]["profile_id"] == "maxa"
    assert profiles["profiles"][0]["principal"] == "user@1"
    assert ensured == ["user@1"]
    assert workspace["workspace"]["principal_ref"] == "user@1"


def test_profile_projection_remains_available_when_postgres_is_offline(
    tmp_path,
) -> None:
    class OfflineControlStore:
        def list_profiles(self, _principal):
            raise ControlDatabaseUnavailable("postgresql is offline")

        def upsert_profile(self, *_args, **_kwargs):
            raise ControlDatabaseUnavailable("postgresql is offline")

    profile = {
        "profile_id": "maxa",
        "display_name": "Max A",
        "workspace_root": "/private/workspace",
        "session_ref": "private-session",
        "session_binding": {"principal_ref": "attacker"},
        "agents": [{"agent_id": "research-maxa", "role": "research"}],
    }
    service = ClientStateService(
        tmp_path / "client",
        control_store=OfflineControlStore(),
        profile_cache_root=tmp_path / "profile-cache",
    )

    receipt = service.sync_profile("user@1", profile)

    assert receipt["status"] == "pending"
    assert receipt["synced"] is False
    assert receipt["pending"] is True
    restored = ClientStateService(
        tmp_path / "different-client-root",
        control_store=OfflineControlStore(),
        profile_cache_root=tmp_path / "profile-cache",
    )
    profiles = restored.profiles("user@1", include_local_paths=False)
    assert profiles[0]["profile_id"] == "maxa"
    assert profiles[0]["session_binding"] == {"principal_ref": "user@1"}
    assert "workspace_root" not in profiles[0]
    assert "session_ref" not in profiles[0]


def test_ensure_self_profile_creates_metadata_without_a_workspace(tmp_path) -> None:
    client_root = tmp_path / "client"
    service = ClientStateService(
        client_root,
        control_store=None,
        profile_cache_root=tmp_path / "profile-cache",
    )

    receipt = service.ensure_self_profile("user@1")

    assert receipt["status"] == "pending"
    assert receipt["profile"]["profile_id"] == "self"
    assert receipt["profile"]["profile_kind"] == "self"
    assert receipt["profile"]["session_binding"] == {
        "principal_ref": "user@1",
    }
    assert service.profile_cache.read("user@1") == [receipt["profile"]]
    assert not client_root.exists()


def test_ensure_self_profile_repairs_kind_without_losing_profile_content(
    tmp_path,
) -> None:
    from server.manager.services.profile_projection import ProfileProjectionCache

    cache = ProfileProjectionCache(tmp_path / "profile-cache")
    cache.upsert("user@1", {
        "schema_version": 9,
        "profile_id": "self",
        "display_name": "legacy",
        "agents": [{"agent_id": "research-agent"}],
        "research_records": [{"record_id": "report-one"}],
        "session_binding": {"principal_ref": "user@1"},
    })
    service = ClientStateService(
        tmp_path / "client",
        control_store=None,
        profile_cache_root=tmp_path / "profile-cache",
    )

    receipt = service.ensure_self_profile("user@1")

    assert receipt["profile"]["profile_kind"] == "self"
    assert receipt["profile"]["display_name"] == "self"
    assert receipt["profile"]["agents"] == [{"agent_id": "research-agent"}]
    assert "research_records" not in receipt["profile"]


def test_local_report_discovery_uses_report_manifest_not_profile_history(
    tmp_path,
) -> None:
    from tools.cli.release.local_profile import LocalProfileStore, new_local_profile
    from tools.cli.release.research_reporting.workspace import (
        initialize_report_workspace,
    )

    client_root = tmp_path / "client"
    workspace_root = tmp_path / "workspace"
    profiles = LocalProfileStore(client_root)
    profiles.save(new_local_profile(
        profile_id="self",
        display_name="self",
        workspace_root=workspace_root,
        principal_ref="user@1",
    ))
    initialize_report_workspace(
        workspace_root=workspace_root,
        report_workspace_id="report-duration",
        report_id="report:v1:duration",
        branch_id="main",
        workspace_id="workspace-1",
        title="固收基金久期研究",
        branch_ref="report-branch:main",
    )

    service = ClientStateService(
        client_root,
        control_store=None,
        profile_cache_root=tmp_path / "profile-cache",
    )
    reports = service.local_research("user@1")

    assert len(reports) == 1
    assert reports[0]["local_ref"] == "report-duration:main"
    assert reports[0]["report_workspace_id"] == "report-duration"
    assert reports[0]["report_id"] == "report:v1:duration"
    assert reports[0]["title"] == "固收基金久期研究"
    assert "record_id" not in reports[0]


def test_profile_projection_flushes_after_postgres_recovers(tmp_path) -> None:
    class RecoveringControlStore:
        def __init__(self):
            self.online = False
            self.rows = []

        def list_profiles(self, _principal):
            if not self.online:
                raise ControlDatabaseUnavailable("postgresql is offline")
            return list(self.rows)

        def upsert_profile(self, principal, profile_id, display_name, payload):
            if not self.online:
                raise ControlDatabaseUnavailable("postgresql is offline")
            self.rows.append({
                "principal": principal,
                "profile_id": profile_id,
                "display_name": display_name,
                "payload": payload,
            })

    control = RecoveringControlStore()
    service = ClientStateService(
        tmp_path / "client",
        control_store=control,
        profile_cache_root=tmp_path / "profile-cache",
    )
    service.sync_profile("user@1", {
        "profile_id": "maxa",
        "display_name": "Max A",
        "agents": [{"agent_id": "research-maxa"}],
    })
    assert control.rows == []

    control.online = True
    profiles = service.profiles("user@1", include_local_paths=False)

    assert [item["profile_id"] for item in profiles] == ["maxa"]
    assert [item["profile_id"] for item in control.rows] == ["maxa"]
    assert "workspace_root" not in control.rows[0]["payload"]
    assert control.rows[0]["payload"]["session_binding"] == {
        "principal_ref": "user@1",
    }


def test_profile_sync_endpoint_reports_local_pending_state_on_postgres_outage(
    tmp_path,
) -> None:
    state = authenticated_state(tmp_path)

    class OfflineControlStore:
        def upsert_profile(self, *_args, **_kwargs):
            raise ControlDatabaseUnavailable("postgresql is offline")

        def list_profiles(self, _principal):
            raise ControlDatabaseUnavailable("postgresql is offline")

    state.client_state.control_store = OfflineControlStore()
    headers = {
        "Authorization": "Bearer user-token",
        "Content-Type": "application/json",
    }
    body = json.dumps({
        "profile": {
            "profile_id": "maxa",
            "display_name": "Max A",
            "workspace_root": "/private/workspace",
        },
    }).encode()

    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/client/profiles/sync",
            data=body,
            method="POST",
            headers=headers,
        )) as response:
            value = json.loads(response.read())

    assert response.status == 200
    assert value["success"] is True
    assert value["status"] == "pending"
    assert value["synced"] is False
    assert value["reason"] == "control database is unavailable"
    assert value["profile"]["session_binding"] == {"principal_ref": "user@1"}
    assert "workspace_root" not in value["profile"]


def test_profile_create_endpoint_registers_minimal_server_projection(
    tmp_path,
) -> None:
    from server.manager.services.profile_projection import ProfileProjectionCache

    state = authenticated_state(tmp_path)
    state.client_state.control_store = None
    state.client_state.client_root = tmp_path / "client"
    state.client_state.profile_cache = ProfileProjectionCache(
        tmp_path / "profile-cache",
    )
    state.client_state.account_domain_sync = None
    state.federated_public_data = None
    headers = {
        "Authorization": "Bearer user-token",
        "Content-Type": "application/json",
    }

    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/client/profiles/create",
            data=json.dumps({
                "profile_id": "maxc",
                "display_name": "MaxC",
            }).encode(),
            method="POST",
            headers=headers,
        )) as response:
            created_status = response.status
            created = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/client/profiles",
            headers={"Authorization": "Bearer user-token"},
        )) as response:
            listed = json.loads(response.read())

    assert created_status == 201
    assert created["success"] is True
    assert created["status"] == "pending"
    assert created["profile"]["profile_id"] == "maxc"
    assert created["profile"]["display_name"] == "MaxC"
    assert created["profile"]["runtime_kind"] == "server"
    assert "workspace_root" not in created["profile"]
    assert listed["profiles"][0]["profile_id"] == "maxc"


def test_profile_create_endpoint_rejects_duplicate_identifier(tmp_path) -> None:
    from server.manager.services.profile_projection import ProfileProjectionCache

    state = authenticated_state(tmp_path)
    state.client_state.control_store = None
    state.client_state.client_root = tmp_path / "client"
    state.client_state.profile_cache = ProfileProjectionCache(
        tmp_path / "profile-cache",
    )
    state.client_state.account_domain_sync = None
    state.federated_public_data = None
    state.client_state.create_profile(
        "user@1", profile_id="maxc", display_name="MaxC",
    )
    headers = {
        "Authorization": "Bearer user-token",
        "Content-Type": "application/json",
    }

    with running_manager(state) as base_url:
        with pytest.raises(HTTPError) as raised:
            urlopen(Request(
                f"{base_url}/api/client/profiles/create",
                data=json.dumps({
                    "profile_id": "maxc",
                    "display_name": "Another MaxC",
                }).encode(),
                method="POST",
                headers=headers,
            ))

    assert raised.value.code == 409
    value = json.loads(raised.value.read())
    assert "profile already exists" in value["error"]


def test_profile_create_rejects_reserved_self_identifier(tmp_path) -> None:
    service = ClientStateService(tmp_path / "client", control_store=None)

    with pytest.raises(ValueError, match="reserved"):
        service.create_profile(
            "user@1", profile_id="self", display_name="Pretend Self",
        )


def test_profile_sync_rejects_reserved_self_identifier(tmp_path) -> None:
    service = ClientStateService(tmp_path / "client", control_store=None)

    with pytest.raises(ValueError, match="reserved"):
        service.sync_profile("user@1", {
            "profile_id": "self",
            "display_name": "Pretend Self",
        })


def test_language_preference_is_scoped_to_the_authenticated_user(tmp_path) -> None:
    state = authenticated_state(tmp_path)
    headers = {
        "Authorization": "Bearer user-token",
        "Content-Type": "application/json",
    }
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/client/preferences",
            data=b'{"language":"en"}',
            headers=headers,
            method="POST",
        )) as response:
            updated = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/client/preferences",
            headers={"Authorization": "Bearer user-token"},
        )) as response:
            restored = json.loads(response.read())

    assert updated["preferences"]["language"] == "en"
    assert updated["preferences"]["configured"] is True
    assert restored["preferences"]["language"] == "en"
    assert restored["preferences"]["configured"] is True
    assert state.user_preferences.read("other-user")["language"] == "system"
    assert state.user_preferences.read("other-user")["configured"] is False


def test_language_preference_uses_postgres_once_then_local_cache(tmp_path) -> None:
    class ControlStore:
        def __init__(self):
            self.loads = []
            self.updates = []

        def load_user_preference(self, principal):
            self.loads.append(principal)
            return {"language": "en", "updated_at": "2026-08-13T12:00:00Z"}

        def upsert_user_preference(self, principal, *, language):
            self.updates.append((principal, language))
            return {"language": language, "updated_at": "2026-08-13T12:01:00Z"}

    control = ControlStore()
    preferences = UserPreferenceStore(
        tmp_path / "preferences",
        control_store=control,
        cache_ttl_seconds=300,
    )

    assert preferences.read("alice")["language"] == "en"
    assert preferences.read("alice")["configured"] is True
    assert preferences.read("alice")["language"] == "en"
    assert control.loads == ["alice"]

    assert preferences.update("alice", {"language": "zh-Hans"})["language"] == "zh-Hans"
    assert control.updates == [("alice", "zh-Hans")]


def test_language_preference_migrates_legacy_local_value_once(tmp_path) -> None:
    class ControlStore:
        def __init__(self):
            self.loads = []
            self.updates = []

        def load_user_preference(self, principal):
            self.loads.append(principal)
            return None

        def upsert_user_preference(self, principal, *, language):
            self.updates.append((principal, language))
            return {"language": language}

    root = tmp_path / "preferences"
    local = UserPreferenceStore(root)
    local._atomic_write(local._path("alice"), {
        "schema_version": 1,
        "language": "en",
    })
    control = ControlStore()
    shared = UserPreferenceStore(root, control_store=control)

    assert shared.read("alice")["language"] == "en"
    assert shared.read("alice")["configured"] is True
    assert shared.read("alice")["language"] == "en"
    assert control.loads == ["alice"]
    assert control.updates == [("alice", "en")]


def test_language_preference_caches_missing_postgres_default(tmp_path) -> None:
    class ControlStore:
        def __init__(self):
            self.loads = []

        def load_user_preference(self, principal):
            self.loads.append(principal)
            return None

    control = ControlStore()
    preferences = UserPreferenceStore(
        tmp_path / "preferences", control_store=control,
    )

    first = preferences.read("alice")
    restored = preferences.read("alice")

    assert first == {
        "schema_version": 1,
        "language": "system",
        "configured": False,
    }
    assert restored == first
    assert control.loads == ["alice"]


def test_cached_default_is_not_migrated_as_explicit_system(tmp_path) -> None:
    class ControlStore:
        def __init__(self):
            self.loads = []
            self.updates = []

        def load_user_preference(self, principal):
            self.loads.append(principal)
            return None

        def upsert_user_preference(self, principal, *, language):
            self.updates.append((principal, language))
            return {"language": language}

    control = ControlStore()
    preferences = UserPreferenceStore(
        tmp_path / "preferences", control_store=control,
    )
    assert preferences.read("alice")["configured"] is False
    cached = preferences._read_local("alice")
    cached["cached_at"] = 0
    preferences._atomic_write(preferences._path("alice"), cached)

    assert preferences.read("alice")["configured"] is False
    assert control.loads == ["alice", "alice"]
    assert control.updates == []


def test_legacy_cached_default_is_refreshed_without_becoming_explicit(
    tmp_path,
) -> None:
    class ControlStore:
        def __init__(self):
            self.loads = []
            self.updates = []

        def load_user_preference(self, principal):
            self.loads.append(principal)
            return None

        def upsert_user_preference(self, principal, *, language):
            self.updates.append((principal, language))
            return {"language": language}

    control = ControlStore()
    preferences = UserPreferenceStore(
        tmp_path / "preferences", control_store=control,
    )
    preferences._atomic_write(preferences._path("alice"), {
        "schema_version": 1,
        "language": "system",
        "cached_at": 10**20,
    })

    assert preferences.read("alice")["configured"] is False
    assert control.loads == ["alice"]
    assert control.updates == []


def test_language_preference_write_reports_control_database_outage(tmp_path) -> None:
    state = authenticated_state(tmp_path)

    def unavailable(_principal, _payload):
        raise ControlDatabaseUnavailable("control database is unavailable")

    state.user_preferences.update = unavailable
    with running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/client/preferences",
            data=b'{"language":"en"}',
            headers={
                "Authorization": "Bearer user-token",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with pytest.raises(HTTPError) as failed:
            urlopen(request)

    assert failed.value.code == 503
    assert "temporarily unavailable" in failed.value.read().decode()










def test_web_localization_is_projected_from_the_apple_catalog(tmp_path) -> None:
    state = authenticated_state(tmp_path)
    with running_manager(state) as base_url:
        with urlopen(f"{base_url}/api/localizations/en") as response:
            english = json.loads(response.read())
        with urlopen(f"{base_url}/api/localizations/zh-Hans") as response:
            chinese = json.loads(response.read())

    assert english["locale"] == "en"
    assert chinese["locale"] == "zh-Hans"
    assert english["strings"]["本地研究"] == "Local research"
    assert english["strings"]["需要登录"] == "Sign in required"
    assert english["strings"]["登录后才能查看或撤销自己的设备"] == (
        "Sign in to view or revoke your devices"
    )
    assert english["strings"]["我的设备"] == "My devices"
    assert english["strings"]["仅公网访客模式"] == "Public visitor mode only"
    assert english["strings"]["研究身份"] == "Profile"
    assert english["strings"]["研究身份：%@"] == "Profile: %@"
    assert english["strings"]["Profiles"] == "Profile"
    assert chinese["strings"]["研究身份"] == "研究身份"
    assert chinese["strings"]["Profile"] == "研究身份"
    assert chinese["strings"]["Profiles"] == "研究身份"
    assert chinese["strings"]["请使用 CLI 注册研究 Agent Profile"] == (
        "请使用 CLI 注册智能体研究身份"
    )
    assert english["strings"]["请使用 CLI 注册研究 Agent Profile"] == (
        "Use the CLI to register an Agent Profile"
    )
    assert "Research Identities" not in english["strings"].values()

def test_every_client_page_and_detail_route_uses_the_unified_shell(tmp_path) -> None:
    state = authenticated_state(tmp_path)
    paths = [
        "/", "/research", "/research/report-publication",
        "/jobs", "/jobs/8141/job-one", "/factors",
        "/factors/families", "/factors/factor/factor-one",
        "/factors/family/family-one", "/factors/set/set-one",
        "/products", "/products/groups", "/products/product/SI.GFE",
        "/products/group/day", "/profiles", "/profiles/maxa",
        "/ic-test", "/backtest", "/test-templates/template-one",
        "/settings", "/settings/workspace", "/manager",
    ]
    with running_manager(state) as base_url:
        for path in paths:
            with urlopen(f"{base_url}{path}") as response:
                body = response.read().decode("utf-8")
            assert response.status == 200
            assert response.geturl().split("?", 1)[0].endswith("/app")
            assert "<title>TradeResearch</title>" in body
            assert "data-tr-web-app" in body


def test_web_shell_allows_authenticated_blob_image_previews(tmp_path) -> None:
    """Artifact previews use object URLs after the authenticated fetch."""
    state = authenticated_state(tmp_path)
    with running_manager(state) as base_url:
        with urlopen(base_url) as response:
            assert response.headers["Content-Security-Policy"] == (
                "default-src 'self'; img-src 'self' blob: data: https:; "
                "style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; "
                "frame-src 'self'; "
                "connect-src 'self' http: https:"
            )
            assert response.headers["Cache-Control"] == "no-store"


def test_web_shell_exposes_public_asset_revision(tmp_path) -> None:
    state = manager.ManagerState(tmp_path, "python")
    with running_manager(state) as base_url:
        with urlopen(base_url) as response:
            shell = response.read().decode("utf-8")
        with urlopen(f"{base_url}/api/client-assets/revision") as response:
            value = json.loads(response.read())
            assert response.headers["Cache-Control"] == "no-store"

    revision = value["revision"]
    assert value["success"] is True
    assert len(revision) == 64
    assert 'data-tr-asset-versions=' in shell
    assert "/app-static/vendor/web-app/loader.js?v=" in shell






def test_web_shell_serves_every_frontend_deep_link_on_refresh(tmp_path) -> None:
    state = authenticated_state(tmp_path)
    paths = (
        "/research/report%3Alocal",
        "/researches/research%3Amigrated%3Aone",
        "/evidence/evidence%3Aone",
        "/jobs/job%3Aone",
        "/factor-series?factor_ref=factor%3Aone",
        "/reference?kind=factor&target=factor%3Aone",
        "/factors/family/new?mode=create",
        "/products/group/product-group%3Aone",
        "/profiles/self",
        "/test-templates/template%3Aone",
    )
    with running_manager(state) as base_url:
        for path in paths:
            with urlopen(f"{base_url}{path}") as response:
                assert response.status == 200, path
                assert response.geturl().split("?", 1)[0].endswith("/app"), path
                assert b'data-tr-web-app' in response.read(), path




def test_swift_research_shell_keeps_section_switches_in_the_pinned_tab() -> None:
    source = (
        ROOT / "apple" / "Sources" / "Navigation" / "ClientTabView.swift"
    ).read_text(encoding="utf-8")
    block_start = source.index("case .research:")
    block_end = source.index("case .jobs:", block_start)
    block = source[block_start:block_end]
    assert "openResearchPath: openEmbeddedNavigation" in block
    assert "open(.researchReport(path:" not in block






def test_manager_serves_the_site_icon(tmp_path) -> None:
    icon = (ROOT / "static" / "favicon.svg").read_bytes()
    assert "modules.json" not in icon.decode("utf-8")
    assert "SF Symbols" not in icon.decode("utf-8")

    state = authenticated_state(tmp_path)
    with running_manager(state) as base_url:
        for path in ("/favicon.svg", "/favicon.ico"):
            with urlopen(f"{base_url}{path}") as response:
                assert response.status == 200
                assert response.headers["Content-Type"] == "image/svg+xml"
                assert response.read() == icon


def test_client_module_catalog_keeps_test_routes_out_of_entry_surfaces(tmp_path) -> None:
    state = authenticated_state(tmp_path)
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/modules",
            headers={"Authorization": "Bearer user-token"},
        )) as response:
            value = json.loads(response.read())

    modules = {item["id"]: item for item in value["modules"]}
    assert modules["home"]["title_key"] == "主页"
    assert modules["home"]["sidebarVisible"] is True
    assert modules["home"]["homeVisible"] is False
    assert modules["factor-series"]["title_key"] == "查看因子序列"
    assert modules["ic-test"]["title_key"] == "IC 测试"
    assert modules["backtest"]["title_key"] == "回测"
    assert modules["ic-test"]["sfSymbol"] == "chart.xyaxis.line"
    assert modules["backtest"]["sfSymbol"] == "chart.line.uptrend.xyaxis"
    for module_id, path in (
        ("factor-series", "/factor-series"),
        ("ic-test", "/ic-test"),
        ("backtest", "/backtest"),
    ):
        assert modules[module_id]["sidebarVisible"] is False
        assert modules[module_id]["homeVisible"] is False
        assert modules[module_id]["path"] == path
    assert modules["jobs"]["sfSymbol"] == "checklist"
    assert modules["jobs"]["title_key"] == "测试台"
    assert modules["jobs"]["path"] == "/jobs?section=types"
    assert modules["products"]["title"] == "产品库"
    assert modules["products"]["title_key"] == "产品库"
    test_tabs = modules["jobs"]["children"]
    assert [item["id"] for item in test_tabs] == ["jobs.types", "jobs.list"]
    assert [item["id"] for item in test_tabs[0]["children"]] == [
        "factor-series", "ic-test", "backtest",
    ]
    assert "single_factor_test" not in modules


def test_manager_navigation_is_role_filtered_and_nests_profiles_under_research(
    tmp_path,
) -> None:
    state = authenticated_state(tmp_path)
    state._sessions[state._token_hash("admin-token")] = (
        "admin@1", "super_admin", float("inf"),
    )
    state._sessions[state._token_hash("org-admin-token")] = (
        "org-admin@1", "org_admin", float("inf"),
    )
    with running_manager(state) as base_url:
        def modules(token):
            with urlopen(Request(
                f"{base_url}/api/modules",
                headers={"Authorization": f"Bearer {token}"},
            )) as response:
                return json.loads(response.read())["modules"]

        user_modules = {item["id"]: item for item in modules("user-token")}
        org_modules = {item["id"]: item for item in modules("org-admin-token")}
        admin_modules = {item["id"]: item for item in modules("admin-token")}

    assert "profiles" not in user_modules
    assert "profiles" not in org_modules
    assert "profiles" not in admin_modules
    assert {
        item["id"] for item in user_modules["research"]["children"]
    } == {
        "research.profiles",
        "research.agent-models", "research.reports", "research.evidence",
    }
    assert "research.researches" not in user_modules["research"]["children"]
    assert any(
        item["id"] == "research.reports"
        for item in user_modules["research"]["children"]
    )
    assert "admin_users" not in user_modules
    assert not {"manager", "sqlite_web"} & set(org_modules)
    assert {"manager", "sqlite_web"} <= set(admin_modules)


def test_legacy_profiles_entry_redirects_to_research_tab(tmp_path) -> None:
    state = authenticated_state(tmp_path)
    with running_manager(state) as base_url:
        response = urlopen(Request(
            f"{base_url}/profiles",
            headers={"Authorization": "Bearer user-token"},
        ))
        assert response.geturl().endswith("/app")




def test_manager_retires_static_module_manifest(tmp_path) -> None:
    state = authenticated_state(tmp_path)
    with running_manager(state) as base_url:
        with pytest.raises(HTTPError) as error:
            urlopen(f"{base_url}/static/config/modules.json")
        assert error.value.code == 404
        with urlopen(f"{base_url}/api/modules") as response:
            assert response.headers["Cache-Control"] == "private, no-store"
            modules = {item["id"] for item in json.loads(response.read())["modules"]}
    assert {"home", "jobs", "docs"} <= modules
    assert not {"manager", "sqlite_web"} & modules


def test_manager_serves_docs_shell_without_a_service_login(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    calls = []

    def request(**values):
        calls.append(values)
        return manager.GatewayResponse(
            status=200,
            body=b"<html>docs</html>",
            content_type="text/html",
        )

    monkeypatch.setattr(state.gateway, "request", request)
    with running_manager(state) as base_url:
        with urlopen(f"{base_url}/docs?presentation=embedded") as response:
            body = response.read()

    assert body.startswith(b"<!doctype html>")
    assert b"FT_STATIC_SCRIPTS" not in body
    assert calls == []




























def test_manager_factor_catalog_does_not_select_a_service_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.client_state, "factor_library",
        lambda principal: {
            "principal": principal,
            "factors": [{"factor_ref": "factor:one"}],
            "families": [{"family_ref": "factor-family:one"}],
        },
    )
    monkeypatch.setattr(
        state.client_state, "factor_sets",
        lambda principal, query="": [{
            "target_ref": "factor-set:one",
            "owner_username": principal,
            "query": query,
        }],
    )
    monkeypatch.setattr(
        state.client_state, "factor_set_detail",
        lambda principal, target_ref, **_values: {
            "target_ref": target_ref, "owner_username": principal,
        },
    )
    monkeypatch.setattr(
        state.client_state, "factor_set_descriptor",
        lambda principal, target_ref: {
            "target_ref": target_ref,
            "manifest": {"owner_username": principal},
        },
    )

    def reject_service(*_args, **_values):
        raise AssertionError("Manager factor catalog must not use a service port")

    monkeypatch.setattr(state.gateway, "request", reject_service)
    monkeypatch.setattr(state, "preferred_service_port", reject_service)
    monkeypatch.setattr(state, "service_ports", reject_service)
    headers = {"Authorization": "Bearer user-token"}
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/factor-library/families", headers=headers,
        )) as response:
            families = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/factor-library/factors", headers=headers,
        )) as response:
            factors = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/factor-library/factor-sets?query=momentum",
            headers=headers,
        )) as response:
            sets = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/factor-library/factor-sets/detail?target_ref=factor-set%3Aone",
            headers=headers,
        )) as response:
            detail = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/factor-library/factor-sets/descriptor?target_ref=factor-set%3Aone",
            headers=headers,
        )) as response:
            descriptor = json.loads(response.read())

    assert families["principal"] == "user@1"
    assert families["families"][0]["family_ref"] == "factor-family:one"
    assert factors["factors"][0]["factor_ref"] == "factor:one"
    assert sets["items"][0]["query"] == "momentum"
    assert detail["factor_set"]["target_ref"] == "factor-set:one"
    assert descriptor["descriptor"]["target_ref"] == "factor-set:one"


def test_manager_factor_source_manifest_does_not_select_a_service_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    calls = []
    monkeypatch.setattr(
        FactorSourceManifest,
        "build",
        lambda _manifest, principal, **options: calls.append(
            (principal, options)
        ) or {
            "success": True,
            "server_id": options["server_id"],
            "principal": principal,
            "items": [],
        },
    )
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail("source manifest must stay in Manager"),
    )
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/factor-library/family-sources/manifest"
            "?include_subordinates=0",
            headers={"Authorization": "Bearer user-token"},
        )) as response:
            value = json.loads(response.read())

    assert value["principal"] == "user@1"
    assert calls == [("user@1", {
        "server_id": state.server_id,
        "access_token": "user-token",
        "include_subordinates": False,
    })]


def test_manager_factor_library_provenance_does_not_select_a_service_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    catalog = {
        "factors": [{
            "factor_alias": "Momentum|N:3m",
            "owner_username": "user@1",
            "owner_alias": "User",
            "product_group": "CNFutures",
            "source_code": "must not cross the control plane",
        }],
    }
    monkeypatch.setattr(
        state.federated_public_data,
        "factor_library",
        lambda principal: catalog if principal == "user@1" else {},
    )
    monkeypatch.setattr(
        state.gateway,
        "request",
        lambda **_values: pytest.fail("provenance must stay in Manager"),
    )
    headers = {"Authorization": "Bearer user-token"}
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/factor-library/owners",
            headers=headers,
        )) as response:
            owners = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/factor-library/owners/"
            "user%401/projection?product_group=CNFutures",
            headers=headers,
        )) as response:
            projection = json.loads(response.read())

    assert owners["sources"][0]["owner_ref"] == "user@1"
    assert projection["projection"]["factors"] == [{
        "factor_alias": "Momentum|N:3m",
        "owner_username": "user@1",
        "owner_alias": "User",
        "product_group": "CNFutures",
    }]
    assert "source_code" not in json.dumps(projection)


def test_manager_validates_report_references_without_a_service_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.gateway,
        "request",
        lambda **_values: pytest.fail("reference validation must stay in Manager"),
    )
    target = "Product/Futures/CNFutures/_products/SI.GFE"
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/report-references/validate"
            f"?kind=product&target_ref={quote(target, safe='')}",
            headers={"Authorization": "Bearer user-token"},
        )) as response:
            value = json.loads(response.read())

    assert value["reference"]["target_ref"] == target


def test_manager_factor_set_writes_do_not_select_a_service_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    calls = []
    monkeypatch.setattr(
        factor_set_registry,
        "author_factor_set",
        lambda principal, definition, **options: calls.append(
            ("author", principal, definition, options)
        ) or {"target_ref": "factor-set:new"},
    )
    monkeypatch.setattr(
        factor_set_registry,
        "unregister_factor_set",
        lambda principal, target_ref: calls.append(
            ("delete", principal, target_ref)
        ) or True,
    )
    monkeypatch.setattr(
        state.gateway, "request",
        lambda **_values: pytest.fail("Factor Set writes must stay in Manager"),
    )
    headers = {
        "Authorization": "Bearer user-token",
        "Content-Type": "application/json",
    }
    with running_manager(state) as base_url:
        body = json.dumps({
            "persist": True,
            "definition": {
                "set_id": "new", "alias": "New", "members": [{}],
            },
        }).encode()
        with urlopen(Request(
            f"{base_url}/api/factor-library/factor-sets",
            data=body,
            headers=headers,
            method="POST",
        )) as response:
            created = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/factor-library/factor-sets?target_ref=factor-set%3Anew",
            headers=headers,
            method="DELETE",
        )) as response:
            deleted = json.loads(response.read())

    assert created["factor_set"]["target_ref"] == "factor-set:new"
    assert deleted["success"] is True
    assert calls[0][0:2] == ("author", "user@1")
    assert calls[1] == ("delete", "user@1", "factor-set:new")


def test_manager_factor_set_detail_allows_only_a_direct_child(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.client_state,
        "factor_set_scopes",
        lambda principal, query="": {
            "mine": [],
            "subordinates": [{
                "target_ref": "factor-set:child",
                "owner_username": "child@1",
            }],
        },
    )
    monkeypatch.setattr(
        state.client_state,
        "factor_set_detail",
        lambda principal, target_ref, **_values: {
            "target_ref": target_ref, "owner_username": principal,
        },
    )
    headers = {"Authorization": "Bearer user-token"}
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/factor-library/factor-sets/detail"
            "?target_ref=factor-set%3Achild&owner_username=child%401",
            headers=headers,
        )) as response:
            child = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/factor-library/factor-sets/detail"
            "?target_ref=factor-set%3Achild", headers=headers,
        )) as response:
            inferred = json.loads(response.read())
        assert inferred["factor_set"]["owner_username"] == "child@1"
        with pytest.raises(HTTPError) as forbidden:
            urlopen(Request(
                f"{base_url}/api/factor-library/factor-sets/detail"
                "?target_ref=factor-set%3Ahidden&owner_username=peer%401",
                headers=headers,
            ))

    assert child["factor_set"]["owner_username"] == "child@1"
    assert forbidden.value.code == 403












def test_product_catalog_lazy_page_forwards_search_and_paging(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        catalog_routes, "product_library_source_ids",
        lambda _query: ("Synthetic",),
    )
    monkeypatch.setattr(
        state.client_state, "product_records", lambda *_: [
            {"name": "ALPHA.X", "desc": "Alpha", "source_ids": ["Synthetic"]},
            {"name": "BETA.X", "desc": "Beta", "source_ids": ["Synthetic"]},
        ],
    )
    calls = []

    def contract_page(path, category, sources, principal, **values):
        calls.append((path, category, list(sources), principal, values))
        return {
            "nodes": [{"title": "BETA.X"}], "page": values["page"],
            "limit": values["limit"], "total": 1, "total_pages": 1,
            "has_more": False,
        }

    monkeypatch.setattr(state.client_state, "contract_tree_page", contract_page)
    headers = {"Authorization": "Bearer user-token"}
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/product-library/products?query=beta&page=1&limit=1",
            headers=headers,
        )) as response:
            products = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/product-library/contract-tree?path=Product%2F_products"
            "&query=beta&page=2&limit=10",
            headers=headers,
        )) as response:
            leaves = json.loads(response.read())

    assert [item["name"] for item in products["products"]] == ["BETA.X"]
    assert products["total"] == 1
    assert leaves["nodes"] == [{"title": "BETA.X"}]
    assert calls == [(
        "Product/_products", "", ["Synthetic"], "user@1", {
            "query": "beta", "page": 2, "limit": 10,
        },
    )]


def test_manager_product_catalog_does_not_select_a_service_port(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.client_state, "product_sources",
        lambda: [{"id": "Local", "source_kind": "server"}],
    )
    monkeypatch.setattr(
        state.client_state, "product_tree",
        lambda category, source_ids, principal="": [{
            "title": category or "Product",
            "source_ids": list(source_ids),
            "origin": "server",
        }],
    )
    monkeypatch.setattr(
        state.client_state, "product_contracts",
        lambda name, **_values: {"success": True, "product": name},
    )
    monkeypatch.setattr(
        state.client_state, "product_price_series",
        lambda payload: {"success": True, "product": payload["product_name"]},
    )
    monkeypatch.setattr(
        state.client_state, "product_groups",
        lambda principal: [{
            "name": "候选组", "principal": principal, "catalog_origin": "server",
        }],
    )
    monkeypatch.setattr(
        state.client_state, "create_product_group",
        lambda principal, name, paths, category_ids=None, **_metadata: {
            "group_ref": "product-group:created",
            "name": name,
            "paths": paths,
            "category_ids": category_ids or [],
            "principal": principal,
        },
    )

    def reject_gateway(**_values):
        raise AssertionError("Manager catalog must not use a service port")

    def reject_service_port(*_args, **_values):
        raise AssertionError("Manager catalog must not inspect service ports")

    monkeypatch.setattr(state.gateway, "request", reject_gateway)
    monkeypatch.setattr(state, "preferred_service_port", reject_service_port)
    monkeypatch.setattr(state, "service_ports", reject_service_port)
    headers = {"Authorization": "Bearer user-token"}
    with running_manager(state) as base_url:
        with urlopen(Request(f"{base_url}/api/product-library/data-sources", headers=headers)) as response:
            sources = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/product-library/tree?category=cnfutures_sector", headers=headers,
        )) as response:
            tree = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/product-library/tree", headers=headers,
        )) as response:
            uncategorized_tree = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/product-library/contracts?product=JNI.OSE",
            headers=headers,
        )) as response:
            contracts = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/market-data/prices",
            data=json.dumps({"product_name": "JNI.OSE"}).encode(),
            headers={**headers, "Content-Type": "application/json"},
            method="POST",
        )) as response:
            prices = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/product-library/product-groups", headers=headers,
        )) as response:
            groups = json.loads(response.read())
        with urlopen(Request(
            f"{base_url}/api/product-library/product-groups",
            data=json.dumps({
                "name": "新建组", "paths": ["China Futures/Day"],
                "category_ids": ["cnfutures_sector"],
            }).encode(),
            headers={**headers, "Content-Type": "application/json"},
            method="POST",
        )) as response:
            created = json.loads(response.read())

    assert sources["sources"] == [{"id": "Local", "source_kind": "server"}]
    assert tree["category_id"] == "cnfutures_sector"
    assert tree["tree"][0]["title"] == "cnfutures_sector"
    assert tree["tree"][0]["source_ids"] == tree["source_ids"]
    assert tree["tree"][0]["origin"] == "server"
    assert uncategorized_tree["category_id"] == ""
    assert uncategorized_tree["tree"][0]["title"] == "Product"
    assert contracts["product"] == "JNI.OSE"
    assert prices["product"] == "JNI.OSE"
    assert groups["groups"] == [{
        "name": "候选组", "principal": "user@1", "catalog_origin": "server",
    }]
    assert created["group"] == {
        "group_ref": "product-group:created",
        "name": "新建组",
        "paths": ["China Futures/Day"],
        "category_ids": ["cnfutures_sector"],
        "principal": "user@1",
    }


def test_product_group_summary_does_not_expand_catalog_memberships(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(
        state.client_state,
        "product_group_summaries",
        lambda principal: [{
            "group_ref": "product-group:one",
            "name": "Group One",
            "path_count": 2944,
            "principal": principal,
        }],
    )
    monkeypatch.setattr(
        state.client_state,
        "product_groups",
        lambda _principal: pytest.fail(
            "summary list must not expand product-group memberships"
        ),
    )
    monkeypatch.setattr(
        state.gateway,
        "request",
        lambda **_values: pytest.fail(
            "summary list must not use a business service port"
        ),
    )

    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/product-library/product-groups?view=summary",
            headers={"Authorization": "Bearer user-token"},
        )) as response:
            value = json.loads(response.read())

    assert value["groups"] == [{
        "group_ref": "product-group:one",
        "name": "Group One",
        "path_count": 2944,
        "principal": "user@1",
    }]


def test_manager_product_catalog_passes_parallel_category_selection(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    calls = []

    def product_tree(category, source_ids, principal):
        calls.append((category, list(source_ids), principal))
        return [{"title": "日夜盘"}, {"title": "行业"}]

    monkeypatch.setattr(state.client_state, "product_tree", product_tree)
    headers = {"Authorization": "Bearer user-token"}
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/product-library/tree?category=cnfutures_day_night"
            "&category=cnfutures_sector",
            headers=headers,
        )) as response:
            value = json.loads(response.read())

    assert value["category_ids"] == ["cnfutures_day_night", "cnfutures_sector"]
    assert value["tree"] == [{"title": "日夜盘"}, {"title": "行业"}]
    assert calls[0][0] == ["cnfutures_day_night", "cnfutures_sector"]
    assert r"/api/internal/market-data/prices" not in _SERVICE_WRITE_PATTERNS["POST"]


def test_manager_product_catalog_can_request_selectable_tree_nodes(
    tmp_path, monkeypatch,
) -> None:
    state = authenticated_state(tmp_path)
    calls = []

    def product_tree(category, source_ids, principal, *, checkbox_default=False):
        calls.append((category, list(source_ids), principal, checkbox_default))
        return [{"title": "Product", "checkbox": checkbox_default}]

    monkeypatch.setattr(state.client_state, "product_tree", product_tree)
    headers = {"Authorization": "Bearer user-token"}
    with running_manager(state) as base_url:
        with urlopen(Request(
            f"{base_url}/api/product-library/tree?checkbox=1", headers=headers,
        )) as response:
            value = json.loads(response.read())

    assert value["tree"] == [{"title": "Product", "checkbox": True}]
    assert calls == [("", ["Local"], "user@1", True)]


def test_server_catalog_has_no_client_local_projection_contract() -> None:
    from server.services.product_catalog_projection import (
        catalog_product_records,
        product_source_descriptors,
    )

    server_ids = {
        item["id"] for item in product_source_descriptors()
    }
    assert "Tiger" not in server_ids
    assert all(
        item["name"] != "JNI.OSE"
        for item in catalog_product_records()
    )
    assert "origin" not in inspect.signature(product_source_descriptors).parameters
    assert "origin" not in inspect.signature(catalog_product_records).parameters


def test_catalog_description_does_not_fallback_to_machine_identifier() -> None:
    from server.services.product_catalog_projection import catalog_product_description

    class Product:
        name = "A.DCE"
        alias = "A.DCE"
        code = "A"
        desc = ""

    product = Product()
    assert catalog_product_description(product, product.name) == ""
    product.desc = "黄大豆1号"
    assert catalog_product_description(product, product.name) == "黄大豆1号"


def test_catalog_exposes_only_base_category_dimensions() -> None:
    from server.services.product_catalog import available_product_categories

    categories = available_product_categories()
    assert {item["id"] for item in categories} == {
        "cnfutures_day_night", "cnfutures_sector",
    }


def test_product_tree_explicit_refresh_invalidates_local_metadata(tmp_path, monkeypatch) -> None:
    from server.services import product_catalog_projection as projection
    from server.services import product_catalog
    state = authenticated_state(tmp_path)
    calls = []
    monkeypatch.setattr(catalog_routes, "product_library_source_ids", lambda _query: ())
    monkeypatch.setattr(state.client_state, "product_tree", lambda *a, **kw: [])
    monkeypatch.setattr(projection, "clear_product_catalog_projection_cache",
                        lambda: calls.append("projections"))
    for name in ("cached_products", "cached_contracts", "cached_product_tree",
                 "cached_product_tree_for_category"):
        monkeypatch.setattr(getattr(product_catalog, name), "cache_clear",
                            lambda name=name: calls.append(name))
    with running_manager(state) as base_url:
        for suffix in ("", "?refresh=1"):
            with urlopen(Request(f"{base_url}/api/product-library/tree{suffix}",
                                 headers={"Authorization": "Bearer user-token"})) as response:
                assert json.loads(response.read())["tree"] == []
            if not suffix:
                assert calls == []
    assert calls == ["cached_products", "cached_contracts", "cached_product_tree",
                     "cached_product_tree_for_category", "projections"]


def test_product_tree_source_filter_prunes_unavailable_branches(monkeypatch) -> None:
    from server.services import product_catalog_projection as projection
    # This fixture replaces the registry itself; installation invalidation is
    # exercised separately with real cache interfaces in page-index tests.
    monkeypatch.setattr(projection, "product_catalog_revision", lambda: 0)

    class Product:
        def __init__(self, name):
            self.name = name

    class Source:
        def supports_product(self, product):
            return product.name == "available"

    monkeypatch.setattr(
        projection,
        "_visible_source_index",
        lambda: {"Selected": Source()},
    )
    value = projection.filter_product_tree({
        "Root": {
            "Available": {"$OBJECTS$": [Product("available")]},
            "Unavailable": {"$OBJECTS$": [Product("missing")]},
        },
    }, ["Selected"])

    assert "Available" in value["Root"]
    assert "Unavailable" not in value["Root"]


def test_local_bundle_filters_real_product_tree_without_a_service_port() -> None:
    from server.manager.services.client_state import ClientStateService
    from server.services.product_catalog_projection import available_source_ids

    source_ids = available_source_ids()
    assert "Local" in source_ids
    tree = ClientStateService.product_tree(
        "cnfutures_day_night×cnfutures_sector", ("Local",),
    )

    assert tree
    assert tree[0]["title"] == "Product"
    assert tree[0]["key"] == "Product"
    nodes = list(_walk_product_nodes(tree))
    assert not any(
        node["key"].startswith("ProductCategory/") for node in nodes
    )
    assert any(
        "/ProductCategory/cnfutures_day_night×cnfutures_sector" in node["key"]
        for node in nodes
    )


def _walk_product_nodes(nodes):
    for node in nodes:
        yield node
        yield from _walk_product_nodes(node.get("children") or [])










@pytest.mark.parametrize(
    "path",
    [
        "/api/client/product_sources",
        "/api/client/product_names?data_source=Tiger",
        "/api/client/product_tree?data_source=Tiger",
        "/api/client/product-groups",
    ],
)
def test_client_local_catalog_is_not_served_by_manager(
    tmp_path,
    path: str,
) -> None:
    state = authenticated_state(tmp_path)
    with running_manager(state) as base_url:
        request = Request(
            f"{base_url}{path}",
            headers={"Authorization": "Bearer user-token"},
        )
        with pytest.raises(HTTPError) as captured:
            urlopen(request)
    assert captured.value.code == 404






def test_job_port_metadata_includes_automatic_selection(tmp_path, monkeypatch) -> None:
    state = authenticated_state(tmp_path)
    monkeypatch.setattr(state, "service_ports", lambda: [8141, 8152])
    monkeypatch.setattr(state, "preferred_service_port", lambda: 8141)
    with running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/jobs/ports",
            headers={"Authorization": "Bearer user-token"},
        )
        with urlopen(request) as response:
            value = json.loads(response.read())

    assert value == {"ports": [8141, 8152], "automatic_port": 8141}


@pytest.mark.parametrize(
    "method,path,payload,expected_path",
    [
        ("GET", "/api/data-capabilities", None, "/api/data-capabilities?keep=yes"),
        ("GET", "/api/reports/report%3Ajob%3A1", None, "/api/reports/report%3Ajob%3A1?keep=yes"),
        ("GET", "/api/reports/report:job:1/attachments", None, "/api/reports/report:job:1/attachments?keep=yes"),
        ("GET", "/api/job-test-reports/report:job:1/attachments/values.json", None, "/api/job-test-reports/report:job:1/attachments/values.json?keep=yes"),
        (
            "GET",
            "/api/data-availability/profiles/availability%3Av1%3Asample",
            None,
            "/api/data-availability/profiles/availability%3Av1%3Asample?keep=yes",
        ),
        (
            "POST",
            "/api/data-availability",
            {"products": ["A.DCE"]},
            "/api/data-availability?keep=yes",
        ),
        (
            "POST",
            "/api/product-liquidity",
            {"products": ["A.DCE"]},
            "/api/product-liquidity?keep=yes",
        ),
    ],
)
def test_manager_proxies_product_data_routes_to_declared_service(
    tmp_path, method, path, payload, expected_path,
) -> None:
    state = authenticated_state(tmp_path)
    state.service_ports = lambda: [8141, 8152]
    state.preferred_service_port = lambda: 8141
    route = ServiceRoute(
        server_id=state.server_id,
        role="local",
        branch="main",
        revision="test",
        port=8141,
    )
    selected = []
    forwarded = []

    def route_for(*, server_id="", port=None, **_kwargs):
        selected.append((server_id, port))
        return route

    def route_request(_route, **kwargs):
        forwarded.append(kwargs)
        return GatewayResponse(
            200,
            b'{"success":true,"kind":"product-data"}',
            "application/json",
        )

    state.route_for = route_for
    state.route_request = route_request
    query_path = f"{path}?port=8141&server_id=local&branch=main&keep=yes"
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Authorization": "Bearer user-token"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    with running_manager(state) as base_url:
        request = Request(
            f"{base_url}{query_path}",
            data=body,
            headers=headers,
            method=method,
        )
        with urlopen(request) as response:
            value = json.loads(response.read())

    assert value["success"] is True
    assert value["kind"] == "product-data"
    assert selected == [(state.server_id, 8141)]
    assert forwarded[0]["path"] == expected_path
    assert forwarded[0]["principal"] == "user@1"
    assert forwarded[0]["method"] == method
    assert forwarded[0]["body"] == body


def test_manager_rejects_unpublished_product_data_service_port(
    tmp_path,
) -> None:
    state = authenticated_state(tmp_path)
    state.service_ports = lambda: [8141]
    state.preferred_service_port = lambda: 8141
    called = []
    state.route_for = lambda **_kwargs: called.append("route")

    with running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/data-capabilities?port=9999",
            headers={"Authorization": "Bearer user-token"},
        )
        with pytest.raises(HTTPError) as exc:
            urlopen(request)

    assert exc.value.code == 400
    assert called == []


def test_manager_routes_selected_job_list_port_without_changing_client_origin(
    tmp_path,
) -> None:
    state = authenticated_state(tmp_path)
    state.service_ports = lambda: [8141]
    route = ServiceRoute(
        server_id=state.server_id,
        role="local",
        branch="main",
        revision="test",
        port=8141,
    )
    selected = []
    forwarded = []

    def route_for(*, server_id="", port=None, **_kwargs):
        selected.append((server_id, port))
        return route

    def route_request(_route, **kwargs):
        forwarded.append(kwargs)
        return GatewayResponse(
            200,
            b'{"success":true,"jobs":[{"job_id":"job-1"}]}',
            "application/json",
        )

    state.route_for = route_for
    state.route_request = route_request
    with running_manager(state) as base_url:
        request = Request(
            f"{base_url}/api/jobs?port=8141&workspace_id=workspace-1",
            headers={"Authorization": "Bearer user-token"},
        )
        with urlopen(request) as response:
            value = json.loads(response.read())

    assert value["jobs"][0]["job_id"] == "job-1"
    assert selected == [(state.server_id, 8141)]
    assert forwarded[0]["path"] == (
        "/api/jobs?workspace_id=workspace-1&scope=mine"
    )
    assert forwarded[0]["principal"] == "user@1"
















def test_native_report_frame_has_confined_policy_without_weakening_app(tmp_path) -> None:
    state=authenticated_state(tmp_path)
    with running_manager(state) as base_url:
        with urlopen(f"{base_url}/app") as response:
            policy=response.headers['Content-Security-Policy']
            assert "script-src 'self';" in policy
            assert "frame-src 'self';" in policy
        with urlopen(f"{base_url}/app/artifact-frame") as response:
            policy=response.headers['Content-Security-Policy']
            assert "sandbox allow-scripts allow-downloads" in policy
            assert "allow-same-origin" not in policy
            assert "connect-src 'none'" in policy
            assert "frame-ancestors 'self'" in policy
            assert 'artifact-frame.js' in response.read().decode()


def test_retired_strategy_urls_select_react_views(tmp_path):
    from urllib.error import HTTPError
    from urllib.parse import parse_qs, urlsplit
    from urllib.request import HTTPRedirectHandler, build_opener

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    state = authenticated_state(tmp_path)
    with running_manager(state) as base_url:
        opener = build_opener(NoRedirect)
        for path, expected in (
            ('/strategies/new?mode=create', {'page':['strategies'],'section':['mine'],'mode':['create']}),
            ('/strategies/strategy%3Av1%3Aexample?mode=edit', {'page':['strategies'],'section':['mine'],'mode':['edit'],'object_ref':['strategy:v1:example']}),
            ('/strategies?scope=shared', {'page':['strategies'],'section':['shared']}),
        ):
            try:
                opener.open(base_url + path)
            except HTTPError as response:
                assert response.code == 302
                target = urlsplit(response.headers['Location'])
                assert target.path == '/app'
                assert parse_qs(target.query) == expected
            else:
                raise AssertionError('retired strategy page rendered a legacy shell')


def test_manager_research_source_offers_are_owner_scoped_without_service(monkeypatch):
    calls = []
    monkeypatch.setattr('sources.research.offers', lambda owner: calls.append(owner) or [{'member_id': 'numeric'}])
    service = TestAuthoringService()
    path = '/api/test-authoring/research-column-sources'
    assert service.handles(path, 'GET')
    response = service.get(path, owner='verified-owner')
    assert response.payload == {'success': True, 'sources': [{'member_id': 'numeric'}]}
    assert calls == ['verified-owner']
