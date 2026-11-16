"""Celery JobAttempt adapter for the frozen Nautilus backtest runner.

Only the durable Job identity crosses RabbitMQ. This adapter checks that
identity, then passes the repository-owned frozen inputs to the approved
Nautilus runner. It does not create a second queue or copy market data.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import uuid
from typing import Any

import orjson

from server.jobs.artifacts import artifact_root
from server.jobs.assurance import canonical_hash
from server.jobs.dispatch.artifact_events import CancellationFlag, DispatchEventSink
from server.jobs.dispatch.contract import DispatchMessage
from server.jobs.dispatch.worker import ExecutionContext, ExecutionOutcome
from server.jobs.models import JobRecord
from server.services.research_run_identity import (
    NAUTILUS_RUN_SPEC_VERSION,
    hash_run_spec,
)

from .job_reports import publish_native_job_report, register_factor_artifacts
from .replay.factor_artifacts import factor_artifact_directory

NAUTILUS_BACKTEST_RUNNER_PATH = (
    "server.services.nautilus_bridge.job_executor:execute_nautilus_job"
)


class NautilusJobValidationError(ValueError):
    """A durable JobAttempt no longer matches its dispatched identity."""


def nautilus_backtest_plan_kind(record: JobRecord) -> str | None:
    """Resolve a frozen plan to one of the native backtest runner kinds."""
    if record.kind != "backtest" or record.runner_path != NAUTILUS_BACKTEST_RUNNER_PATH:
        return None
    run_spec = record.job_spec.get("run_spec")
    if not isinstance(run_spec, dict) or run_spec.get("run_spec_version") != NAUTILUS_RUN_SPEC_VERSION:
        return None
    plan_kind = (record.execution_plan or {}).get("kind")
    if plan_kind in ("nautilus_catalog_replay", "nautilus_strategy_family"):
        return plan_kind
    if plan_kind == "backtest":
        configuration = run_spec.get("configuration")
        analyses = configuration.get("analyses") if isinstance(configuration, dict) else None
        backtest = analyses.get("backtest") if isinstance(analyses, dict) else None
        execution = backtest.get("execution") if isinstance(backtest, dict) else None
        if isinstance(execution, dict) and execution.get("backend") == "nautilus_trader":
            return "nautilus_strategy_family"
    return None


def _verify_dispatch(record: JobRecord, message: DispatchMessage) -> dict[str, Any]:
    if record.kind != "backtest":
        raise NautilusJobValidationError("Nautilus executor only accepts backtest Jobs")
    if (record.job_id, record.attempt) != message.identity:
        raise NautilusJobValidationError("dispatch identity differs from the claimed JobAttempt")
    if record.deployment_id != message.deployment_id:
        raise NautilusJobValidationError("dispatch deployment differs from the JobAttempt")
    if record.service_port != message.service_port:
        raise NautilusJobValidationError("dispatch service port differs from the JobAttempt")
    if not record.job_spec or not record.job_spec_hash:
        raise NautilusJobValidationError("JobAttempt has no immutable job specification")
    job_hash = hashlib.sha256(
        orjson.dumps(record.job_spec, option=orjson.OPT_SORT_KEYS)
    ).hexdigest()
    if job_hash != record.job_spec_hash or job_hash != message.job_spec_hash:
        raise NautilusJobValidationError("dispatched job_spec hash differs from durable Job data")
    if record.run_spec_hash != message.run_spec_hash:
        raise NautilusJobValidationError("dispatch RunSpec hash differs from the JobAttempt")
    run_spec = record.job_spec.get("run_spec")
    if not isinstance(run_spec, dict):
        raise NautilusJobValidationError("JobAttempt has no frozen RunSpec")
    if hash_run_spec(run_spec) != record.run_spec_hash:
        raise NautilusJobValidationError("frozen RunSpec hash differs from the JobAttempt")
    if run_spec.get("run_spec_version") != NAUTILUS_RUN_SPEC_VERSION:
        raise NautilusJobValidationError(
            f"only RunSpec v{NAUTILUS_RUN_SPEC_VERSION} can execute on Nautilus"
        )
    if not isinstance(record.execution_plan, dict) or not record.execution_plan_hash:
        raise NautilusJobValidationError("JobAttempt has no immutable execution plan")
    if canonical_hash(record.execution_plan) != record.execution_plan_hash:
        raise NautilusJobValidationError("execution plan hash differs from durable Job data")
    if record.runner_path != NAUTILUS_BACKTEST_RUNNER_PATH:
        raise NautilusJobValidationError("JobAttempt is not bound to the Nautilus backtest runner")
    return run_spec


class _RunnerSinkAdapter:
    """Normalize bridge runner errors without changing Job events."""

    def __init__(self, sink: Any) -> None:
        self._sink = sink

    def __getattr__(self, name: str) -> Any:
        return getattr(self._sink, name)

    def emit_result(self, data: dict[str, Any]) -> None:
        self._sink.emit_progress(1, 1, "post_replay", percent=100.0)
        self._sink.emit_result_summary(data)

    def emit_error(self, error: str, traceback: str = "", **extra: Any) -> None:
        code = extra.pop("error_code", None)
        self._sink.emit_error(error, traceback, code=code, **extra)


class _ReplayRunner:
    """Run the bounded, receipt-checked Nautilus catalog replay for one Job."""

    def __init__(self, record: JobRecord, context: ExecutionContext) -> None:
        self.record = record
        self.context = context

    def __call__(self, payload: dict[str, Any], sink: Any, cancel_event: Any) -> None:
        from dataclasses import asdict

        from server.services.nautilus_bridge.replay.catalog_replay import (
            ReplayInput,
            run_small_catalog_replay,
        )

        frozen_plan = self.record.execution_plan or {}
        plan = {**frozen_plan, **(frozen_plan.get("resolved") or {})}
        raw_inputs = plan.get("catalog_inputs")
        if not isinstance(raw_inputs, list) or not raw_inputs:
            sink.emit_error(
                "execution plan has no catalog inputs",
                error_code="nautilus_replay_invalid_plan",
            )
            return
        allowed_root = Path(
            os.environ.get("FACTORTESTER_NAUTILUS_CATALOG_ROOT", "/data")
        ).resolve()
        inputs = []
        for item in raw_inputs:
            if not isinstance(item, dict):
                sink.emit_error(
                    "catalog input must be an object",
                    error_code="nautilus_replay_invalid_plan",
                )
                return
            folder = Path(str(item.get("catalog_dir") or "")).resolve()
            if not folder.is_relative_to(allowed_root):
                sink.emit_error(
                    "catalog input is outside the configured catalog root",
                    error_code="nautilus_replay_forbidden_path",
                )
                return
            contract = str(item.get("contract_uid") or "").strip()
            if not contract:
                sink.emit_error(
                    "catalog input has no contract uid",
                    error_code="nautilus_replay_invalid_plan",
                )
                return
            inputs.append(ReplayInput(folder, contract))
        output = (
            Path(artifact_root()) / self.record.job_id
            / f"nautilus-replay-{self.record.attempt}-{uuid.uuid4().hex[:8]}"
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            receipt = run_small_catalog_replay(
                tuple(inputs), output,
                max_input_bars=int(plan.get("max_input_bars") or 200),
                batch_minutes=int(plan.get("batch_minutes") or 20),
                synthetic_order_probe=bool(plan.get("synthetic_order_probe")),
                write_replay_receipt=False,
                position_cost_basis=str(
                    plan.get("position_cost_basis") or "WEIGHTED_AVERAGE"
                ),
            )
        except NotImplementedError as exc:
            sink.emit_error(str(exc), error_code="nautilus_execution_unavailable")
            return
        except Exception as exc:  # runner errors surface as Job failure
            sink.emit_error(
                f"Nautilus replay failed: {type(exc).__name__}: {exc}",
                error_code="nautilus_replay_failed",
            )
            return
        result = asdict(receipt)
        report_ref = publish_native_job_report(
            self.context.repository, self.record, output, result["reports"],
            mode="catalog_replay",
        )
        if report_ref:
            result["report_ref"] = report_ref
        sink.emit_result(result)


class _StrategyRunner:
    def __init__(self, record: JobRecord, context: ExecutionContext) -> None:
        self.record = record
        self.context = context

    def __call__(self, payload: dict[str, Any], sink: Any, cancel_event: Any) -> None:
        from server.services.nautilus_bridge.replay.run_spec import (
            run_strategy_family_run_spec,
        )

        frozen_plan = self.record.execution_plan or {}
        plan = {**frozen_plan, **(frozen_plan.get("resolved") or {})}
        root = Path(os.environ.get("FACTORTESTER_NAUTILUS_CATALOG_ROOT", "/data")).resolve()
        for value in (plan.get("catalog_inputs") or {}).values():
            folder = Path(str(value.get("catalog_dir") or "")).resolve()
            if not folder.is_relative_to(root):
                sink.emit_error(
                    "strategy catalog is outside the configured catalog root",
                    error_code="nautilus_replay_forbidden_path",
                )
                return
        output = (
            Path(artifact_root()) / self.record.job_id
            / f"nautilus-strategy-{self.record.attempt}-{uuid.uuid4().hex[:8]}"
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            target = (
                (self.record.job_spec.get("execution_binding") or {}).get("target")
                or (plan.get("execution_binding") or {}).get("target")
                or {}
            )
            manager_id = str(target.get("manager_id") or "")
            if not manager_id:
                raise ValueError("strategy Job has no owning Manager identity")
            repository = self.context.repository
            remote_reader = getattr(repository, "read_adjustment_inputs", None)
            if callable(remote_reader):
                adjustment_reader = lambda **request: remote_reader(
                    self.record, **request,
                )
            else:
                from server.manager.services.execution_adjustments import (
                    read_job_adjustment_inputs,
                )

                adjustment_reader = lambda **request: read_job_adjustment_inputs(
                    repository, manager_id=manager_id,
                    job_id=self.record.job_id, attempt=self.record.attempt,
                    request=request,
                )
            result = run_strategy_family_run_spec(
                job_spec=self.record.job_spec, plan=plan, output_dir=output,
                adjustment_reader=adjustment_reader,
            )
        except Exception as exc:
            sink.emit_error(
                f"Nautilus strategy failed: {type(exc).__name__}: {exc}",
                error_code="nautilus_strategy_failed",
            )
            return
        if report := result.get("reports"):
            report_ref = publish_native_job_report(
                self.context.repository, self.record, output, report, mode="strategy_family",
            )
            if report_ref:
                result["report_ref"] = report_ref
        if result.get("factor_series") is not None:
            register_factor_artifacts(
                self.context.repository, self.record.job_id, factor_artifact_directory(output),
            )
        sink.emit_result(result)


class NautilusJobExecutor:
    """Execute one verified Nautilus RunSpec through the native bridge."""

    def __init__(self, runner: Any = None) -> None:
        self._runner = runner

    def execute(
        self, record: JobRecord, message: DispatchMessage,
        context: ExecutionContext,
    ) -> ExecutionOutcome:
        run_spec = _verify_dispatch(record, message)
        if context.cancel_requested():
            return ExecutionOutcome({}, cancelled=True)

        payload = dict(record.job_spec)
        payload.update({
            "kind": "backtest",
            "run_spec": run_spec,
            "execution_plan": record.execution_plan,
            "execution_plan_hash": record.execution_plan_hash,
            "job_id": record.job_id,
            "attempt": record.attempt,
            "runner_path": record.runner_path,
        })
        receiver = DispatchEventSink(context)
        from server.jobs.dispatch.artifact_sink import _WorkerSink

        sink = _WorkerSink(
            record.job_id,
            receiver,
            artifact_job_id=record.job_id,
            artifact_root=str(artifact_root()),
            retention_mode=record.retention_mode,
            output_requests=record.job_spec.get("output_requests") or (),
            cancel_event=CancellationFlag(context),
        )
        runner_sink = _RunnerSinkAdapter(sink)
        runner = self._runner
        if runner is None:
            plan_kind = nautilus_backtest_plan_kind(record)
            if plan_kind == "nautilus_catalog_replay":
                runner = _ReplayRunner(record, context)
            elif plan_kind == "nautilus_strategy_family":
                runner = _StrategyRunner(record, context)
            else:
                unsupported_kind = (record.execution_plan or {}).get("kind") or "<empty>"
                return ExecutionOutcome({}, error={
                    "code": "nautilus_execution_invalid_plan",
                    "message": f"unsupported Nautilus execution plan kind: {unsupported_kind}",
                })
        runner(payload, runner_sink, sink.cancel_event)

        if receiver.cancelled or context.cancel_requested():
            return ExecutionOutcome(receiver.result or {}, cancelled=True)
        if receiver.error is not None:
            return ExecutionOutcome(receiver.result or {}, error=receiver.error)
        if receiver.result is None:
            return ExecutionOutcome(
                {}, error={
                    "code": "nautilus_runner_no_result",
                    "message": "Nautilus runner returned without a result or error event",
                },
            )
        return ExecutionOutcome(receiver.result)


execute_nautilus_job = NautilusJobExecutor()


__all__ = [
    "NautilusJobExecutor", "NautilusJobValidationError", "execute_nautilus_job",
]
