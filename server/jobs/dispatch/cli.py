"""Operator CLI for the Job dispatch outbox (no broker connection)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import settings as Settings

from .outbox import DispatchOutbox

DB_ENV = "FACTORTESTER_JOB_DB"


def _outbox() -> DispatchOutbox:
    path = Path(os.environ.get(DB_ENV, "") or Settings.CACHE_DB_PATH)
    return DispatchOutbox(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    sub.add_parser("targets")
    show = sub.add_parser("show")
    show.add_argument("job_id")
    show.add_argument("attempt", type=int)
    retry = sub.add_parser("retry")
    retry.add_argument("job_id")
    retry.add_argument("attempt", type=int)
    supplemental = sub.add_parser("reconcile-supplementals")
    supplemental.add_argument("--owner", required=True)
    supplemental.add_argument("--deployment", required=True)
    supplemental.add_argument("--port", required=True, type=int)
    supplemental.add_argument("--after", default="")
    supplemental.add_argument("--limit", type=int, default=50)
    supplemental.add_argument("--apply-job", metavar="JOB_ID")
    args = parser.parse_args(argv)
    outbox = _outbox()
    if args.command == "reconcile-supplementals":
        from .supplemental_recovery import inspect_missing_outbox, repair_missing_outbox

        if not args.owner.strip() or not args.deployment.strip() or not 1 <= args.port <= 65535:
            supplemental.error("owner, deployment and a valid worker port are required")
        if not 1 <= args.limit <= 100:
            supplemental.error("--limit must be between 1 and 100")
        scope = {"owner": args.owner, "deployment": args.deployment, "port": args.port}
        if args.apply_job:
            if args.after:
                supplemental.error("--after applies to inspection only")
            result = repair_missing_outbox(outbox.db_path, job_id=args.apply_job, **scope)
            exit_code = 0 if result["outcome"] == "reconciled" else 1
        else:
            result = inspect_missing_outbox(outbox.db_path, after=args.after, limit=args.limit, **scope)
            exit_code = 0
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return exit_code
    if args.command == "status":
        print(json.dumps(outbox.counts(), ensure_ascii=False, sort_keys=True))
        return 0
    if args.command == "targets":
        from server.jobs.repository.sqlite import JobRepository

        db = Path(os.environ.get(DB_ENV, "") or Settings.CACHE_DB_PATH)
        print(json.dumps(JobRepository(db).list_worker_targets(), ensure_ascii=False, sort_keys=True))
        return 0
    if args.command == "show":
        record = outbox.get((args.job_id, args.attempt))
        if record is None:
            print("not found")
            return 1
        print(json.dumps({
            "job_id": record.job_id,
            "attempt": record.attempt,
            "deployment_id": record.deployment_id,
            "service_port": record.message.service_port,
            "status": record.status,
            "attempts": record.attempts,
        }, ensure_ascii=False, sort_keys=True))
        return 0
    outbox.requeue((args.job_id, args.attempt))
    print("requeued")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
