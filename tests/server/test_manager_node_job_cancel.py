from __future__ import annotations

import sys
from types import SimpleNamespace

from server.jobs.states import JobStatus
from server.manager.services.test_authoring import TestAuthoringService


def test_node_job_cancel_uses_shared_job_repository(monkeypatch):
    calls = []

    class FakeRepository:
        def load(self, job_id, *, owner):
            assert (job_id, owner) == ("node-job", "alice")
            return SimpleNamespace(
                job_spec={"execution_binding": {"route_id": "node-a"}},
            )

        def request_cancel(self, job_id, *, owner, reason):
            calls.append((job_id, owner, reason))
            return SimpleNamespace(job_id=job_id, status=JobStatus.CANCELLED)

    monkeypatch.setattr(
        "server.jobs.repository.sqlite.JobRepository", FakeRepository,
    )
    # Cancellation must not import the read-only Job HTTP projection.
    monkeypatch.setitem(
        sys.modules,
        "server.modules.single_factor_test.job_api.read_routes",
        None,
    )

    response = TestAuthoringService().node_job_operation(
        job_id="node-job", suffix="/cancel", owner="alice",
    )

    assert response.status == 200
    assert response.payload == {
        "success": True, "job_id": "node-job", "status": "cancelled",
    }
    assert calls == [("node-job", "alice", "explicit_cancel")]


def test_node_job_cancel_preserves_node_job_not_found_response(monkeypatch):
    class FakeRepository:
        def load(self, job_id, *, owner):
            return None

        def request_cancel(self, *args, **kwargs):
            raise AssertionError("missing Job must not be mutated")

    monkeypatch.setattr(
        "server.jobs.repository.sqlite.JobRepository", FakeRepository,
    )

    response = TestAuthoringService().node_job_operation(
        job_id="missing", suffix="/cancel", owner="alice",
    )

    assert response.status == 404
    assert response.payload == {
        "success": False, "error": "node Job not found",
    }


def test_node_job_approval_reuses_owner_scoped_post_handler(monkeypatch):
    from flask import g, request, session
    from server.identity.request_context import bind_verified_identity, identity_request
    from server.manager.http.job_proxy_routes import JobProxyRoutesMixin
    from urllib.parse import urlsplit

    class FakeRepository:
        def load(self, job_id, *, owner):
            assert (job_id, owner) == ("node-job", "alice")
            return SimpleNamespace(job_spec={"execution_binding": {"route_id": "node-a"}})

    def approve(job_id):
        assert (request.method, job_id, session["username"]) == ("POST", "node-job", "alice")
        assert g.keycloak_user_session["username"] == "alice"
        return {"success": True, "status": "queued"}

    monkeypatch.setattr("server.jobs.repository.sqlite.JobRepository", FakeRepository)
    monkeypatch.setattr(
        "server.modules.single_factor_test.job_api.write_routes.approve_test_job", approve,
    )
    seen = []
    monkeypatch.setattr("server.manager.http.job_proxy_routes.json_response",
                        lambda _, payload, status: seen.append((payload, status)))
    handler = JobProxyRoutesMixin()
    handler.state = SimpleNamespace(server_id="owner-manager", test_authoring=TestAuthoringService())
    handler._session = lambda: {"username": "alice"}
    path = urlsplit("/api/jobs/node-job/approve?node_execution=1&server_id=owner-manager")
    with identity_request():
        bind_verified_identity("verified", {
            "username": "alice",
            "keycloak_subject": "alice-subject",
            "keycloak_issuer": "https://identity.example/realms/research",
        })
        assert handler._proxy_node_job_control(path, method="GET") is False
        assert handler._proxy_node_job_control(path, method="POST") is True
    assert seen == [({"success": True, "status": "queued"}, 200)]
