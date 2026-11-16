from __future__ import annotations

from flask import Flask, g
import pytest

from server.manager.domain.navigation_registry import navigation_modules
from server.server_operations import server_operations_bp


def _client(monkeypatch, *, role: str):
    monkeypatch.setattr(
        "server.server_operations.keycloak_request_credentials",
        lambda: ("test-token", "subject-root", "root"),
    )
    monkeypatch.setattr(
        "server.identity.server_admission.current_manager_role",
        lambda identity, name: role == "super_admin" and name in identity.get("keycloak_roles", ()),
    )
    app = Flask(
        __name__,
        template_folder=None,
        static_folder=None,
    )
    app.secret_key = "test"

    @app.before_request
    def verified_keycloak_identity():
        identity = {
            "username": "root",
            "keycloak_roles": ("admin_console:manage",) if role == "super_admin" else (),
        }
        g.keycloak_user_session = identity
        monkeypatch.setattr(
            "server.services.session_runtime._keycloak_request_session",
            lambda: identity,
        )

    app.register_blueprint(server_operations_bp)
    client = app.test_client()
    with client.session_transaction() as session:
        session["username"] = "root"
    return client


def test_navigation_limits_server_operations_to_super_admin() -> None:
    for session in (None, {"role": "user"}, {"role": "org_admin"}):
        assert "manager" not in {module["id"] for module in navigation_modules(session)}
    admin_modules = {
        module["id"]: module for module in navigation_modules({"role": "super_admin"})
    }
    assert admin_modules["manager"]["path"] == "/manager"
    assert admin_modules["manager"]["roles"] == ["super_admin"]


@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        ("get", "/admin/api/server-instances", None),
        (
            "post",
            "/admin/api/server-instances/worktree-opaque/actions",
            {"action": "restart"},
        ),
    ],
)
def test_non_super_admin_cannot_use_server_operations_api(
    monkeypatch,
    method: str,
    path: str,
    json_body,
) -> None:
    client = _client(monkeypatch, role="org_admin")

    response = getattr(client, method)(path, json=json_body)

    assert response.status_code == 403
    assert response.get_json()["success"] is False


def test_revoked_admin_cannot_control_server_with_old_token(monkeypatch):
    client = _client(monkeypatch, role="super_admin")
    monkeypatch.setattr("server.server_operations.manager_snapshot", lambda: {"instances": []})
    allowed = {"current": True}
    monkeypatch.setattr(
        "server.identity.server_admission.current_manager_role",
        lambda identity, name: allowed["current"] and name in identity.get("keycloak_roles", ()),
    )
    assert client.get("/admin/api/server-instances").status_code == 200
    allowed["current"] = False
    assert client.get("/admin/api/server-instances").status_code == 403
    assert client.post("/admin/api/server-instances/x/actions", json={"action": "restart"}).status_code == 403


def test_super_admin_reads_bounded_manager_snapshot_without_capability(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "server.server_operations.manager_snapshot",
        lambda: {
            "instances": [{
                "instance_id": "worktree-opaque",
                "label": "issue-141",
                "branch": "fix/issue-141",
                "port": 8141,
                "running": True,
                "daemon_running": True,
                "port_in_use": True,
                "kind": "factortester",
                "status": "running",
                "allowed_actions": ["stop", "restart"],
            }],
        },
    )
    client = _client(monkeypatch, role="super_admin")

    response = client.get("/admin/api/server-instances")

    assert response.status_code == 200
    assert response.get_json() == {
        "success": True,
        "instances": [{
            "instance_id": "worktree-opaque",
            "label": "issue-141",
            "branch": "fix/issue-141",
            "port": 8141,
            "running": True,
            "daemon_running": True,
            "port_in_use": True,
            "kind": "factortester",
            "status": "running",
            "allowed_actions": ["stop", "restart"],
        }],
    }
    serialized = response.get_data(as_text=True)
    assert "capability" not in serialized
    assert "/Users/" not in serialized


def test_super_admin_can_submit_one_predefined_instance_action(
    monkeypatch,
) -> None:
    observed = []
    monkeypatch.setattr(
        "server.server_operations.manager_action",
        lambda instance_id, action: observed.append((instance_id, action))
        or {
            "instance_id": instance_id,
            "action": action,
            "submitted": True,
        },
    )
    client = _client(monkeypatch, role="super_admin")

    response = client.post(
        "/admin/api/server-instances/worktree-opaque/actions",
        json={"action": "restart"},
    )

    assert response.status_code == 200
    assert response.get_json() == {
        "success": True,
        "instance_id": "worktree-opaque",
        "action": "restart",
        "submitted": True,
    }
    assert observed == [("worktree-opaque", "restart")]


def test_super_admin_can_submit_explicit_force_stop(monkeypatch) -> None:
    observed = []
    monkeypatch.setattr(
        "server.server_operations.manager_action",
        lambda instance_id, action: observed.append((instance_id, action))
        or {
            "instance_id": instance_id,
            "action": action,
            "submitted": True,
        },
    )
    client = _client(monkeypatch, role="super_admin")

    response = client.post(
        "/admin/api/server-instances/worktree-opaque/actions",
        json={"action": "force_stop"},
    )

    assert response.status_code == 200
    assert observed == [("worktree-opaque", "force_stop")]


def test_server_operations_api_rejects_unknown_actions_before_manager_call(
    monkeypatch,
) -> None:
    observed = []
    monkeypatch.setattr(
        "server.server_operations.manager_action",
        lambda instance_id, action: observed.append((instance_id, action)),
    )
    client = _client(monkeypatch, role="super_admin")

    response = client.post(
        "/admin/api/server-instances/worktree-opaque/actions",
        json={"action": "run-arbitrary-command"},
    )

    assert response.status_code == 400
    assert response.get_json()["success"] is False
    assert observed == []
