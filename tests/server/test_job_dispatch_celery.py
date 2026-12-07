from __future__ import annotations

import pytest

from server.jobs.dispatch.celery_app import (
    DispatchExecutorUnavailable,
    create_app,
    execute_dispatch_payload,
    resolve_executor,
)
from server.jobs.dispatch.worker import ExecutionOutcome
from server.jobs.models import JobRecord
from server.jobs.repository.sqlite import JobRepository
from server.jobs.states import JobStatus


def _queued(repository: JobRepository, job_id: str = "job-celery") -> None:
    repository.create(
        JobRecord(
            job_id=job_id,
            run_id="run-celery",
            owner="owner",
            owner_issuer="https://identity.example/realms/research",
            owner_subject="frozen-owner-subject",
            workspace_id="workspace",
            kind="backtest",
            status=JobStatus.SUBMITTED,
            deployment_id="remote-main",
            service_port=8001,
            run_spec_hash="a" * 64,
            job_spec={},
        )
    )
    repository.transition(job_id, JobStatus.PLANNING)
    repository.transition(job_id, JobStatus.QUEUED)


def _payload(job_id: str = "job-celery") -> dict:
    return {
        "schema_version": 2,
        "job_id": job_id,
        "attempt": 1,
        "deployment_id": "remote-main",
        "run_spec_hash": "a" * 64,
        "job_spec_hash": "b" * 64,
        "service_port": 8001,
    }


class _Executor:
    def execute(self, record, message, context):
        return ExecutionOutcome({"total_return": 0.2})


def test_celery_app_is_single_concurrency_and_json_only():
    pytest.importorskip("celery")
    app = create_app(broker_url="memory://", queue="q")
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.worker_concurrency == 1
    assert app.conf.worker_max_tasks_per_child == 1
    assert app.conf.worker_max_memory_per_child == 3_500_000
    assert app.conf.task_acks_late is False
    assert app.conf.task_serializer == "json"
    assert "factortester.execute_job" in app.tasks


def test_celery_worker_uses_deployment_rss_recycle_threshold(monkeypatch):
    pytest.importorskip("celery")
    monkeypatch.delenv("FACTORTESTER_WORKER_MAX_MEMORY_KB", raising=False)
    monkeypatch.setenv("GTHT_JOB_WORKER_RECYCLE_PEAK_RSS_BYTES", str(1024**3))
    app = create_app(broker_url="memory://", queue="q")
    assert app.conf.worker_max_memory_per_child == 1_048_576


def test_explicit_celery_recycle_threshold_takes_precedence(monkeypatch):
    pytest.importorskip("celery")
    monkeypatch.setenv("GTHT_JOB_WORKER_RECYCLE_PEAK_RSS_BYTES", str(1024**3))
    monkeypatch.setenv("FACTORTESTER_WORKER_MAX_MEMORY_KB", "1234")
    app = create_app(broker_url="memory://", queue="q")
    assert app.conf.worker_max_memory_per_child == 1234


def test_payload_reaches_worker_and_writes_result(tmp_path):
    repository = JobRepository(tmp_path / "jobs.db")
    _queued(repository)
    result = execute_dispatch_payload(
        _payload(), executor=_Executor(), repository=repository,
    )
    assert result["status"] == "succeeded"
    assert repository.require("job-celery").result_summary == {"total_return": 0.2}


def test_missing_executor_fails_before_job_claim(tmp_path, monkeypatch):
    repository = JobRepository(tmp_path / "jobs.db")
    _queued(repository)
    monkeypatch.setenv("FACTORTESTER_NAUTILUS_EXECUTOR", "missing.module:execute")
    with pytest.raises(DispatchExecutorUnavailable):
        execute_dispatch_payload(_payload(), repository=repository)
    assert repository.require("job-celery").status is JobStatus.QUEUED


def test_duplicate_task_is_idempotent(tmp_path):
    repository = JobRepository(tmp_path / "jobs.db")
    _queued(repository)
    execute_dispatch_payload(_payload(), executor=_Executor(), repository=repository)
    duplicate = execute_dispatch_payload(_payload(), executor=_Executor(), repository=repository)
    assert duplicate["status"] == "duplicate"


def test_resolve_executor_rejects_non_executor(monkeypatch):
    monkeypatch.setenv("FACTORTESTER_NAUTILUS_EXECUTOR", "server.jobs.dispatch.worker:ExecutionOutcome")
    with pytest.raises(DispatchExecutorUnavailable):
        resolve_executor()


def test_wrong_target_is_rejected_before_claim(tmp_path):
    repository = JobRepository(tmp_path / "jobs.db")
    _queued(repository)
    result = execute_dispatch_payload(
        _payload(), executor=_Executor(), repository=repository,
        target_deployment="remote-main", target_port=8002,
    )
    assert result["status"] == "wrong_target"
    assert repository.require("job-celery").status is JobStatus.QUEUED


def test_app_queue_is_scoped_to_deployment_and_port():
    pytest.importorskip("celery")
    app = create_app(broker_url="memory://", queue="q", target_deployment="remote-main", target_port=8001)
    assert app.conf.task_default_queue == "q.remote-main.8001"


def test_worker_app_uses_environment_target(monkeypatch):
    pytest.importorskip("celery")
    monkeypatch.setenv("FACTORTESTER_BROKER_URL", "memory://")
    monkeypatch.setenv("FACTORTESTER_DEPLOYMENT_ID", "remote-main")
    monkeypatch.setenv("FACTORTESTER_SERVICE_PORT", "8001")
    import importlib
    import server.jobs.dispatch.worker_app as worker_app

    module = importlib.reload(worker_app)
    assert module.app.conf.task_default_queue == "factortester.jobs.remote-main.8001"




def test_worker_app_registers_target_heartbeat(monkeypatch, tmp_path):
    pytest.importorskip("celery")
    from server.jobs.dispatch import worker_app
    from server.jobs.repository.sqlite import JobRepository

    monkeypatch.setenv("FACTORTESTER_JOB_DB", str(tmp_path / "jobs.db"))
    monkeypatch.setenv("FACTORTESTER_DEPLOYMENT_ID", "local-docker")
    monkeypatch.setenv("FACTORTESTER_SERVICE_PORT", "8001")
    assert worker_app.heartbeat_target_once()
    assert JobRepository(tmp_path / "jobs.db").worker_target_online("local-docker", 8001)


def test_worker_ready_starts_heartbeat_thread_once_after_pool_start(monkeypatch):
    pytest.importorskip("celery")
    import importlib

    from celery.signals import worker_ready
    from server.jobs.dispatch import worker_app

    monkeypatch.setenv("FACTORTESTER_BROKER_URL", "memory://")
    worker_app = importlib.reload(worker_app)
    monkeypatch.setattr(worker_app, "_heartbeat_started", False)
    monkeypatch.setenv("TR_MANAGER_ENDPOINT", "https://manager.example")
    calls = []
    monkeypatch.setattr(worker_app, "heartbeat_target_once", lambda: calls.append("beat"))

    class ThreadStub:
        created = []

        def __init__(self, *, target, name, daemon):
            self.target = target
            self.name = name
            self.daemon = daemon
            self.started = False
            self.created.append(self)

        def start(self):
            self.started = True

    monkeypatch.setattr(worker_app.threading, "Thread", ThreadStub)

    assert ThreadStub.created == []
    assert calls == []
    worker_ready.send(sender=object())
    assert len(ThreadStub.created) == 1
    assert ThreadStub.created[0].started is True
    assert ThreadStub.created[0].daemon is True
    assert calls == []  # The first network registration runs in the thread.

    worker_ready.send(sender=object())
    assert len(ThreadStub.created) == 1


def test_ready_heartbeat_retries_identity_startup_refusal_without_restarting_worker(monkeypatch):
    from urllib.error import URLError
    from server.jobs.dispatch import worker_app

    monkeypatch.setattr(worker_app, "_heartbeat_started", False)
    monkeypatch.setenv("TR_MANAGER_ENDPOINT", "https://manager.example")
    monkeypatch.setenv("FACTORTESTER_TARGET_HEARTBEAT_SECONDS", "5")
    attempts = []
    waits = []
    threads = []

    def register():
        attempts.append("register")
        if len(attempts) == 1:
            raise URLError(ConnectionRefusedError(111, "Connection refused"))
        return True

    class StopProbe(BaseException):
        pass

    class EventStub:
        def wait(self, interval):
            waits.append(interval)
            if len(waits) == 2:
                raise StopProbe()

    class ThreadStub:
        def __init__(self, *, target, name, daemon):
            self.target = target
            threads.append(self)

        def start(self):
            pass

    monkeypatch.setattr(worker_app, "heartbeat_target_once", register)
    monkeypatch.setattr(worker_app.threading, "Thread", ThreadStub)
    monkeypatch.setattr(worker_app.threading, "Event", EventStub)
    worker_app._start_target_heartbeat()
    assert attempts == []  # No identity I/O on the worker-ready callback.
    with pytest.raises(StopProbe):
        threads[0].target()
    assert attempts == ["register", "register"]
    assert waits == [5.0, 5.0]
    worker_app._start_target_heartbeat()
    assert len(threads) == 1


def test_remote_node_uses_target_queue_without_broker_remote_control(monkeypatch):
    from dataclasses import asdict
    from types import SimpleNamespace
    from server.jobs.dispatch import remote
    from tests.server.test_execution_data_binding import _target
    monkeypatch.setenv("TR_MANAGER_ENDPOINT", "https://manager.example")
    monkeypatch.setattr(remote, "remote_repository_from_env", lambda: SimpleNamespace(
        descriptor={"target": asdict(_target()), "service_port": 8000}))
    app = create_app(broker_url="memory://")
    assert app.conf.worker_enable_remote_control is False
    assert app.conf.task_default_queue.endswith(".8000")
    monkeypatch.delenv("TR_MANAGER_ENDPOINT")
    assert create_app(broker_url="memory://").conf.worker_enable_remote_control is True
