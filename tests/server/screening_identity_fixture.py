"""Explicit local-only compatibility fixture for four pre-Keycloak route/Job tests.

Opt in with PYTEST_ADDOPTS='-p tests.server.screening_identity_fixture'.
These tests exercise planning/legacy-read behavior, not authentication. Keep the
production Keycloak check intact; do not apply this to authorization tests.
"""

from dataclasses import replace
import pytest

_TESTS = {
    "tests/server/test_job_dispatch_planning.py::test_planning_dispatcher_claims_and_publishes",
    "tests/server/test_job_dispatch_planning.py::test_plan_payload_persists_plan_and_queues_execution",
    "tests/server/test_research_job_lifecycle.py::test_historical_v4_backtest_job_is_readable_but_cannot_retry_or_continue",
}


@pytest.fixture(autouse=True)
def explicit_legacy_job_owner(request, monkeypatch):
    if (
        request.node.nodeid
        == "tests/scripts/test_worktree_manager_client_app.py::test_strategy_library_patch_uses_manager_application_route"
    ):
        from types import SimpleNamespace
        from server.identity import keycloak_authorization as auth

        identity = SimpleNamespace(
            username="user@1",
            subject="fixture-user@1",
            issuer="urn:isolated-route-test",
            token="fixture-token-not-real-keycloak",
        )
        monkeypatch.setattr(auth, "keycloak_request_identity", lambda: identity)
        monkeypatch.setattr(auth, "ensure_keycloak_resource", lambda **kwargs: None)
        monkeypatch.setattr(
            auth,
            "keycloak_authorized_many",
            lambda token, permissions: {
                (uri, scope): True for uri, name, scope in permissions
            },
        )
        return
    if request.node.nodeid not in _TESTS:
        return
    from server.jobs.repository.sqlite import JobRepository

    original = JobRepository.create

    def create(repository, record):
        if not record.owner_issuer and not record.owner_subject:
            record = replace(
                record,
                owner_issuer="urn:isolated-test:legacy-job-fixture",
                owner_subject="fixture-not-keycloak-validated:" + record.owner,
            )
        return original(repository, record)

    monkeypatch.setattr(JobRepository, "create", create)
