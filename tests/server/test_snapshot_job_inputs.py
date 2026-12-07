"""Retained snapshot transport units, separate from real OIDC/queue proof."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from server.jobs.models import JobRecord
from server.jobs.states import JobStatus
from server.jobs.repository.sqlite import JobRepository
from server.jobs.dispatch.node_service import record_to_wire
from server.jobs.dispatch.remote import record_from_wire
from server.jobs.snapshot_inputs import hydrate, retain, NAME


def make_record(tmp_path, monkeypatch):
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "files"))
    source = dict(contract="screening-source-input.v1", source_snapshot_ref="fund-product:unit",
                  provider_bundle={"snapshot_id": "unit"}, rows=[{"value": "x" * 1000000}])
    digest = hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False,
                                      separators=(",", ":")).encode()).hexdigest()
    repo = JobRepository(tmp_path / "jobs.sqlite")
    job = repo.create(JobRecord(job_id="snapshot-unit", run_id="unit", workspace_id="unit",
        owner="unit", owner_issuer="urn:unit", owner_subject="unit-only",
        kind="screening", status=JobStatus.SUBMITTED,
        job_spec={"run_spec": {"screening_input": source, "screening_input_sha256": digest}}))
    return repo, job


def test_manifest_control_roundtrip_keeps_original_authority(tmp_path, monkeypatch):
    repo, job = make_record(tmp_path, monkeypatch)
    wire = record_to_wire(job, repo)
    assert len(json.dumps(wire)) < 12000
    projected = record_from_wire(wire)
    metadata = repo.list_artifacts(job_id=job.job_id, owner=job.owner)
    assert metadata[0]["artifact_role"] == "input"
    assert metadata[0]["artifact_kind"] == "retained_snapshot"
    ref = hydrate(projected, metadata)
    assert ref["name"] == NAME
    assert projected.job_spec == job.job_spec
    assert repo.require(job.job_id).job_spec == job.job_spec
    assert retain(repo, job) == ref


def test_snapshot_hash_tampering_fails_before_hydration(tmp_path, monkeypatch):
    from server.jobs.artifacts import artifact_root
    repo, job = make_record(tmp_path, monkeypatch)
    projected = record_from_wire(record_to_wire(job, repo))
    metadata = repo.list_artifacts(job_id=job.job_id, owner=job.owner)
    (artifact_root() / metadata[0]["relative_path"]).write_text("{}")
    with pytest.raises(RuntimeError, match="integrity"):
        hydrate(projected, metadata)


def test_projection_fails_closed_without_authorized_storage(tmp_path, monkeypatch):
    _, job = make_record(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="authorized Job storage"):
        record_to_wire(job)


def test_frozen_authority_change_rolls_back_hydration(tmp_path, monkeypatch):
    repo, job = make_record(tmp_path, monkeypatch)
    projected = record_from_wire(record_to_wire(job, repo))
    projected.job_spec['unexpected_parameter'] = 'changed'
    with pytest.raises(ValueError, match='frozen authority'):
        hydrate(projected, repo.list_artifacts(job_id=job.job_id, owner=job.owner))
    assert 'screening_input' not in projected.job_spec['run_spec']
    assert 'screening_input_ref' in projected.job_spec['run_spec']


def test_foreign_owner_cannot_hydrate_snapshot(tmp_path, monkeypatch):
    repo, job = make_record(tmp_path, monkeypatch)
    projected = record_from_wire(record_to_wire(job, repo))
    from dataclasses import replace
    projected = replace(projected, owner='other')
    with pytest.raises(ValueError, match='owner identity'):
        hydrate(projected, repo.list_artifacts(job_id=job.job_id, owner=job.owner))
    assert 'screening_input' not in projected.job_spec['run_spec']


def test_default_executor_import_does_not_load_unrelated_futures_catalog():
    import subprocess
    import sys
    code = '''
import sys
from server.jobs.dispatch.executor_app import executor
assert 'server.jobs.dispatch.research_runners' not in sys.modules
assert 'sources.LocalCNFutures.CNFutures' not in sys.modules
assert 'server.services.nautilus_bridge.job_executor' not in sys.modules
assert set(executor.process.runners) == {'source_task','screening','ic','factor_evaluation','factor_type_analysis'}
'''
    subprocess.run([sys.executable, '-c', code], check=True, capture_output=True)
