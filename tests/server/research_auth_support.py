"""Bind test identities at the same request boundary as Keycloak."""

from flask import Flask, g, session


ISSUER = "https://identity.invalid/realms/traderesearch"


def bind_verified_research_identity(app: Flask) -> None:
    @app.before_request
    def verify_test_session() -> None:
        if username := session.get("username"):
            g.keycloak_user_session = {
                "username": username,
                "keycloak_issuer": ISSUER,
                "keycloak_subject": f"{username}-id",
            }
            g.keycloak_access_token = "verified-test-token"
            g.manager_admission_verified = True
