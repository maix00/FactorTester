"""Executor abstraction for Celery-dispatched Job kinds.

Nautilus backtests use the dedicated Nautilus executor; IC and factor
evaluation keep their existing process runner functions behind the same
worker contract.  The router is the single place that maps Job kind to
executor, so the old daemon/worker-pool routing can be removed incrementally.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

from server.jobs.artifacts import artifact_root
from server.jobs.models import JobRecord
from server.jobs.report_outputs import output_requests_for_analysis
from server.jobs.report_outputs.factor_evaluation_definitions import expand_saved_factor_series

from .artifact_events import CancellationFlag, DispatchEventSink
from .artifact_sink import _WorkerSink
from .contract import DispatchMessage, SUPPLEMENTAL_RUNNER_PATH
from .worker import ExecutionContext, ExecutionOutcome, JobExecutor


@dataclass
class ProcessRunnerExecutor:
    """Adapt process-runner functions to the Celery JobExecutor contract."""

    runners: Mapping[str, Callable[[dict[str, Any], Any, Any], None]]

    def execute(self, record: JobRecord, message: DispatchMessage, context: ExecutionContext) -> ExecutionOutcome:
        supplemental = record.job_role == "supplemental"
        if supplemental and record.runner_path == SUPPLEMENTAL_RUNNER_PATH:
            from server.jobs.supplemental.runners import run_supplemental

            runner = run_supplemental
        else:
            runner = None if supplemental else self.runners.get(str(record.kind))
        if runner is None:
            return ExecutionOutcome({}, error={
                "code": "unsupported_job_kind",
                "message": f"no process runner for Job kind {record.kind!r}",
            })
        if context.cancel_requested():
            return ExecutionOutcome({}, cancelled=True)
        if not message.matches(record):
            return ExecutionOutcome({}, error={
                "code": "dispatch_identity_mismatch",
                "message": "dispatch does not match the frozen JobAttempt",
            })
        payload = dict(record.job_spec)
        payload.update({
            "kind": record.kind,
            "job_id": record.job_id,
            "attempt": record.attempt,
            "execution_plan": record.execution_plan,
            "execution_plan_hash": record.execution_plan_hash,
            "runner_path": record.runner_path,
            "_owner": record.owner,
        })
        run_spec = record.job_spec.get("run_spec") or {}
        requested = [] if supplemental else output_requests_for_analysis(
            run_spec.get("output_requests", payload.get("output_requests")) or (), record.kind,
        )
        if record.kind in {"factor_evaluation", "ic"}:
            # Adapt saved requests after dispatch identity validation. The
            # frozen RunSpec and its original viewer declaration remain intact.
            requested = expand_saved_factor_series(requested)
        payload["output_requests"] = requested
        receiver = DispatchEventSink(context)
        sink = _WorkerSink(
            record.job_id, receiver, artifact_root=str(artifact_root()),
            retention_mode=record.retention_mode, output_requests=requested,
            cancel_event=CancellationFlag(context),
        )
        runner(payload, sink, sink.cancel_event)
        if receiver.cancelled or context.cancel_requested():
            return ExecutionOutcome(receiver.result or {}, cancelled=True)
        if receiver.error is not None:
            return ExecutionOutcome(receiver.result or {}, error=receiver.error)
        if receiver.result is None:
            return ExecutionOutcome({}, error={
                "code": "runner_no_result",
                "message": "process runner returned without a result or error",
            })
        return ExecutionOutcome(receiver.result)


class JobExecutorRouter:
    """Route each Job kind to its executor; backtest remains explicit."""

    def __init__(self, *, backtest: JobExecutor, process: ProcessRunnerExecutor) -> None:
        self.backtest = backtest
        self.process = process

    def execute(self, record: JobRecord, message: DispatchMessage, context: ExecutionContext) -> ExecutionOutcome:
        if record.kind == "backtest" and record.job_role != "supplemental":
            return self.backtest.execute(record, message, context)
        return self.process.execute(record, message, context)
