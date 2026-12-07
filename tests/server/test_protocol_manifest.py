from __future__ import annotations

from flask import Flask

from server.modules.shared import shared_bp
from server.modules.shared import protocol_manifest as routes
from server.services.protocol_manifest import protocol_manifest
from tests.keycloak_research_fixture import ResearchIdentityFixture
from tests.manager_keycloak_fixture import install_manager_identity


def _app() -> Flask:
    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.register_blueprint(shared_bp)
    return app


def test_protocol_manifest_is_compact_deterministic_and_authenticated(monkeypatch) -> None:
    authority = ResearchIdentityFixture(["alice"])
    install_manager_identity(monkeypatch, authority, server_id="local", token_alias="manager-token")
    client = _app().test_client()

    response = client.get(
        "/api/protocol-manifest",
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 401

    with client.session_transaction() as session:
        session["username"] = "alice"

    # Flask legacy session data alone is not a verified Keycloak identity.
    assert client.get("/api/protocol-manifest").status_code == 401
    client.set_cookie("ft-manager-session", "manager-token")
    first = client.get("/api/protocol-manifest").get_json()
    second = client.get("/api/protocol-manifest").get_json()

    assert first == second
    from server.identity.server_admission import clear_server_admission_cache
    clear_server_admission_cache()
    assert first == {"success": True, **protocol_manifest()}
    assert first["protocol"] == {
        "name": "factortester-remote-research",
        "current": 1,
        "minimum_client": 1,
    }
    assert first["capabilities"]
    assert all(set(item) == {"id", "version"} for item in first["capabilities"])
    assert len(str(first)) < 2_000
    assert len(first["manifest_hash"]) == 64
    assert "/Users/" not in str(first)
