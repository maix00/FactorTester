"""Standalone dispatcher loop: outbox -> RabbitMQ.

Run this next to the Manager, not inside a Celery worker.  It refuses to claim
rows unless this deployment has a complete Nautilus Job executor, so a missing
worker image cannot silently lose messages.
"""

from __future__ import annotations

import argparse
import logging
import os

from server import branding
from server.jobs.repository.sqlite import JobRepository
import time
from pathlib import Path

import settings as Settings

from .celery_app import resolve_executor
from .dispatcher import DispatchRunner, publisher_from_env
from .outbox import DispatchOutbox
from .planning import PlanningDispatcher

LOGGER = logging.getLogger("factortester.job-dispatcher")
DB_ENV = "FACTORTESTER_JOB_DB"
INTERVAL_ENV = "FACTORTESTER_DISPATCH_INTERVAL"


def build_runner() -> DispatchRunner:
    from .preflight import check_deployment

    report = check_deployment(check_executor=False)
    if not report["ok"]:
        raise RuntimeError("job dispatch preflight failed: " + "; ".join(report["errors"]))
    db_path = Path(os.environ.get(DB_ENV, "") or Settings.CACHE_DB_PATH)
    outbox = DispatchOutbox(db_path)
    outbox.ensure_schema()
    repository = JobRepository(db_path)
    repository.recover_expired_leases()
    return DispatchRunner(
        outbox,
        publisher_from_env(),
        preflight=repository.recover_expired_leases,
        target_online=repository.worker_target_online,
    )


def run_forever(*, interval: float | None = None) -> None:
    seconds = float(
        interval if interval is not None
        else os.environ.get(INTERVAL_ENV, "1.0")
    )
    if seconds <= 0:
        raise ValueError("dispatch interval must be > 0")
    runner = build_runner()
    repository = JobRepository(Path(os.environ.get(DB_ENV, "") or Settings.CACHE_DB_PATH))
    planner = PlanningDispatcher(
        repository, publisher_from_env(),
        target_online=repository.worker_target_online,
    )
    LOGGER.info("job dispatcher started interval=%.2fs", seconds)
    while True:
        from server.jobs.source_tasks.schedules import due_once
        due_once(repository)
        planning = planner.run_once(limit=10)
        if planning["claimed"]:
            LOGGER.info("job planning %s", planning)
        result = runner.run_once(limit=10)
        if result["claimed"]:
            LOGGER.info("job dispatch %s", result)
        time.sleep(seconds)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    if args.once:
        print(build_runner().run_once(limit=10))
        return 0
    run_forever(interval=args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
