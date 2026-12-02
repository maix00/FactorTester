"""Default executor router for Celery workers.

Set ``FACTORTESTER_NAUTILUS_EXECUTOR=server.jobs.dispatch.executor_app:executor``
to route backtests to the Nautilus adapter and the remaining Job kinds to their
existing process runners.
"""

from __future__ import annotations

from server.jobs.dispatch.research_runners import (
    run_factor_evaluation,
    run_factor_type_analysis,
    run_ic,
)
from server.services.nautilus_bridge.job_executor import NautilusJobExecutor

from server.jobs.source_tasks.runner import run as run_source_task

from .executors import JobExecutorRouter, ProcessRunnerExecutor

executor = JobExecutorRouter(
    backtest=NautilusJobExecutor(),
    process=ProcessRunnerExecutor({
        "source_task": run_source_task,
        "ic": run_ic,
        "factor_evaluation": run_factor_evaluation,
        "factor_type_analysis": run_factor_type_analysis,
    }),
)
