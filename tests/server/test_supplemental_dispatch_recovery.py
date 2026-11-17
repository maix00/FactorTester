from __future__ import annotations

import json
import sqlite3

from server.jobs.dispatch.contract import SUPPLEMENTAL_RUNNER_PATH
from server.jobs.dispatch.outbox import DispatchOutbox
from server.jobs.dispatch.supplemental_recovery import inspect_missing_outbox, repair_missing_outbox
from server.jobs.models import JobRecord
from server.jobs.repository.sqlite import JobRepository
from server.jobs.states import JobStatus


def _queued_old_supplemental(repository, job_id, *, owner="alice", run_spec_hash=""):
    parent = f"{owner}-parent"
    if repository.load(parent) is None:
        repository.create(JobRecord(
            job_id=parent, run_id=parent, owner=owner, workspace_id="workspace",
            owner_issuer="https://identity.invalid/realms/test", owner_subject=f"{owner}-subject",
            kind="ic", status=JobStatus.RUNNING,
        ))
        repository.transition(parent, JobStatus.SUCCEEDED)
    kind = "report_output_generation"
    return repository.create(JobRecord(
        job_id=job_id, run_id=parent, owner=owner, workspace_id="workspace",
        owner_issuer="https://identity.invalid/realms/test", owner_subject=f"{owner}-subject",
        kind="ic", status=JobStatus.QUEUED, deployment_id="office",
        job_role="supplemental", parent_job_id=parent, supplemental_kind=kind,
        supplemental_identity=job_id, source_artifact_hash="a" * 64, run_spec_hash=run_spec_hash,
        runner_path=SUPPLEMENTAL_RUNNER_PATH,
        job_spec={"run_spec": {"schema_version": 1}, "parent_job_id": parent,
                  "supplemental_kind": kind, "supplemental_payload": {
                      "output_requests": ["ic_series"], "artifact_name": f"bundle-{job_id}",
                      "result_summary": {"factors": [{
                          "factor_alias": "ROC", "factor_ref": "factor:v1:roc",
                          "ic_series": {"dates": ["2026-01-01", "2026-01-02"], "values": [0.1, 0.2]},
                      }]},
                  }},
        execution_plan={"kind": kind, "parent_job_id": parent, "source_artifact_hash": "a" * 64},
    ))


def test_reconcile_recovers_an_unclaimed_attempt_without_changing_its_spec(tmp_path, monkeypatch):
    from server.jobs.dispatch.celery_app import execute_dispatch_payload
    from server.jobs.dispatch.executor_app import executor

    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    db = tmp_path / "jobs.sqlite"
    repo = JobRepository(db)
    original = _queued_old_supplemental(repo, "old-ic-job")
    selection = {"owner": "alice", "deployment": "office", "port": 8141}

    plan = inspect_missing_outbox(db, **selection)
    assert plan["entries"][0]["outcome"] == "eligible"
    assert DispatchOutbox(db).get((original.job_id, 1)) is None
    assert repo.require(original.job_id) == original

    assert repair_missing_outbox(db, job_id=original.job_id, **selection)["outcome"] == "worker_unavailable"
    repo.heartbeat_worker_target("office", 8141, "test-worker")
    repaired = repair_missing_outbox(db, job_id=original.job_id, **selection)
    outbox = DispatchOutbox(db).get((original.job_id, 1))
    assert repaired["outcome"] == "reconciled"
    assert outbox.message.to_dict() == plan["entries"][0]["dispatch"]
    actual = repo.require(original.job_id)
    assert outbox.message.matches(actual)
    assert actual.job_spec == original.job_spec and actual.job_spec_hash == original.job_spec_hash
    assert repair_missing_outbox(db, job_id=original.job_id, **selection)["outcome"] == "outbox_exists"
    assert inspect_missing_outbox(db, **selection)["entries"] == []
    result = execute_dispatch_payload(
        outbox.message.to_dict(), executor=executor, repository=repo,
        target_deployment="office", target_port=8141,
    )
    assert result["status"] == "succeeded", repo.require(original.job_id).error
    assert repo.load_artifact(job_id=original.job_id, owner="alice", name="ic_series_data")
    assert repo.load_artifact(job_id=original.job_id, owner="alice", name="ic_statistics_data") is None



def test_reconcile_pages_per_owner_and_reports_invalid_frozen_hash(tmp_path):
    db = tmp_path / "jobs.sqlite"
    repo = JobRepository(db)
    _queued_old_supplemental(repo, "a-good")
    _queued_old_supplemental(repo, "b-bad", run_spec_hash="b" * 64)
    _queued_old_supplemental(repo, "c-private", owner="another")
    selection = {"owner": "alice", "deployment": "office", "port": 8141}
    first = inspect_missing_outbox(db, limit=1, **selection)
    assert first["next_after"] == "a-good"
    second = inspect_missing_outbox(db, after="a-good", limit=1, **selection)
    assert [(entry["job_id"], entry["outcome"]) for entry in second["entries"]] == [
        ("b-bad", "run_spec_hash_mismatch"),
    ]
    assert second["next_after"] is None
    assert repair_missing_outbox(db, **selection, job_id="c-private")["outcome"] == "job_not_found"
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM research_job_dispatch_outbox").fetchone()[0] == 0



def test_dispatch_cli_inspects_by_default_and_repairs_only_named_attempt(tmp_path, monkeypatch, capsys):
    from server.jobs.dispatch.cli import main

    db = tmp_path / "jobs.sqlite"
    monkeypatch.setenv("FACTORTESTER_JOB_DB", str(db))
    repo = JobRepository(db)
    repo.heartbeat_worker_target("office", 8141, "test-worker")
    for job_id in ("first", "second"):
        _queued_old_supplemental(repo, job_id)
    args = ["reconcile-supplementals", "--owner", "alice", "--deployment", "office", "--port", "8141"]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["page_counts"] == {"eligible": 2}
    outbox = DispatchOutbox(db)
    assert outbox.get(("first", 1)) is None and outbox.get(("second", 1)) is None

    assert main([*args, "--apply-job", "first"]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "reconciled"
    assert outbox.get(("first", 1)) is not None and outbox.get(("second", 1)) is None
