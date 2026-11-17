from __future__ import annotations

from flask import Flask

import settings as Settings
from server.jobs.models import JobRecord
from server.jobs.repository.sqlite import JobRepository
from server.jobs.states import JobStatus
from server.modules.research import research_bp
from tests.server.research_auth_support import ISSUER, bind_verified_research_identity


def test_dispatch_status_api_reports_outbox_and_workers(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", tmp_path / "jobs.sqlite")
    monkeypatch.setenv("FACTORTESTER_DEPLOYMENT_ID", "local-docker")
    monkeypatch.setenv("FACTORTESTER_SERVICE_PORT", "8001")
    app = Flask(__name__)
    app.secret_key = "test"
    bind_verified_research_identity(app)
    app.register_blueprint(research_bp)
    client = app.test_client()
    with client.session_transaction() as session:
        session["username"] = "alice"
    repository = JobRepository()
    repository.create(
        JobRecord(
            job_id="dispatch-status-job",
            run_id="run",
            owner="alice", owner_issuer=ISSUER, owner_subject="alice-id",
            workspace_id="ws",
            kind="backtest",
            status=JobStatus.SUBMITTED,
            deployment_id="local-docker",
            service_port=8001,
            run_spec_hash="a" * 64,
            job_spec={},
        )
    )
    repository.transition("dispatch-status-job", JobStatus.PLANNING)
    repository.transition("dispatch-status-job", JobStatus.QUEUED)
    repository.heartbeat_worker_target("local-docker", 8001, "worker-a", ttl_seconds=60)

    response = client.get("/api/dispatch/status")
    payload = response.get_json()
    assert response.status_code == 200
    assert payload["deployment_id"] == "local-docker"
    assert payload["service_port"] == 8001
    assert payload["queue"] == "factortester.jobs.local-docker.8001"
    assert payload["outbox"]["pending"] == 1
    assert payload["workers"][0]["online"] is True


def test_job_stream_emits_persisted_progress_before_daemon_reset(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", tmp_path / "jobs.sqlite")
    monkeypatch.setenv("FACTORTESTER_SERVICE_PORT", "8000")
    app = Flask(__name__)
    app.secret_key = "test"
    bind_verified_research_identity(app)
    app.register_blueprint(research_bp)
    client = app.test_client()
    with client.session_transaction() as session:
        session["username"] = "alice"
    repository = JobRepository()
    repository.create(
        JobRecord(
            job_id="stream-progress", run_id="run", owner="alice", owner_issuer=ISSUER, owner_subject="alice-id", workspace_id="ws",
            kind="backtest", status=JobStatus.SUBMITTED, deployment_id="local-docker",
            service_port=0, run_spec_hash="b" * 64, job_spec={},
        )
    )
    repository.transition("stream-progress", JobStatus.PLANNING)
    repository.transition("stream-progress", JobStatus.QUEUED)
    repository.record_progress(
        "stream-progress", 1, sequence=3, phase="event_replay",
        completed=5, total=10, percent=50, message="half",
    )
    repository.transition("stream-progress", JobStatus.RUNNING)
    repository.transition("stream-progress", JobStatus.SUCCEEDED)

    response = client.get("/api/jobs/stream-progress/stream")
    body = response.get_data(as_text=True)
    assert "event: progress" in body
    assert '"percent": 50.0' in body or '"percent":50.0' in body
    assert '"sequence": 3' in body or '"sequence":3' in body
