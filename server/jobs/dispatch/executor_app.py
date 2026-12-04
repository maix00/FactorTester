"""Default executor router; load dependencies only for the executed Job kind.

Screening/other process Jobs need neither a futures catalog nor a Nautilus
installation. Backtests retain the existing Nautilus executor unchanged.
"""
from __future__ import annotations

from .executors import JobExecutorRouter, ProcessRunnerExecutor


def _process_runner(name):
    def run(payload, sink, cancelled):
        from server.jobs.dispatch import research_runners as process_runners
        return getattr(process_runners, name)(payload, sink, cancelled)
    return run


def _source_task(payload, sink, cancelled):
    from server.jobs.source_tasks.runner import run
    return run(payload, sink, cancelled)


def _screening(payload, sink, cancelled):
    from server.services.screening_strategy_runner import run_screening
    return run_screening(payload, sink, cancelled)


class _Backtest:
    def execute(self, record, message, context):
        from server.services.nautilus_bridge.job_executor import NautilusJobExecutor
        return NautilusJobExecutor().execute(record, message, context)


executor = JobExecutorRouter(
    backtest=_Backtest(),
    process=ProcessRunnerExecutor({
        "source_task": _source_task,
        "screening": _screening,
        "ic": _process_runner("run_ic"),
        "factor_evaluation": _process_runner("run_factor_evaluation"),
        "factor_type_analysis": _process_runner("run_factor_type_analysis"),
    }),
)
