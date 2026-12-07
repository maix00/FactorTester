"""Inject Keycloak directory *read projections* into catalog unit tests.

This replaces the retired local identity-store constructor argument. Object
permission checks remain in the real catalog route/service; these fixture rows
only declare the test's existing owner/direct-child directory metadata.
"""
from server.manager.services.client_state import ClientStateService


def directory_client_state(monkeypatch, *args, directory_rows, **kwargs):
    from server.identity import keycloak_directory
    from tools.data import account_manage

    rows = [dict(row) for row in directory_rows]

    def managed_users(principal, *, include_self=False, **options):
        return [dict(row) for row in rows
                if (include_self and row.get("username") == principal)
                or (row.get("parent_username") == principal and row.get("active", True))]

    monkeypatch.setattr(keycloak_directory, "managed_users_for_verified_request", managed_users)
    monkeypatch.setattr(account_manage, "get_account", lambda username: next(
        (dict(row) for row in rows if row.get("username") == username), None,
    ))
    return ClientStateService(*args, **kwargs)
