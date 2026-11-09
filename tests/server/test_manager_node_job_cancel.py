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
    # Cancellation must not import the retired backtest mutation or read path.
    monkeypatch.setitem(
        sys.modules,
        "server.modules.single_factor_test.backtest_job_reads",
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
