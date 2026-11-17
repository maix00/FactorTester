"""Celery JobAttempt adapter for the frozen Nautilus backtest runner.

Only the durable Job identity crosses RabbitMQ. This adapter checks that
identity, then passes the repository-owned frozen inputs to the approved
Nautilus runner. It does not create a second queue or copy market data.
"""

from __future__ import annotations

from concurrent.futures import CancelledError
import hashlib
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

from .job_reports import publish_native_job_outputs
from .replay.factor_artifacts import factor_artifact_directory
from .replay.scratch import replay_scratch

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
    return plan_kind if plan_kind == "nautilus_strategy_family" else None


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


class _StrategyRunner:
    def __init__(self, record: JobRecord, context: ExecutionContext) -> None:
        self.record = record
        self.context = context

    def __call__(self, payload: dict[str, Any], sink: Any, cancel_event: Any) -> None:
        from server.services.nautilus_bridge.catalog_stage_process import stage_catalogs_for_job
        from server.services.nautilus_bridge.replay.run_spec import (
            run_strategy_family_run_spec,
        )

        def check_cancelled() -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError("Nautilus replay cancelled")

        frozen_plan = self.record.execution_plan or {}
        plan = {**frozen_plan, **(frozen_plan.get("resolved") or {})}
        if "strategy_families" not in plan and isinstance(plan.get("strategy"), dict):
            # Adapt earlier native Job snapshots after dispatch hash validation.
            # All current replay inputs use the same strategy family list.
            plan["strategy_families"] = [plan.pop("strategy")]
        run_spec = self.record.job_spec["run_spec"]
        configuration = run_spec.get("configuration") or {}
        backtest = (configuration.get("analyses") or {}).get("backtest") or {}
        binding = self.record.job_spec.get("execution_binding") or {}
        bound_sources = bool(binding.get("inputs"))
        had_prebuilt_catalog = "catalog_inputs" in plan
        plan.pop("catalog_inputs", None)
        plan.pop("execution_binding", None)
        if bound_sources:
            plan["execution_binding"] = binding
        output = (
            Path(artifact_root()) / self.record.job_id
            / f"nautilus-strategy-{self.record.attempt}-{uuid.uuid4().hex[:8]}"
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            from server.services.nautilus_bridge.catalog_plan import (
                catalog_staging_requests, configured_catalog_bar_budget,
            )

            check_cancelled()
            if had_prebuilt_catalog or plan.get("catalog_staging") is None:
                # Early plans mixed node-local paths with staging hints.
                # Their authoritative scope survives in the frozen RunSpec.
                plan["catalog_staging"] = catalog_staging_requests(run_spec)
            if not plan["catalog_staging"]:
                raise ValueError("native backtest requires frozen signal and execution product scopes")
            node_budget = configured_catalog_bar_budget()
            frozen_budget = plan.get("max_input_bars")
            if frozen_budget is not None:
                if type(frozen_budget) is not int or frozen_budget < 1:
                    raise ValueError("frozen Bar input budget must be a positive integer")
                node_budget = min(node_budget, frozen_budget)
            plan["max_input_bars"] = node_budget
            if bound_sources:
                frequencies = {
                    item["runtime_adapter"]["frequency"].upper() for item in binding["inputs"]
                }
                if len(frequencies) != 1:
                    raise ValueError("frozen Bundle inputs require one Bar frequency")
                frequency, = frequencies
                plan["source_adapter"] = {"frequency": frequency}
            else:
                contract = backtest["execution"]["nautilus_contract"]
                plan["source_adapter"] = {
                    **contract["source_adapter"],
                    "member_key": contract["settings"]["data_source_ref"],
                }
            target = binding.get("target") or {}
            manager_id = str(target.get("manager_id") or "")
            repository = self.context.repository
            remote_reader = getattr(repository, "read_adjustment_inputs", None)
            if callable(remote_reader):
                adjustment_reader = lambda **request: remote_reader(
                    self.record, **request,
                )
            else:
                def adjustment_reader(**request):
                    from server import branding
                    from server.manager.services.execution_adjustments import read_job_adjustment_inputs

                    authority = manager_id or branding.env("SERVER_ID").strip()
                    if not authority:
                        raise ValueError("strategy adjustment inputs require an owning Manager identity")
                    return read_job_adjustment_inputs(
                        repository, manager_id=authority, job_id=self.record.job_id,
                        attempt=self.record.attempt, request=request,
                    )
            with replay_scratch(output.parent) as scratch:
                staged_output = scratch / output.name
                result = run_strategy_family_run_spec(
                    job_spec={**self.record.job_spec, "_owner": self.record.owner},
                    plan=plan, output_dir=staged_output,
                    adjustment_reader=adjustment_reader, check_cancelled=check_cancelled,
                    catalog_stager=lambda **request: stage_catalogs_for_job(
                        check_cancelled=check_cancelled, **request,
                    ),
                )
                check_cancelled()
                if result.get("reports"):
                    staged_output.rename(output)
                if result.get("factor_series") is not None:
                    factor_artifact_directory(staged_output).rename(factor_artifact_directory(output))
        except CancelledError as exc:
            sink.emit_error(str(exc), error_code="job_cancelled", cancelled=True)
            return
        except Exception as exc:
            sink.emit_error(
                f"Nautilus strategy failed: {type(exc).__name__}: {exc}",
                error_code="nautilus_strategy_failed",
            )
            return
        report_ref = publish_native_job_outputs(
            self.context.repository, self.record, output, receipt=result.get("reports"),
            factor_series=result.get("factor_series"), mode="strategy_family",
        )
        if report_ref:
            result["report_ref"] = report_ref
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
            cancel_event=CancellationFlag(context),
        )
        runner_sink = _RunnerSinkAdapter(sink)
        runner = self._runner
        if runner is None:
            plan_kind = nautilus_backtest_plan_kind(record)
            if plan_kind == "nautilus_strategy_family":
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
