from __future__ import annotations

from scripts.test.job_dispatch_smoke import create_probe
from server.jobs.dispatch import DispatchOutbox
from server.jobs.repository.sqlite import JobRepository


def test_create_probe_enqueues_only_target_port(tmp_path, monkeypatch):
    import pytest
    from tests.keycloak_research_fixture import ResearchIdentityFixture
    monkeypatch.setenv("FACTORTESTER_ALLOW_DISPATCH_PROBE", "1")
    db = tmp_path / "jobs.db"
    repository = JobRepository(db)
    with pytest.raises(PermissionError, match="verified Keycloak owner"):
        create_probe(repository, job_id="probe-8001", deployment="local-docker", port=8001)
    authority = ResearchIdentityFixture(["__dispatch_smoke__"])
    with authority.as_user("__dispatch_smoke__"):
        create_probe(repository, job_id="probe-8001", deployment="local-docker", port=8001)
    outbox = DispatchOutbox(db)
    record = outbox.get(("probe-8001", 1))
    assert record is not None
    assert record.message.service_port == 8001
    assert record.message.deployment_id == "local-docker"
    assert repository.require("probe-8001").status.value == "queued"
    assert repository.require("probe-8001").owner_subject == "subject-0"
    assert repository.require("probe-8001").owner_issuer == authority.issuer
