"""Inspect and repair queued supplemental Jobs created before outbox dispatch."""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
import sqlite3
import time

import orjson

from server.jobs.assurance import canonical_hash
from server.jobs.supplemental.registry import adapter
from server.services.research_run_identity import hash_run_spec
from tools.data.sqlite.db import connect_sqlite

from .contract import DispatchMessage, SUPPLEMENTAL_RUNNER_PATH
from .outbox import enqueue


_SELECT = """
    SELECT child.*, parent.owner AS parent_owner, parent.run_id AS parent_run_id,
           parent.status AS parent_status, parent.job_role AS parent_role,
           outbox.status AS outbox_status
    FROM research_jobs AS child
    LEFT JOIN research_jobs AS parent ON parent.job_id=child.parent_job_id
    LEFT JOIN research_job_dispatch_outbox AS outbox
      ON outbox.job_id=child.job_id AND outbox.attempt=child.attempt
    WHERE child.owner=? AND child.deployment_id=? AND child.job_role='supplemental'
"""


def _message(row: sqlite3.Row, port: int) -> DispatchMessage:
    if row["status"] != "queued" or row["started_at"] is not None or row["cancel_requested_at"] is not None:
        raise ValueError("attempt_not_unclaimed")
    if row["outbox_status"] is not None:
        raise ValueError("outbox_exists")
    if row["runner_path"] != SUPPLEMENTAL_RUNNER_PATH:
        raise ValueError("unsupported_runner")
    if row["service_port"] not in (0, port):
        raise ValueError("route_conflict")
    if not row["owner_subject"] or not row["owner_issuer"]:
        raise ValueError("owner_identity_missing")
    if (
        row["parent_owner"] != row["owner"] or row["parent_run_id"] != row["run_id"]
        or row["parent_role"] != "primary"
        or row["parent_status"] not in {"succeeded", "failed", "cancelled"}
    ):
        raise ValueError("parent_unavailable")
    try:
        registered = adapter(row["supplemental_kind"])
    except ValueError:
        raise ValueError("unsupported_adapter") from None
    if registered.parent_kinds and row["kind"] not in registered.parent_kinds:
        raise ValueError("unsupported_parent_kind")

    raw = row["job_spec_json"].encode()
    if hashlib.sha256(raw).hexdigest() != row["job_spec_hash"]:
        raise ValueError("job_spec_hash_mismatch")
    spec = orjson.loads(raw)
    run_spec = spec.get("run_spec") if isinstance(spec, dict) else None
    plan = orjson.loads(row["execution_plan_json"] or "null")
    if (
        not isinstance(run_spec, dict) or not isinstance(plan, dict)
        or not isinstance(spec.get("supplemental_payload"), dict)
        or spec.get("parent_job_id") != row["parent_job_id"]
        or spec.get("supplemental_kind") != row["supplemental_kind"]
        or plan.get("parent_job_id") != row["parent_job_id"]
        or plan.get("kind") != row["supplemental_kind"]
        or plan.get("source_artifact_hash") != row["source_artifact_hash"]
        or canonical_hash(plan) != row["execution_plan_hash"]
    ):
        raise ValueError("frozen_inputs_unverified")
    if registered.kind == "custom_python_analysis":
        _verify_custom_source(spec["supplemental_payload"], row["source_artifact_hash"])
    elif registered.kind == "report_output_generation":
        from server.jobs.report_outputs import validate_test_output_requests

        try:
            requests = validate_test_output_requests(
                spec["supplemental_payload"].get("output_requests"), ["ic"], phase="after_run",
            )
        except (TypeError, ValueError):
            raise ValueError("output_requests_unverified") from None
        if not requests:
            raise ValueError("output_requests_unverified")
    digest = hash_run_spec(run_spec)
    if row["run_spec_hash"] and row["run_spec_hash"] != digest:
        raise ValueError("run_spec_hash_mismatch")
    return DispatchMessage(
        row["job_id"], row["attempt"], row["deployment_id"],
        digest, row["job_spec_hash"], port,
    )


def _verify_custom_source(payload: dict, digest: str) -> None:
    from server.jobs.artifacts import artifact_root
    from server.jobs.supplemental.custom_python import MAX_SOURCE_BYTES

    relative = payload.get("source_relative_path")
    if not isinstance(relative, str) or not relative or payload.get("source_content_hash") != digest:
        raise ValueError("custom_source_unverified")
    root = artifact_root(create=False)
    path = (root / relative).resolve()
    if Path(relative).is_absolute() or root not in path.parents:
        raise ValueError("custom_source_unverified")
    try:
        if not path.is_file() or path.stat().st_size > MAX_SOURCE_BYTES:
            raise ValueError("custom_source_unverified")
        with path.open("rb") as stream:
            if hashlib.sha256(stream.read(MAX_SOURCE_BYTES + 1)).hexdigest() != digest:
                raise ValueError("custom_source_unverified")
    except OSError:
        raise ValueError("custom_source_unverified") from None


def _decision(row: sqlite3.Row, port: int) -> tuple[dict, DispatchMessage | None]:
    result = {
        "job_id": row["job_id"], "attempt": row["attempt"],
        "previous_port": row["service_port"], "previous_run_spec_hash": row["run_spec_hash"],
    }
    try:
        message = _message(row, port)
    except orjson.JSONDecodeError:
        return {**result, "outcome": "frozen_inputs_unverified"}, None
    except ValueError as exc:
        return {**result, "outcome": str(exc)}, None
    return {**result, "outcome": "eligible", "dispatch": message.to_dict()}, message


def inspect_missing_outbox(
    db_path: Path, *, owner: str, deployment: str, port: int, after: str = "", limit: int = 50,
) -> dict:
    """Read one page without invoking repository schema setup."""
    if not 1 <= limit <= 100 or not 1 <= port <= 65535 or not owner or not deployment:
        raise ValueError("owner, deployment, port and page limit are required")
    with connect_sqlite(db_path, readonly=True) as conn:
        rows = conn.execute(
            _SELECT + """
              AND child.status='queued' AND outbox.job_id IS NULL AND child.job_id>?
              ORDER BY child.job_id LIMIT ?
            """,
            (owner, deployment, after, limit + 1),
        ).fetchall()
    entries = [_decision(row, port)[0] for row in rows[:limit]]
    return {
        "entries": entries,
        "page_counts": dict(Counter(entry["outcome"] for entry in entries)),
        "next_after": entries[-1]["job_id"] if len(rows) > limit else None,
    }


def repair_missing_outbox(db_path: Path, *, owner: str, deployment: str, port: int, job_id: str) -> dict:
    """Revalidate and insert once, atomically with the Job dispatch coordinates."""
    if not db_path.is_file():
        raise FileNotFoundError("Job database does not exist")
    with connect_sqlite(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(_SELECT + " AND child.job_id=?", (owner, deployment, job_id)).fetchone()
        if row is None:
            return {"job_id": job_id, "outcome": "job_not_found"}
        result, message = _decision(row, port)
        if message is None:
            return result
        online = conn.execute(
            """SELECT 1 FROM research_job_worker_targets
               WHERE deployment_id=? AND service_port=? AND expires_at>=?""",
            (deployment, port, time.time()),
        ).fetchone()
        if online is None:
            return {**result, "outcome": "worker_unavailable"}
        conn.execute(
            "UPDATE research_jobs SET service_port=?, run_spec_hash=? WHERE job_id=? AND attempt=?",
            (port, message.run_spec_hash, job_id, message.attempt),
        )
        enqueue(conn, message)
        return {**result, "outcome": "reconciled"}
