"""Owner-scoped workspace Job history and confirmation snapshots."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..states import TERMINAL_STATUSES
from .artifacts import _control_server_id


_TERMINAL = tuple(sorted(status.value for status in TERMINAL_STATUSES))
_STATUS_PARAMS = ", ".join("?" for _ in _TERMINAL)
_SCOPE = f"owner=? AND workspace_id=? AND status IN ({_STATUS_PARAMS})"


def _history_snapshot(conn, *, owner: str, workspace_id: str) -> dict[str, Any]:
    args = (owner, workspace_id, *_TERMINAL)
    digest = hashlib.sha256(json.dumps(
        ["workspace-job-history", _control_server_id(), owner, workspace_id],
        ensure_ascii=False,
    ).encode())
    count = 0
    for row in conn.execute(f"""
        SELECT job_id, status, updated_at, job_spec_hash
        FROM research_jobs WHERE {_SCOPE}
        ORDER BY updated_at, job_id
    """, args):
        digest.update(json.dumps(tuple(row), ensure_ascii=False).encode())
        count += 1
    blocked = conn.execute(f"""
        SELECT 1 FROM research_jobs AS child
        JOIN research_jobs AS parent ON parent.job_id=child.parent_job_id
        WHERE parent.owner=? AND parent.workspace_id=?
          AND parent.job_role='primary' AND parent.status IN ({_STATUS_PARAMS})
          AND child.job_role='supplemental' AND child.status NOT IN ({_STATUS_PARAMS})
        LIMIT 1
    """, (*args, *_TERMINAL)).fetchone()
    return {"job_count": count, "token": digest.hexdigest(), "active_supplemental": blocked is not None}


class JobHistoryImplementation:
    def workspace_history(
        self, *, owner: str, workspace_id: str, limit: int, offset: int,
    ) -> dict[str, Any]:
        """Fetch only one server's primary Job navigation rows for the workspace."""
        with self._connection() as conn:
            rows = conn.execute("""
                SELECT job_id, status, kind, service_port, updated_at,
                    COALESCE(NULLIF(json_extract(job_spec_json, '$.task_name'), ''),
                             json_extract(job_spec_json, '$.name'), '') AS task_name,
                    json_extract(job_spec_json, '$.execution_binding.target.node_id') AS execution_node_id,
                    json_extract(job_spec_json, '$.execution_binding.target.manager_id') AS execution_server_id
                FROM research_jobs
                WHERE owner=? AND workspace_id=? AND job_role='primary'
                ORDER BY updated_at DESC, job_id DESC LIMIT ? OFFSET ?
            """, (owner, workspace_id, limit + 1, offset)).fetchall()
        return {"jobs": [dict(row) for row in rows[:limit]], "has_more": len(rows) > limit}

    def workspace_history_cleanup_preview(
        self, *, owner: str, workspace_id: str,
    ) -> dict[str, Any]:
        with self._connection() as conn:
            conn.execute("BEGIN")
            return _history_snapshot(conn, owner=owner, workspace_id=workspace_id)

    def delete_terminal_history(
        self,
        *,
        owner: str,
        workspace_id: str,
        expected_token: str | None = None,
        expected_count: int | None = None,
    ) -> tuple[list[str], list[dict[str, Any]]]:
        if not workspace_id:
            raise ValueError("workspace_id is required")
        args = (str(owner), str(workspace_id), *_TERMINAL)
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            snapshot = _history_snapshot(conn, owner=owner, workspace_id=workspace_id)
            if snapshot["active_supplemental"]:
                raise RuntimeError(
                    "active supplemental job must finish or be cancelled before deleting history"
                )
            if expected_token is not None and (
                expected_token != snapshot["token"] or expected_count != snapshot["job_count"]
            ):
                raise ValueError("job history changed; refresh before deleting")
            jobs = conn.execute(
                f"""
                SELECT job_id FROM research_jobs
                WHERE {_SCOPE}
                ORDER BY updated_at, job_id
                """,
                args,
            ).fetchall()
            job_ids = [str(row["job_id"]) for row in jobs]
            if not job_ids:
                return [], []
            artifacts = conn.execute(
                f"""
                SELECT artifacts.relative_path, artifacts.size_bytes
                FROM research_jobs AS jobs
                JOIN research_job_artifacts AS artifacts ON artifacts.job_id=jobs.job_id
                WHERE jobs.owner=? AND jobs.workspace_id=?
                  AND jobs.status IN ({_STATUS_PARAMS})
                ORDER BY artifacts.job_id, artifacts.created_at, artifacts.name
                """,
                args,
            ).fetchall()
            conn.execute(
                f"""
                DELETE FROM research_jobs
                WHERE {_SCOPE}
                """,
                args,
            )
        self._reconcile_control_usage(str(owner))
        return job_ids, [dict(row) for row in artifacts]

