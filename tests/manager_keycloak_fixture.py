"""Normal Manager session/admission adapter over a synthetic Keycloak directory."""
from urllib.parse import unquote

from server.identity import server_admission as admission
from server.identity.realm_groups import organization_group_path


def install_manager_identity(monkeypatch, authority, *, server_id, organization="fixture-org", token_alias="user-token", username="alice", roles=("public_server:login",)):
    from server.identity import user_session, federation_identity_sync
    for prefix in ("FACTORTESTER_", "TRADERESEARCH_"):
        for suffix in ("SERVER_ID", "PUBLIC_SERVER", "REQUIRE_DEVICE_AUTH"):
            monkeypatch.delenv(prefix + suffix, raising=False)
        monkeypatch.setenv(prefix + "MANAGED_ORGANIZATIONS", organization)
        monkeypatch.setenv(prefix + "SERVER_ID", server_id)
    monkeypatch.setenv("TRADERESEARCH_AUTH_MODE", "keycloak")
    group = organization_group_path(organization)
    sessions = {}
    for token, value in authority.sessions.items():
        sessions[token] = {**value, "role": "super_admin" if "admin_console:manage" in roles else "user", "alias": value["username"],
                           "organization_id": organization, "keycloak_groups": [group + "/levels/a"],
                           "keycloak_roles": tuple(roles)}
    sessions[token_alias] = next(value for value in sessions.values() if value["username"] == username)
    settings = {"issuer": authority.issuer, "roles_client_id": "tr-manager", "client_id": "tr-manager"}

    class Directory:
        def user_group_paths(self, subject):
            assert any(user["id"] == subject for user in authority.users.values())
            return {group + "/levels/a"}

        def _get(self, path):
            if path.startswith("group-by-path/"):
                selected = "/" + unquote(path.removeprefix("group-by-path/"))
                rows = {group: {"tr_internal_manager_id": [server_id]},
                        admission.manager_binding_group_path(server_id): {"tr_internal_manager_id": [server_id], "tr_organization_id": [organization]}}
                return {"id": selected, "path": selected, "attributes": rows[selected]}
            if path.startswith("clients?"):
                return [{"id": "client-uuid", "clientId": "tr-manager", "enabled": True}]
            if path.endswith("/composite"):
                return [{"name": role} for role in roles]
            if path.startswith("users/"):
                subject = unquote(path.split("/", 1)[1])
                user = next(user for user in authority.users.values() if user["id"] == subject)
                return {**user, "attributes": {**user["attributes"], "tr_organization_id": [organization]}}
            raise AssertionError(f"unexpected synthetic directory read: {path}")

    directory = Directory()
    monkeypatch.setattr(user_session, "keycloak_session", lambda token, **kwargs: sessions.get(token))
    monkeypatch.setattr(admission, "oidc_settings", lambda: settings)
    monkeypatch.setattr(federation_identity_sync, "manager_keycloak_admin_adapter", lambda: directory)
    admission.clear_server_admission_cache()
    return sessions
