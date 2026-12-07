"""Submission references must not serialize private source rows repeatedly."""
import json
from copy import deepcopy

from server.services.research_report_presentations import (
    run_spec_presentation, submission_run_projection,
)


def test_screening_submission_is_bounded_and_original_spec_unchanged():
    spec = {"analyses": ["screening"], "run_spec_version": 4,
            "configuration_revision": 1, "configuration": {"shared": {}},
            "screening_input": {"rows": [{"private_source": "x" * 1000000}]}}
    before = deepcopy(spec)
    run = dict(run_id="real-run", run_spec_hash="a" * 64, run_spec=spec,
               configuration_revision=1)
    projected, presentation = submission_run_projection(run)
    assert len(json.dumps([projected, presentation])) < 8000
    assert "run_spec" not in projected
    assert presentation["parameters_included"] is False
    assert presentation["parameters_ref"]["href"] == "/api/run-specs/" + "a" * 64
    assert spec == before and run["run_spec"] is spec
    # Explicit owner-scoped detail remains the original full contract.
    detail = run_spec_presentation(spec, run_id="real-run", run_spec_hash="a" * 64)
    assert detail["complete_parameters"] is spec
    assert json.loads(detail["complete_parameters_json"]) == spec


def test_existing_non_screening_submission_keeps_inline_contract():
    spec = {"analyses": ["ic"], "configuration": {"shared": {}}}
    run = dict(run_id="old-client", run_spec_hash="b" * 64, run_spec=spec)
    projected, presentation = submission_run_projection(run)
    assert projected["run_spec"] is spec
    assert presentation["complete_parameters"] is spec


def test_repository_does_not_decode_frozen_spec_twice(tmp_path, monkeypatch):
    from server.jobs.models import JobRecord
    from server.jobs.states import JobStatus
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.repository import queries
    repo = JobRepository(tmp_path / "jobs.sqlite")
    repo.create(JobRecord(job_id="parse-unit", run_id="unit", workspace_id="unit",
                          status=JobStatus.SUBMITTED, owner="unit", kind="screening",
                          owner_issuer="urn:unit", owner_subject="unit-only",
                          job_spec={"parse_marker": "large-source"}))
    original = queries._loads
    calls = []
    def counted(value, *args):
        if value and "parse_marker" in value:
            calls.append(1)
        return original(value, *args)
    monkeypatch.setattr(queries, "_loads", counted)
    assert repo.require("parse-unit").job_spec["parse_marker"] == "large-source"
    assert len(calls) == 1


def test_list_projection_releases_bulk_inputs_without_changing_summary(tmp_path):
    from server.jobs.models import JobRecord
    from server.jobs.states import JobStatus
    from server.jobs.repository.sqlite import JobRepository
    repo = JobRepository(tmp_path / "list.sqlite")
    source = {"rows": [{"source": "x" * 1000000}]}
    repo.create(JobRecord(job_id="list-unit", run_id="unit", workspace_id="unit",
                          status=JobStatus.SUBMITTED, owner="unit", kind="screening",
                          owner_issuer="urn:unit", owner_subject="unit-only",
                          run_spec_hash="c" * 64,
                          job_spec={"run_spec": {"screening_input": source}}))
    original = repo.require("list-unit")
    listed = repo.list_with_metadata(owner="unit")[0]["job"]
    assert listed.summary() == original.summary()
    assert "screening_input" not in listed.job_spec["run_spec"]
    assert listed.job_spec["run_spec"]["input_projection"] == "reference"
    assert repo.require("list-unit").job_spec == original.job_spec
