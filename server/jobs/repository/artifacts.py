"""Artifact metadata, retention, and storage policy Implementation."""

from __future__ import annotations

import logging
import hashlib
import json
import os
import time
from typing import Any

from ..states import JobStatus, TERMINAL_STATUSES


_LOGGER = logging.getLogger(__name__)


def _control_store():
    """Resolve the optional remote quota store without importing it at startup."""
    from server.manager.storage.control_db import control_store_from_env

    return control_store_from_env()


def _control_server_id() -> str:
    return str(
        os.environ.get("FACTORTESTER_SERVER_ID")
        or os.environ.get("HOSTNAME")
        or "local"
    ).strip() or "local"


class JobArtifactImplementation:
    """Own artifact lifecycle and quota queries behind JobRepository."""

    _QUOTA_CATEGORY_SQL = """CASE
        WHEN artifacts.artifact_role='input' THEN
            'input:' || COALESCE(NULLIF(artifacts.artifact_kind, ''), 'other')
        WHEN artifacts.name LIKE 'report-output-bundle--%' THEN
            'output:report-output-bundle'
        ELSE 'output:' || artifacts.name
    END"""
    _QUOTA_GROUP_SQL = """CASE
        WHEN artifacts.artifact_role='output' AND
             (artifacts.content_type LIKE 'image/%' OR
              LOWER(artifacts.name) GLOB '*.png' OR
              LOWER(artifacts.name) GLOB '*.jpg' OR
              LOWER(artifacts.name) GLOB '*.jpeg' OR
              LOWER(artifacts.name) GLOB '*.webp' OR
              LOWER(artifacts.name) GLOB '*.svg') THEN 'output:image'
        WHEN artifacts.artifact_role='output' THEN 'output:data'
        WHEN artifacts.artifact_kind='factor_source' THEN 'input:factor'
        WHEN artifacts.artifact_kind='strategy_source' THEN 'input:strategy'
        WHEN artifacts.artifact_kind='product_scope' THEN 'input:product'
        ELSE 'input:other'
    END"""
    _QUOTA_GROUPS = frozenset({
        'output:image', 'output:data', 'input:factor',
        'input:strategy', 'input:product', 'input:other',
    })

    @staticmethod
    def _cleanup_token(rows: list[Any], *, artifact_name: str = "") -> str:
        identity = [
            [str(row["category"]), str(row["job_id"]), str(row["name"]),
             str(row["content_hash"]), int(row["size_bytes"])]
            for row in rows
        ]
        return hashlib.sha256(json.dumps(
            [artifact_name, identity] if artifact_name else identity,
            ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")).hexdigest()

    @staticmethod
    def _validate_cleanup_scope(job_id: str, artifact_name: str) -> None:
        if job_id and (len(job_id) > 128 or not all(
            char.isalnum() or char in "._-" for char in job_id
        )):
            raise ValueError("invalid job id")
        if artifact_name and (not job_id or len(artifact_name) > 255 or "\x00" in artifact_name):
            raise ValueError("invalid artifact scope")

    def scoped_cleanup_preview(
        self, *, owner: str, job_id: str, artifact_name: str = "",
    ) -> dict[str, Any]:
        """Read only the requested Job's eligible output metadata."""
        if not job_id:
            raise ValueError("job id is required")
        self._validate_cleanup_scope(job_id, artifact_name)
        label = self._QUOTA_CATEGORY_SQL
        terminal = tuple(status.value for status in TERMINAL_STATUSES)
        name_filter = "AND artifacts.name=?" if artifact_name else ""
        args = (str(owner), job_id, *terminal, *((artifact_name,) if artifact_name else ()))
        with self._connection() as conn:
            rows = conn.execute(f"""
                SELECT {label} AS category, artifacts.job_id, artifacts.name,
                       artifacts.content_hash, artifacts.size_bytes
                FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE jobs.owner=? AND artifacts.job_id=? AND artifacts.state='active'
                  AND artifacts.artifact_role='output'
                  AND jobs.status IN ({','.join('?' for _ in terminal)})
                  {name_filter}
                ORDER BY category, artifacts.job_id, artifacts.name
            """, args).fetchall()
        return {
            "storage_server_id": _control_server_id(),
            "job_cleanup_preview": {
                "job_id": job_id,
                "artifact_name": artifact_name or None,
                "artifact_count": len(rows),
                "bytes": sum(int(row["size_bytes"]) for row in rows),
                "token": self._cleanup_token(rows, artifact_name=artifact_name),
            },
        }

    def storage_inventory(
        self, *, owner: str, category: str = "", limit: int = 50,
        offset: int = 0, group: str = "", job_id: str = "",
    ) -> dict[str, Any]:
        """Page one owner's artifact metadata without opening artifact bytes.

        This is deliberately local: global quota totals come from the control
        store, while each storage server remains authoritative for its files.
        """
        limit = max(1, min(int(limit), 100))
        offset = max(0, int(offset))
        category = str(category or "").strip()
        group = str(group or "").strip()
        job_id = str(job_id or "").strip()
        if group and group not in self._QUOTA_GROUPS:
            raise ValueError("invalid storage group")
        if job_id and (len(job_id) > 128 or not all(
            char.isalnum() or char in '._-' for char in job_id
        )):
            raise ValueError("invalid job id")
        label = self._QUOTA_CATEGORY_SQL
        group_label = self._QUOTA_GROUP_SQL
        with self._connection() as conn:
            categories = conn.execute(f"""
                SELECT {label} AS category, artifacts.artifact_role AS role,
                    COUNT(*) AS artifact_count,
                    COALESCE(SUM(artifacts.size_bytes), 0) AS bytes
                FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE jobs.owner=? AND artifacts.state='active'
                GROUP BY category, artifacts.artifact_role
                ORDER BY bytes DESC, category
            """, (str(owner),)).fetchall()
            result: dict[str, Any] = {
                "categories": [dict(row) for row in categories],
                "storage_server_id": _control_server_id(),
                "covered_bytes": sum(int(row["bytes"]) for row in categories),
            }
            groups = conn.execute(f"""
                SELECT {group_label} AS quota_group,
                    COUNT(*) AS artifact_count,
                    COALESCE(SUM(artifacts.size_bytes), 0) AS bytes,
                    COUNT(DISTINCT artifacts.job_id) AS job_count
                FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE jobs.owner=? AND artifacts.state='active'
                GROUP BY quota_group
            """, (str(owner),)).fetchall()
            result['business_groups'] = [dict(row) for row in groups]
            eligible_rows = conn.execute(f"""
                SELECT {label} AS category, artifacts.job_id, artifacts.name,
                    artifacts.content_hash, artifacts.size_bytes,
                    artifacts.created_at
                FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE jobs.owner=? AND artifacts.state='active'
                  AND artifacts.artifact_role='output'
                  AND jobs.status IN ({','.join('?' for _ in TERMINAL_STATUSES)})
                ORDER BY category, artifacts.job_id, artifacts.name
            """, (str(owner), *(status.value for status in TERMINAL_STATUSES))).fetchall()
            by_category: dict[str, list[Any]] = {}
            for row in eligible_rows:
                by_category.setdefault(str(row["category"]), []).append(row)
            result["cleanup_categories"] = [
                {
                    "category": name, "artifact_count": len(rows),
                    "job_count": len({row["job_id"] for row in rows}),
                    "bytes": sum(int(row["size_bytes"]) for row in rows),
                    "token": self._cleanup_token(rows),
                }
                for name, rows in by_category.items()
            ]
            result["cleanup_preview"] = {
                "artifact_count": len(eligible_rows),
                "job_count": len({row["job_id"] for row in eligible_rows}),
                "bytes": sum(int(row["size_bytes"]) for row in eligible_rows),
                "token": self._cleanup_token(eligible_rows),
                "max_created_at": max((float(row["created_at"]) for row in eligible_rows), default=0),
            }
            by_group: dict[str, list[Any]] = {}
            for row in conn.execute(f"""
                SELECT {group_label} AS category, artifacts.job_id,
                    artifacts.name, artifacts.content_hash, artifacts.size_bytes
                FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE jobs.owner=? AND artifacts.state='active'
                  AND artifacts.artifact_role='output'
                  AND jobs.status IN ({','.join('?' for _ in TERMINAL_STATUSES)})
                ORDER BY category, artifacts.job_id, artifacts.name
            """, (str(owner), *(status.value for status in TERMINAL_STATUSES))).fetchall():
                by_group.setdefault(str(row['category']), []).append(row)
            result['cleanup_business_groups'] = [
                {'group': name, 'artifact_count': len(rows),
                 'job_count': len({row['job_id'] for row in rows}),
                 'bytes': sum(int(row['size_bytes']) for row in rows),
                 'token': self._cleanup_token(rows)}
                for name, rows in by_group.items()
            ]
            if group:
                where = f"jobs.owner=? AND artifacts.state='active' AND {group_label}=?"
                args = (str(owner), group)
                count = conn.execute(f"""
                    SELECT COUNT(DISTINCT artifacts.job_id) AS n
                    FROM research_job_artifacts AS artifacts
                    JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                    WHERE {where}
                """, args).fetchone()
                jobs = conn.execute(f"""
                    SELECT artifacts.job_id, jobs.kind AS job_kind,
                        jobs.status AS job_status, jobs.updated_at,
                        COUNT(*) AS artifact_count,
                        SUM(artifacts.size_bytes) AS bytes
                    FROM research_job_artifacts AS artifacts
                    JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                    WHERE {where}
                    GROUP BY artifacts.job_id
                    ORDER BY bytes DESC, artifacts.job_id LIMIT ? OFFSET ?
                """, (*args, limit, offset)).fetchall()
                result.update({'group': group, 'job_count': int(count['n']),
                               'jobs': [dict(row) for row in jobs],
                               'limit': limit, 'offset': offset})
            if job_id:
                scoped = [row for row in eligible_rows if row['job_id'] == job_id]
                result['job_cleanup_preview'] = {
                    'artifact_count': len(scoped),
                    'bytes': sum(int(row['size_bytes']) for row in scoped),
                    'token': self._cleanup_token(scoped),
                }
            if category:
                where = f"jobs.owner=? AND artifacts.state='active' AND {label}=?"
                args = (str(owner), category)
                count = conn.execute(f"""
                    SELECT COUNT(*) AS n FROM research_job_artifacts AS artifacts
                    JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                    WHERE {where}
                """, args).fetchone()
                rows = conn.execute(f"""
                    SELECT artifacts.job_id, artifacts.name, artifacts.artifact_role AS role,
                        artifacts.size_bytes, artifacts.created_at,
                        jobs.kind AS job_kind, jobs.status AS job_status,
                        jobs.workspace_id
                    FROM research_job_artifacts AS artifacts
                    JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                    WHERE {where}
                    ORDER BY artifacts.size_bytes DESC, artifacts.job_id, artifacts.name
                    LIMIT ? OFFSET ?
                """, (*args, limit, offset)).fetchall()
                result.update({
                    "category": category,
                    "item_count": int(count["n"]),
                    "items": [dict(row) for row in rows],
                    "limit": limit,
                    "offset": offset,
                })
        return result

    def mark_cleanup_outputs_deleted(
        self, *, owner: str, category: str = "", group: str = "",
        job_id: str = "", artifact_name: str = "",
        expected_count: int, expected_bytes: int, expected_token: str,
    ) -> list[dict[str, Any]]:
        """Atomically clear a previewed set of terminal output artifacts only."""
        category = str(category or "").strip()
        group = str(group or "").strip()
        job_id = str(job_id or "").strip()
        if category and not category.startswith("output:"):
            raise ValueError("only output categories can be cleared")
        if group and group not in {'output:data', 'output:image'}:
            raise ValueError("only output groups can be cleared")
        if category and group:
            raise ValueError("choose a category or group")
        self._validate_cleanup_scope(job_id, artifact_name)
        if artifact_name and (category or group):
            raise ValueError("choose an artifact or an output category or group")
        if expected_count < 0 or expected_bytes < 0:
            raise ValueError("invalid cleanup preview")
        if len(expected_token) != 64 or any(char not in "0123456789abcdef" for char in expected_token):
            raise ValueError("invalid cleanup token")
        label = self._QUOTA_GROUP_SQL if group else self._QUOTA_CATEGORY_SQL
        terminal = tuple(status.value for status in TERMINAL_STATUSES)
        clauses = ["jobs.owner=?", "artifacts.state='active'",
                   "artifacts.artifact_role='output'",
                   f"jobs.status IN ({','.join('?' for _ in terminal)})"]
        args: list[Any] = [str(owner), *terminal]
        if category:
            clauses.append(f"{label}=?")
            args.append(category)
        if group:
            clauses.append(f"{label}=?")
            args.append(group)
        if job_id:
            clauses.append('artifacts.job_id=?')
            args.append(job_id)
        if artifact_name:
            clauses.append("artifacts.name=?")
            args.append(artifact_name)
        where = " AND ".join(clauses)
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(f"""
                SELECT artifacts.*, {label} AS category
                FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE {where} ORDER BY category, artifacts.job_id, artifacts.name
            """, args).fetchall()
            actual_bytes = sum(int(row["size_bytes"]) for row in rows)
            if (len(rows) != expected_count or actual_bytes != expected_bytes
                    or self._cleanup_token(rows, artifact_name=artifact_name) != expected_token):
                raise ValueError("cleanup preview changed; refresh before deleting")
            for row in rows:
                conn.execute("""
                    UPDATE research_job_artifacts SET state='deleted', deleted_at=?
                    WHERE job_id=? AND name=? AND state='active'
                """, (time.time(), row["job_id"], row["name"]))
        self._reconcile_control_usage(str(owner))
        return [dict(row) for row in rows]

    def deleted_artifact_files(
        self, *, owner: str, after_rowid: int = 0, limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Page tombstoned paths for explicit filesystem cleanup retries."""
        if after_rowid < 0 or not 1 <= limit <= 1000:
            raise ValueError("invalid deleted artifact page")
        with self._connection() as conn:
            rows = conn.execute("""
                SELECT artifacts.rowid AS cleanup_rowid, artifacts.relative_path,
                       artifacts.size_bytes,
                       EXISTS (
                           SELECT 1 FROM research_job_artifacts AS active
                           WHERE active.relative_path=artifacts.relative_path
                             AND active.state='active'
                       ) AS active_reference
                FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE jobs.owner=? AND artifacts.state='deleted'
                  AND artifacts.rowid>?
                ORDER BY artifacts.rowid LIMIT ?
            """, (str(owner), after_rowid, limit)).fetchall()
        return [dict(row) for row in rows]

    def record_artifact(
        self,
        *,
        job_id: str,
        name: str,
        relative_path: str,
        content_type: str,
        content_hash: str,
        size_bytes: int,
        retention_mode: str = "retained",
        artifact_role: str = "output",
        artifact_kind: str = "",
        file_name: str = "",
        logical_path: str = "",
        title_zh: str = "",
    ) -> dict[str, Any]:
        now = time.time()
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            job = conn.execute(
                "SELECT status, owner FROM research_jobs WHERE job_id=?",
                (str(job_id),),
            ).fetchone()
            if job is None:
                raise KeyError("research job not found")
            if JobStatus(job["status"]) in TERMINAL_STATUSES:
                raise ValueError("terminal job artifacts are immutable")
            previous = conn.execute(
                """
                SELECT artifact_role, size_bytes, state
                FROM research_job_artifacts
                WHERE job_id=? AND name=?
                """,
                (str(job_id), str(name)),
            ).fetchone()
            stored = conn.execute(
                """
                INSERT INTO research_job_artifacts (
                    job_id, name, artifact_role, artifact_kind, file_name,
                    logical_path, title_zh, retention_mode, state, content_type,
                    relative_path, content_hash, size_bytes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, name) DO UPDATE SET
                    artifact_role=excluded.artifact_role,
                    artifact_kind=excluded.artifact_kind,
                    file_name=excluded.file_name,
                    logical_path=excluded.logical_path,
                    title_zh=excluded.title_zh,
                    retention_mode=excluded.retention_mode,
                    state='active', content_type=excluded.content_type,
                    relative_path=excluded.relative_path,
                    content_hash=excluded.content_hash,
                    size_bytes=excluded.size_bytes, created_at=excluded.created_at,
                    deleted_at=NULL
                RETURNING *
                """,
                (
                    str(job_id),
                    str(name),
                    str(artifact_role),
                    str(artifact_kind),
                    str(file_name),
                    str(logical_path),
                    str(title_zh),
                    str(retention_mode),
                    str(content_type),
                    str(relative_path),
                    str(content_hash),
                    max(0, int(size_bytes)),
                    now,
                ),
            ).fetchone()
        if stored is None:
            raise RuntimeError("artifact write returned no record")
        value = dict(stored)
        self._reconcile_control_usage(str(job["owner"]), previous_owner_row=previous)
        return value

    def record_derived_artifact(
        self,
        *,
        job_id: str,
        name: str,
        relative_path: str,
        content_type: str,
        content_hash: str,
        size_bytes: int,
        retention_mode: str = "retained",
        artifact_role: str = "output",
        artifact_kind: str = "",
        file_name: str = "",
        logical_path: str = "",
        title_zh: str = "",
    ) -> dict[str, Any]:
        """Record a user-requested report generated after terminalization.

        Execution artifacts remain immutable once a Job is terminal.  Derived
        reports are separately named and may be regenerated, so they use the
        same metadata table with an explicit terminal-safe path.
        """
        now = time.time()
        with self._connection() as conn:
            row = conn.execute(
                "SELECT job_id, owner FROM research_jobs WHERE job_id=?",
                (str(job_id),),
            ).fetchone()
            if row is None:
                raise KeyError("research job not found")
            previous = conn.execute(
                """
                SELECT artifact_role, size_bytes, state
                FROM research_job_artifacts
                WHERE job_id=? AND name=?
                """,
                (str(job_id), str(name)),
            ).fetchone()
            stored = conn.execute(
                """
                INSERT INTO research_job_artifacts (
                    job_id, name, artifact_role, artifact_kind, file_name,
                    logical_path, title_zh, retention_mode, state, content_type,
                    relative_path, content_hash, size_bytes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, name) DO UPDATE SET
                    artifact_role=excluded.artifact_role,
                    artifact_kind=excluded.artifact_kind,
                    file_name=excluded.file_name,
                    logical_path=excluded.logical_path,
                    title_zh=excluded.title_zh,
                    retention_mode=excluded.retention_mode,
                    state='active', content_type=excluded.content_type,
                    relative_path=excluded.relative_path,
                    content_hash=excluded.content_hash,
                    size_bytes=excluded.size_bytes, created_at=excluded.created_at,
                    deleted_at=NULL
                RETURNING *
                """,
                (
                    str(job_id), str(name), str(artifact_role),
                    str(artifact_kind), str(file_name), str(logical_path),
                    str(title_zh),
                    str(retention_mode), str(content_type), str(relative_path),
                    str(content_hash), max(0, int(size_bytes)), now,
                ),
            ).fetchone()
        if stored is None:
            raise RuntimeError("derived artifact write returned no record")
        value = dict(stored)
        self._reconcile_control_usage(str(row["owner"]), previous_owner_row=previous)
        return value

    def load_artifact(
        self,
        *,
        job_id: str,
        name: str,
        owner: str,
    ) -> dict[str, Any] | None:
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT artifacts.* FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE artifacts.job_id=? AND artifacts.name=? AND jobs.owner=?
                """,
                (str(job_id), str(name), str(owner)),
            ).fetchone()
        return dict(row) if row is not None else None

    def require_artifact(self, *, job_id: str, name: str) -> dict[str, Any]:
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM research_job_artifacts
                WHERE job_id=? AND name=?
                """,
                (str(job_id), str(name)),
            ).fetchone()
        if row is None:
            raise KeyError("research job artifact not found")
        return dict(row)

    def list_artifacts(
        self,
        *,
        job_id: str,
        owner: str,
    ) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT artifacts.* FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE artifacts.job_id=? AND jobs.owner=?
                ORDER BY artifacts.created_at, artifacts.name
                """,
                (str(job_id), str(owner)),
            ).fetchall()
        return [dict(row) for row in rows]

    def mark_artifacts_deleted(
        self,
        *,
        job_id: str,
        owner: str,
    ) -> list[dict[str, Any]]:
        artifacts = self.list_artifacts(job_id=job_id, owner=owner)
        now = time.time()
        with self._connection() as conn:
            conn.execute(
                """
                UPDATE research_job_artifacts SET state='deleted', deleted_at=?
                WHERE job_id=? AND job_id IN (
                    SELECT job_id FROM research_jobs WHERE owner=?
                ) AND state != 'deleted'
                """,
                (now, str(job_id), str(owner)),
            )
        self._reconcile_control_usage(str(owner))
        return artifacts

    def mark_artifact_deleted(
        self,
        *,
        job_id: str,
        owner: str,
        name: str,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT artifacts.* FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE artifacts.job_id=? AND artifacts.name=? AND jobs.owner=?
                  AND artifacts.state != 'deleted'
                """,
                (str(job_id), str(name), str(owner)),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                """
                UPDATE research_job_artifacts SET state='deleted', deleted_at=?
                WHERE job_id=? AND name=? AND state != 'deleted'
                """,
                (now, str(job_id), str(name)),
            )
        self._reconcile_control_usage(str(owner))
        return dict(row)

    def mark_owner_artifacts_deleted(
        self,
        *,
        owner: str,
        workspace_id: str = "",
    ) -> list[dict[str, Any]]:
        clauses = ["jobs.owner=?", "artifacts.state != 'deleted'"]
        args: list[Any] = [str(owner)]
        if workspace_id:
            clauses.append("jobs.workspace_id=?")
            args.append(str(workspace_id))
        now = time.time()
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                f"""
                SELECT artifacts.* FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE {' AND '.join(clauses)}
                ORDER BY artifacts.created_at, artifacts.job_id, artifacts.name
                """,
                args,
            ).fetchall()
            conn.execute(
                f"""
                UPDATE research_job_artifacts AS artifacts
                SET state='deleted', deleted_at=?
                WHERE EXISTS (
                    SELECT 1 FROM research_jobs AS jobs
                    WHERE jobs.job_id=artifacts.job_id
                      AND {' AND '.join(clauses)}
                )
                """,
                [now, *args],
            )
        value = [dict(row) for row in rows]
        self._reconcile_control_usage(str(owner))
        return value

    def delete_terminal_history(
        self,
        *,
        owner: str,
        workspace_id: str,
    ) -> tuple[list[str], list[dict[str, Any]]]:
        if not workspace_id:
            raise ValueError("workspace_id is required")
        terminal = tuple(status.value for status in TERMINAL_STATUSES)
        placeholders = ",".join("?" for _ in terminal)
        args = [str(owner), str(workspace_id), *terminal]
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            active_child = conn.execute(
                f"""
                SELECT child.job_id FROM research_jobs AS child
                JOIN research_jobs AS parent
                  ON parent.job_id=child.parent_job_id
                WHERE parent.owner=? AND parent.workspace_id=?
                  AND parent.job_role='primary'
                  AND parent.status IN ({placeholders})
                  AND child.job_role='supplemental'
                  AND child.status NOT IN ({placeholders})
                LIMIT 1
                """,
                [str(owner), str(workspace_id), *terminal, *terminal],
            ).fetchone()
            if active_child is not None:
                raise RuntimeError(
                    "active supplemental job must finish or be cancelled before deleting history"
                )
            jobs = conn.execute(
                f"""
                SELECT job_id FROM research_jobs
                WHERE owner=? AND workspace_id=?
                  AND status IN ({placeholders})
                ORDER BY updated_at, job_id
                """,
                args,
            ).fetchall()
            job_ids = [str(row["job_id"]) for row in jobs]
            if not job_ids:
                return [], []
            job_placeholders = ",".join("?" for _ in job_ids)
            artifacts = conn.execute(
                f"""
                SELECT * FROM research_job_artifacts
                WHERE job_id IN ({job_placeholders})
                ORDER BY job_id, created_at, name
                """,
                job_ids,
            ).fetchall()
            conn.execute(
                f"""
                DELETE FROM research_jobs
                WHERE owner=? AND workspace_id=?
                  AND status IN ({placeholders})
                """,
                args,
            )
        self._reconcile_control_usage(str(owner))
        return job_ids, [dict(row) for row in artifacts]

    def storage_usage(self, *, owner: str, job_bytes: int | None = None) -> int:
        if job_bytes is None:
            job_bytes = self.storage_breakdown(owner=owner)["artifact_bytes"]
        control_store = _control_store()
        if control_store is not None:
            try:
                return control_store.unified_usage_bytes(str(owner))
            except Exception as exc:
                _LOGGER.warning("unified quota usage unavailable: %s", exc)
        return job_bytes

    def storage_breakdown(self, *, owner: str) -> dict[str, int]:
        """Return active retained bytes split into submitted inputs and outputs."""
        local = self._local_storage_breakdown(owner)
        control_store = _control_store()
        if control_store is not None:
            try:
                usage = control_store.reconcile_server_usage(
                    server_id=_control_server_id(),
                    principal=str(owner),
                    artifact_bytes=local["artifact_bytes"],
                    input_bytes=local["input_artifact_bytes"],
                    output_bytes=local["output_artifact_bytes"],
                    artifact_count=local["artifact_count"],
                    input_count=local["input_artifact_count"],
                    output_count=local["output_artifact_count"],
                )
            except Exception as exc:
                _LOGGER.warning("global quota usage reconciliation failed: %s", exc)
            else:
                return {
                    "artifact_count": usage["artifact_count"],
                    "artifact_bytes": usage["artifact_bytes"],
                    "output_artifact_count": usage["output_count"],
                    "output_artifact_bytes": usage["output_bytes"],
                    "input_artifact_count": usage["input_count"],
                    "input_artifact_bytes": usage["input_bytes"],
                }
        return local

    def storage_servers(self, *, owner: str) -> list[dict[str, Any]]:
        """Return attributed per-server Job snapshots when the control store is up."""
        control_store = _control_store()
        if control_store is not None:
            try:
                return control_store.usage_by_server(str(owner))
            except Exception as exc:
                _LOGGER.warning("global quota per-server read failed: %s", exc)
        return []

    def _local_storage_breakdown(self, owner: str) -> dict[str, int]:
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS artifact_count,
                    COALESCE(SUM(size_bytes), 0) AS artifact_bytes,
                    SUM(CASE WHEN artifacts.artifact_role='output'
                             THEN 1 ELSE 0 END) AS output_artifact_count,
                    COALESCE(SUM(CASE WHEN artifacts.artifact_role='output'
                                      THEN artifacts.size_bytes ELSE 0 END), 0)
                        AS output_artifact_bytes,
                    SUM(CASE WHEN artifacts.artifact_role='input'
                             THEN 1 ELSE 0 END) AS input_artifact_count,
                    COALESCE(SUM(CASE WHEN artifacts.artifact_role='input'
                                      THEN artifacts.size_bytes ELSE 0 END), 0)
                        AS input_artifact_bytes
                FROM research_job_artifacts AS artifacts
                JOIN research_jobs AS jobs ON jobs.job_id=artifacts.job_id
                WHERE jobs.owner=? AND artifacts.state='active'
                """,
                (str(owner),),
            ).fetchone()
        return {
            "artifact_count": int(row["artifact_count"] or 0),
            "artifact_bytes": int(row["artifact_bytes"] or 0),
            "output_artifact_count": int(row["output_artifact_count"] or 0),
            "output_artifact_bytes": int(
                row["output_artifact_bytes"] or 0
            ),
            "input_artifact_count": int(row["input_artifact_count"] or 0),
            "input_artifact_bytes": int(row["input_artifact_bytes"] or 0),
        }

    def storage_quota(self, *, owner: str, default_bytes: int) -> int:
        control_store = _control_store()
        if control_store is not None:
            return control_store.quota_bytes(
                str(owner), default_bytes=default_bytes,
            )
        with self._connection() as conn:
            row = conn.execute(
                "SELECT quota_bytes FROM user_storage_policies WHERE owner=?",
                (str(owner),),
            ).fetchone()
        return (
            int(row["quota_bytes"])
            if row is not None
            else max(0, int(default_bytes))
        )

    def set_storage_quota(self, *, owner: str, quota_bytes: int) -> None:
        control_store = _control_store()
        if control_store is not None:
            control_store.set_quota(str(owner), max(0, int(quota_bytes)))
            return
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO user_storage_policies(owner, quota_bytes, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(owner) DO UPDATE SET
                    quota_bytes=excluded.quota_bytes, updated_at=excluded.updated_at
                """,
                (str(owner), max(0, int(quota_bytes)), time.time()),
            )

    def _reconcile_control_usage(
        self,
        owner: str,
        *,
        previous_owner_row: object | None = None,
    ) -> None:
        """Refresh this server's snapshot after an artifact mutation.

        The local SQLite transaction remains authoritative for the file just
        written.  A temporary PostgreSQL outage therefore does not corrupt the
        artifact, but it is logged and the next usage read retries the
        reconciliation before returning a global total.
        """
        if _control_store() is None:
            return
        try:
            self.storage_breakdown(owner=owner)
        except Exception as exc:
            _LOGGER.warning("global quota usage reconciliation failed: %s", exc)
