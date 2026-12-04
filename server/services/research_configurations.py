"""Canonical editable and reusable research configurations."""

from __future__ import annotations

import hashlib
import sqlite3
import time
import uuid
from copy import deepcopy
from typing import Any

import orjson

import settings as Settings

# Register the Factor v2 identity protocol for standalone migration commands.
# The web process imports it through feature modules, but migrations must not
# rely on incidental application startup order.
from tools.cli.identities.factor import (  # noqa: F401
    require_frozen_factor as _require_frozen_factor,
)
from tools.data.sqlite.db import connect_sqlite
from server.services.factor_inputs.frozen_records import unique_frozen_factor_records
from tools.testers.configuration_schema import RESEARCH_CONFIGURATION_SCHEMA_VERSION

SCHEMA_VERSION = RESEARCH_CONFIGURATION_SCHEMA_VERSION
ROLES = {"workspace", "template"}


class ConfigurationRevisionConflict(RuntimeError):
    def __init__(self, current_revision: int, *, target: str = "workspace") -> None:
        super().__init__(f"configuration revision changed to {current_revision}")
        self.current_revision = current_revision
        self.target = target


def _dumps(value: Any) -> str:
    return orjson.dumps(value, option=orjson.OPT_SORT_KEYS).decode()


def _loads(value: str | None) -> Any:
    return orjson.loads(value) if value else None


def empty_payload(
    *,
    factors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "shared": {
            "factors": deepcopy(factors or []),
        },
        "analyses": {},
        "ui": {},
    }


def validate_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("configuration payload must be an object")
    if int(payload.get("schema_version") or 0) != SCHEMA_VERSION:
        raise ValueError(f"unsupported configuration schema: {payload.get('schema_version')!r}")
    shared = payload.get("shared")
    analyses = payload.get("analyses")
    ui = payload.get("ui")
    if not isinstance(shared, dict) or not isinstance(analyses, dict) or not isinstance(ui, dict):
        raise ValueError("configuration requires object shared, analyses, and ui sections")
    for kind, analysis in analyses.items():
        if not isinstance(analysis, dict):
            raise ValueError(f"analysis {kind!r} must be an object")
        legacy = sorted({"local_settings", "settings"}.intersection(analysis))
        if legacy:
            raise ValueError(
                f"analysis {kind!r} contains legacy settings fields: {legacy}"
            )
        execution = analysis.get("execution")
        if execution is not None and (
            not isinstance(execution, dict)
            or not isinstance(execution.get("settings"), dict)
        ):
            raise ValueError(f"analysis {kind!r} execution.settings must be an object")
    shared = deepcopy(shared)
    # Family catalogs belong to the factor-create overlay, not to a reusable
    # test configuration.  Loading an existing workspace opportunistically
    # retires the old duplicate projection on its next save.
    shared.pop("factor_families", None)
    payload = {**payload, "shared": shared}
    # A reusable configuration must retain the complete frozen dependency
    # graph.  The generic identity helper intentionally strips domain data,
    # including nested FactorParam records, which makes a later RunSpec view
    # fail closed when it validates the child reference.
    factors = unique_frozen_factor_records(shared.get("factors"))
    shared["factors"] = factors
    factor_aliases: set[str] = set()
    for factor in factors:
        alias = factor["alias"]
        if alias in factor_aliases:
            raise ValueError(f"factor alias must be unique: {alias}")
        factor_aliases.add(alias)
    external_artifacts = shared.get("external_factor_artifacts", [])
    if not isinstance(external_artifacts, list) or not all(
        isinstance(item, dict) for item in external_artifacts
    ):
        raise ValueError("shared.external_factor_artifacts must be an array of objects")
    for artifact in external_artifacts:
        if not str(artifact.get("manifest_path") or "").strip():
            raise ValueError("each external factor artifact requires manifest_path")
    from server.services.configuration_strategies import validate as validate_strategies

    validate_strategies(payload)
    screening = analyses.get("screening", {})
    if "strategy_bindings" in screening:
        from server.services.screening_strategy_templates import normalize_binding
        if not isinstance(screening["strategy_bindings"], list):
            raise ValueError("screening strategy_bindings must be an array")
        for binding in screening["strategy_bindings"]:
            normalize_binding(binding)
    return deepcopy(payload)


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_configurations (
            configuration_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            role TEXT NOT NULL,
            workspace_id TEXT,
            name TEXT NOT NULL DEFAULT '',
            schema_version INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            source_configuration_id TEXT,
            legacy_template_id TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            deleted_at REAL,
            CHECK (role IN ('workspace', 'template'))
        )
        """
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_research_config_workspace_active "
        "ON research_configurations(workspace_id) WHERE role='workspace' AND deleted_at IS NULL"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_research_config_owner_role "
        "ON research_configurations(owner, role, updated_at)"
    )


def ensure_schema() -> None:
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)


def delete_owner_configurations(owner: str) -> int:
    """Delete reusable and workspace configuration data for a removed account."""
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        cursor = conn.execute("DELETE FROM research_configurations WHERE owner=?", (owner,))
    return int(cursor.rowcount)


def rename_factor_family_alias(old_alias: str, new_alias: str) -> int:
    """Keep canonical configurations aligned after a custom family rename."""
    old_alias = str(old_alias or "").strip()
    new_alias = str(new_alias or "").strip()
    if not old_alias or not new_alias or old_alias == new_alias:
        return 0

    def replace(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: replace(item) for key, item in value.items()}
        if isinstance(value, list):
            return [replace(item) for item in value]
        return new_alias if value == old_alias else value

    touched = 0
    now = time.time()
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        rows = conn.execute(
            "SELECT configuration_id, payload_json FROM research_configurations WHERE deleted_at IS NULL"
        ).fetchall()
        for row in rows:
            payload = _loads(row["payload_json"]) or {}
            updated = replace(payload)
            if updated == payload:
                continue
            validate_payload(updated)
            conn.execute(
                "UPDATE research_configurations SET payload_json=?, revision=revision+1, updated_at=? "
                "WHERE configuration_id=?",
                (_dumps(updated), now, row["configuration_id"]),
            )
            touched += 1
    return touched


def _row_payload(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    payload = _loads(row["payload_json"]) or {}
    if (
        int(row["schema_version"] or 0) != SCHEMA_VERSION
        or int(payload.get("schema_version") or 0) != SCHEMA_VERSION
    ):
        raise RuntimeError(
            "editable configuration requires the explicit factor formula "
            "identity migration"
        )
    raw = orjson.dumps(payload, option=orjson.OPT_SORT_KEYS)
    from server.services.execution_plans import document
    return {
        "configuration_id": str(row["configuration_id"]),
        "owner": str(row["owner"]),
        "role": str(row["role"]),
        "workspace_id": str(row["workspace_id"] or ""),
        "name": str(row["name"] or ""),
        "schema_version": int(row["schema_version"]),
        "revision": int(row["revision"]),
        "payload": payload,
        "execution_plan": document(payload),
        "fingerprint": hashlib.sha256(raw).hexdigest(),
        "source_configuration_id": str(row["source_configuration_id"] or ""),
        "legacy_template_id": str(row["legacy_template_id"] or ""),
        "created_at": float(row["created_at"]),
        "updated_at": float(row["updated_at"]),
    }


def create_workspace_configuration(
    *, owner: str, workspace_id: str,
    factors: list[dict[str, Any]] | None = None,
    payload: dict | None = None,
) -> dict[str, Any]:
    value = validate_payload(payload or empty_payload(
        factors=factors,
    ))
    configuration_id = uuid.uuid4().hex
    now = time.time()
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        conn.execute(
            """
            INSERT INTO research_configurations (
                configuration_id, owner, role, workspace_id,
                schema_version, revision, payload_json, created_at, updated_at
            ) VALUES (?, ?, 'workspace', ?, ?, 1, ?, ?, ?)
            """,
            (
                configuration_id, owner, workspace_id,
                SCHEMA_VERSION, _dumps(value), now, now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM research_configurations WHERE configuration_id=?", (configuration_id,)
        ).fetchone()
    return _row_payload(row) or {}


def load_workspace_configuration(*, workspace_id: str, owner: str) -> dict[str, Any] | None:
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        row = conn.execute(
            """
            SELECT * FROM research_configurations
            WHERE workspace_id=? AND owner=? AND role='workspace' AND deleted_at IS NULL
            """,
            (workspace_id, owner),
        ).fetchone()
    return _row_payload(row)


def update_workspace_configuration(
    *, workspace_id: str, owner: str, expected_revision: int, payload: dict,
    source_configuration_id: str | None = None,
) -> dict[str, Any]:
    value = validate_payload(payload)
    now = time.time()
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT * FROM research_configurations
            WHERE workspace_id=? AND owner=? AND role='workspace' AND deleted_at IS NULL
            """,
            (workspace_id, owner),
        ).fetchone()
        if row is None:
            raise KeyError("workspace configuration not found")
        if int(row["revision"]) != int(expected_revision):
            raise ConfigurationRevisionConflict(int(row["revision"]))
        conn.execute(
            """
            UPDATE research_configurations
            SET schema_version=?, revision=revision+1,
                payload_json=?, source_configuration_id=?, updated_at=?
            WHERE configuration_id=?
            """,
            (
                SCHEMA_VERSION,
                _dumps(value),
                source_configuration_id,
                now,
                row["configuration_id"],
            ),
        )
        updated = conn.execute(
            "SELECT * FROM research_configurations WHERE configuration_id=?",
            (row["configuration_id"],),
        ).fetchone()
    return _row_payload(updated) or {}


def _require_revision(
    actual: int, expected: int | None, *, target: str = "workspace",
) -> None:
    if expected is not None and actual != expected:
        raise ConfigurationRevisionConflict(actual, target=target)


def save_template(
    *, workspace_id: str, owner: str, name: str, expected_source_revision: int | None = None,
) -> dict[str, Any]:
    from server.services.execution_plans import without_resolution

    source = load_workspace_configuration(workspace_id=workspace_id, owner=owner)
    if source is None:
        raise KeyError("workspace configuration not found")
    _require_revision(source["revision"], expected_source_revision)
    configuration_id = uuid.uuid4().hex
    now = time.time()
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        conn.execute(
            """
            INSERT INTO research_configurations (
                configuration_id, owner, role, name,
                schema_version, revision, payload_json, source_configuration_id,
                created_at, updated_at
            ) VALUES (?, ?, 'template', ?, ?, 1, ?, ?, ?, ?)
            """,
            (
                configuration_id, owner, name,
                SCHEMA_VERSION, _dumps(without_resolution(source["payload"])), source["configuration_id"], now, now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM research_configurations WHERE configuration_id=?", (configuration_id,)
        ).fetchone()
    return _row_payload(row) or {}


def list_templates(*, owner: str) -> list[dict[str, Any]]:
    clauses = ["owner=?", "role='template'", "deleted_at IS NULL"]
    args: list[Any] = [owner]
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        rows = conn.execute(
            f"SELECT * FROM research_configurations WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
            args,
        ).fetchall()
    return [_row_payload(row) or {} for row in rows]


def list_template_summaries(
    *, owner: str, page: int, page_size: int, query: str,
) -> dict[str, Any]:
    """Read a bounded owner-scoped page without decoding template payloads."""
    page_size = max(1, min(page_size, 100))
    args = [owner, query.strip()[:160]]
    where = "owner=? AND role='template' AND deleted_at IS NULL AND instr(lower(name), lower(?))>0"
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        conn.execute("BEGIN")
        total = conn.execute(f"SELECT count(*) FROM research_configurations WHERE {where}", args).fetchone()[0]
        page = max(1, min(page, (total + page_size - 1) // page_size))
        rows = conn.execute(
            f"""SELECT configuration_id, name, revision, updated_at, schema_version
            FROM research_configurations WHERE {where}
            ORDER BY updated_at DESC, configuration_id DESC LIMIT ? OFFSET ?""",
            [*args, page_size, (page - 1) * page_size],
        ).fetchall()
    return {
        "templates": [dict(row) for row in rows],
        "page": page, "page_size": page_size, "total": total,
    }


def load_template_into_workspace(
    *, configuration_id: str, workspace_id: str, owner: str, expected_revision: int,
    expected_template_revision: int | None = None,
) -> dict[str, Any]:
    from server.services.execution_plans import without_resolution

    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        row = conn.execute(
            """
            SELECT * FROM research_configurations
            WHERE configuration_id=? AND owner=? AND role='template' AND deleted_at IS NULL
            """,
            (configuration_id, owner),
        ).fetchone()
    template = _row_payload(row)
    if template is None:
        raise KeyError("template not found")
    _require_revision(template["revision"], expected_template_revision, target="template")
    return update_workspace_configuration(
        workspace_id=workspace_id,
        owner=owner,
        expected_revision=expected_revision,
        payload=without_resolution(template["payload"]),
        source_configuration_id=configuration_id,
    )


def overwrite_template_from_workspace(
    *, configuration_id: str, workspace_id: str, owner: str,
    expected_source_revision: int | None = None, expected_template_revision: int | None = None,
) -> dict[str, Any]:
    from server.services.execution_plans import without_resolution

    source = load_workspace_configuration(workspace_id=workspace_id, owner=owner)
    if source is None:
        raise KeyError("workspace configuration not found")
    _require_revision(source["revision"], expected_source_revision)
    now = time.time()
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        cursor = conn.execute(
            """
            UPDATE research_configurations
            SET schema_version=?, revision=revision+1, payload_json=?,
                source_configuration_id=?, updated_at=?
            WHERE configuration_id=? AND owner=? AND role='template' AND deleted_at IS NULL
                  AND (? IS NULL OR revision=?)
            """,
            (
                SCHEMA_VERSION, _dumps(without_resolution(source["payload"])), source["configuration_id"],
                now, configuration_id, owner, expected_template_revision, expected_template_revision,
            ),
        )
        if cursor.rowcount != 1:
            _check_template_revision(conn, configuration_id, owner, expected_template_revision)
            raise KeyError("template not found")
        row = conn.execute(
            "SELECT * FROM research_configurations WHERE configuration_id=?",
            (configuration_id,),
        ).fetchone()
    return _row_payload(row) or {}


def _check_template_revision(
    conn: sqlite3.Connection, configuration_id: str, owner: str, expected: int | None,
) -> None:
    row = conn.execute(
        "SELECT revision FROM research_configurations WHERE configuration_id=? AND owner=? "
        "AND role='template' AND deleted_at IS NULL",
        (configuration_id, owner),
    ).fetchone()
    if row is not None:
        _require_revision(row["revision"], expected, target="template")


def delete_template(
    *, configuration_id: str, owner: str, expected_template_revision: int | None = None,
) -> bool:
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
        cursor = conn.execute(
            """
            UPDATE research_configurations SET deleted_at=?, updated_at=?
            WHERE configuration_id=? AND owner=? AND role='template' AND deleted_at IS NULL
                  AND (? IS NULL OR revision=?)
            """,
            (time.time(), time.time(), configuration_id, owner, expected_template_revision, expected_template_revision),
        )
        if cursor.rowcount == 1:
            return True
        _check_template_revision(conn, configuration_id, owner, expected_template_revision)
        return False
