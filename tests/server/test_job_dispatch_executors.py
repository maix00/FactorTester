from __future__ import annotations

from server.jobs.dispatch.contract import DispatchMessage, RESEARCH_PROCESS_RUNNER_PATHS
from server.jobs.dispatch.executors import JobExecutorRouter, ProcessRunnerExecutor
from server.jobs.dispatch.worker import ExecutionOutcome
from server.jobs.models import JobRecord
from server.jobs.states import JobStatus


class _Context:
    job_id = "job-executor"

    def __init__(self):
        self.values = []
        self.cancelled = False

    def cancel_requested(self):
        return self.cancelled

    def report_progress(self, **value):
        self.values.append(value)
        return True


def _job(kind: str) -> JobRecord:
    return JobRecord(
        job_id="job-executor", run_id="run", owner="owner", workspace_id="ws",
        kind=kind, status=JobStatus.RUNNING, attempt=1,
        deployment_id="local", service_port=8001, job_spec={"run_spec": {}},
        run_spec_hash="a" * 64, job_spec_hash="b" * 64,
    )


def _message() -> DispatchMessage:
    return DispatchMessage("job-executor", 1, "local", "a" * 64, "b" * 64, 8001)


def test_process_executor_routes_ic_and_persists_progress():
    def runner(payload, sink, cancel):
        assert payload["kind"] == "ic"
        sink.emit_start(total=2, phase="compute")
        sink.emit_progress(1, 2, "compute", percent=50)
        sink.emit_result({"ic": 0.1})

    context = _Context()
    outcome = ProcessRunnerExecutor({"ic": runner}).execute(_job("ic"), _message(), context)
    assert outcome.succeeded
    assert outcome.result_summary == {"ic": 0.1}
    assert context.values[-1]["percent"] == 100.0


def test_process_executor_cancel_and_unknown_kind():
    context = _Context()
    outcome = ProcessRunnerExecutor({}).execute(_job("ic"), _message(), context)
    assert not outcome.succeeded
    assert outcome.error["code"] == "unsupported_job_kind"
    context.cancelled = True
    outcome = ProcessRunnerExecutor({"ic": lambda *_: None}).execute(
        _job("ic"), _message(), context,
    )
    assert outcome.cancelled


def test_process_executor_rejects_mismatched_dispatch_identity():
    from dataclasses import replace

    def unexpected(*args):
        raise AssertionError("mismatched Job must not invoke its runner")

    outcome = ProcessRunnerExecutor({"ic": unexpected}).execute(
        _job("ic"), replace(_message(), run_spec_hash="c" * 64), _Context(),
    )
    assert outcome.error["code"] == "dispatch_identity_mismatch"


def test_router_uses_backtest_executor_for_backtest():
    class Backtest:
        def execute(self, record, message, context):
            return ExecutionOutcome({"engine": "backtest"})

    router = JobExecutorRouter(backtest=Backtest(), process=ProcessRunnerExecutor({}))
    outcome = router.execute(_job("backtest"), _message(), _Context())
    assert outcome.result_summary == {"engine": "backtest"}


def test_executor_app_router_is_resolvable(monkeypatch):
    from server.jobs.dispatch.celery_app import resolve_executor

    monkeypatch.setenv(
        "FACTORTESTER_NAUTILUS_EXECUTOR",
        "server.jobs.dispatch.executor_app:executor",
    )
    assert isinstance(resolve_executor(), JobExecutorRouter)


def test_ic_worker_publishes_only_frozen_report_requests(tmp_path, monkeypatch):
    import hashlib

    from server.jobs.artifacts import resolve_artifact_path
    from server.jobs.assurance import canonical_hash
    from server.jobs.dispatch.outbox import DispatchOutbox
    from server.jobs.dispatch.celery_app import execute_dispatch_payload
    from server.jobs.repository.sqlite import JobRepository
    from tests.server.test_ic_result_semantic_tabs import _result_with_cached_ic_categories

    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    db = tmp_path / "jobs.db"
    repository = JobRepository(db)
    result = _result_with_cached_ic_categories()

    for job_id, requests in (
        ("no-outputs", []),
        ("raw-only", ["ic_statistics"]),
        ("diagnostics", ["ic_resample_stability", "ic_autocorrelation"]),
    ):
        spec = {"output_requests": requests}
        job = JobRecord(
            job_id=job_id, run_id=job_id, kind="ic", owner="alice", workspace_id="workspace",
            owner_issuer="https://identity.invalid/realms/test", owner_subject="alice-subject",
            status=JobStatus.SUBMITTED, deployment_id="local", service_port=8001,
            retention_mode="summary", run_spec_hash=canonical_hash(spec),
            runner_path=RESEARCH_PROCESS_RUNNER_PATHS["ic"],
            job_spec={"run_spec": spec, "output_requests": ["ic_statistics_summary"]},
        )
        repository.create(job)
        repository.transition(job_id, JobStatus.PLANNING)
        repository.transition(job_id, JobStatus.QUEUED)
        message = DispatchOutbox(db).get((job_id, 1)).message

        def runner(payload, sink, cancel):
            assert payload["output_requests"] == requests
            sink.emit_result(result)

        outcome = execute_dispatch_payload(
            message.to_dict(), executor=ProcessRunnerExecutor({"ic": runner}),
            repository=repository, target_deployment="local", target_port=8001,
        )
        assert outcome["status"] == "succeeded", repository.require(job_id).error
        rows = repository.list_artifacts(job_id=job_id, owner=job.owner)
        assert {item["name"] for item in rows} == {
            f"{request}_{suffix}" for request in requests for suffix in ("csv", "data", "receipt")
        }
        for item in rows:
            path = resolve_artifact_path(item["relative_path"])
            assert path.stat().st_size == item["size_bytes"]
            with path.open("rb") as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == item["content_hash"]


def test_saved_grouped_factor_output_uses_explicit_generators(tmp_path, monkeypatch):
    from server.jobs.assurance import canonical_hash
    from server.jobs.dispatch.outbox import DispatchOutbox
    from server.jobs.dispatch.worker import DispatchWorker
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.report_outputs import output_declarations

    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    repository = JobRepository(tmp_path / "jobs.db")
    spec = {"output_requests": ["factor_series"]}
    job = repository.create(JobRecord(
        job_id="saved-factor-series", run_id="run", kind="ic", owner="alice", workspace_id="ws",
        owner_issuer="https://identity.invalid/realms/test", owner_subject="alice-subject",
        status=JobStatus.SUBMITTED, deployment_id="local", service_port=8001,
        run_spec_hash=canonical_hash(spec), job_spec={"run_spec": spec},
        runner_path=RESEARCH_PROCESS_RUNNER_PATHS["ic"],
    ))
    repository.transition(job.job_id, JobStatus.PLANNING)
    repository.transition(job.job_id, JobStatus.QUEUED)
    message = DispatchOutbox(repository.db_path).get((job.job_id, job.attempt)).message

    def runner(payload, sink, cancel):
        assert payload["output_requests"] == [
            "factor_series_values", "factor_series_overview", "factor_series_summary",
        ]
        assert payload["run_spec"] == spec
        sink.emit_result({"factor_series": {"series": [
            {"product": "T.CFE", "dates": [1, 2], "values": [0.5, 1.0]},
        ]}})

    result = DispatchWorker(repository).execute(message, ProcessRunnerExecutor({"ic": runner}))
    terminal = repository.require(job.job_id)
    assert result["status"] == "succeeded", terminal.error
    assert terminal.job_spec["run_spec"] == spec
    assert output_declarations(spec["output_requests"])[0]["canonical_artifact"] == "factor_series_data"
    names = {row["name"] for row in repository.list_artifacts(job_id=job.job_id, owner=job.owner)}
    assert {"factor_series_data", "factor_series_overview_full", "factor_series_summary_data"} <= names


def test_router_uses_normal_process_runner_for_screening():
    def screening(payload, sink, cancel):
        sink.emit_result_summary({"kind": "screening", "orders": []})

    router = JobExecutorRouter(
        backtest=None, process=ProcessRunnerExecutor({"screening": screening})
    )
    assert router.execute(_job("screening"), _message(), _Context()).result_summary == {
        "kind": "screening",
        "orders": [],
    }


def test_process_runner_rejects_wrong_dispatch_before_invocation():
    from dataclasses import replace

    called = []
    outcome = ProcessRunnerExecutor({"ic": lambda *args: called.append(True)}).execute(
        replace(_job("ic"), run_spec_hash="c" * 64), _message(), _Context()
    )
    assert outcome.error["code"] == "dispatch_identity_mismatch" and not called
