"""Offline database conversion for research workspaces, runs, and templates."""

from __future__ import annotations

import json
import time
import uuid
from copy import deepcopy
from typing import Any

import settings as Settings
from server.services.research_configurations import (
    SCHEMA_VERSION,
    _dumps,
    _ensure_schema,
    _loads,
    validate_payload,
)
from tools.data.sqlite.db import connect_sqlite

from .payloads import (
    _repair_registered_backtest_settings,
    legacy_snapshot_to_payload,
    migrate_execution_settings_payload,
)


def migrate_legacy_templates(*, apply: bool = False) -> dict[str, Any]:
    """Convert old account template rows into canonical template configurations."""
    report: dict[str, Any] = {
        "scanned": 0,
        "scanned_by_kind": {},
        "migrated": 0,
        "skipped": 0,
        "retired_legacy_components": {},
        "canonical_templates_repaired": 0,
        "errors": [],
    }
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        if apply:
            _ensure_schema(conn)
        templates_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='account_templates'"
        ).fetchone() is not None
        collections_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='account_template_collections'"
        ).fetchone() is not None
        canonical_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_configurations'"
        ).fetchone() is not None
        if canonical_exists:
            migrated_rows = conn.execute(
                """
                SELECT configuration_id, payload_json FROM research_configurations
                WHERE role='template' AND legacy_template_id IS NOT NULL AND deleted_at IS NULL
                """
            ).fetchall()
            for migrated in migrated_rows:
                repaired, changed = _repair_registered_backtest_settings(
                    _loads(migrated["payload_json"]) or {}
                )
                if not changed:
                    continue
                report["canonical_templates_repaired"] += 1
                if apply:
                    conn.execute(
                        """
                        UPDATE research_configurations
                        SET payload_json=?, revision=revision+1, updated_at=?
                        WHERE configuration_id=?
                        """,
                        (_dumps(repaired), time.time(), migrated["configuration_id"]),
                    )
        if not templates_exists and not collections_exists:
            report["applied"] = bool(apply)
            return report
        rows: list[dict[str, Any]] = []
        if templates_exists:
            rows.extend(dict(row) for row in conn.execute(
                "SELECT * FROM account_templates ORDER BY username, scope_key, sort_order"
            ).fetchall())
        if collections_exists:
            collection_rows = conn.execute(
                "SELECT * FROM account_template_collections ORDER BY username, scope_key"
            ).fetchall()
            for collection in collection_rows:
                value = json.loads(collection["payload_json"])
                items = value.get("templates", []) if isinstance(value, dict) else value
                for sort_order, item in enumerate(items if isinstance(items, list) else []):
                    if not isinstance(item, dict):
                        continue
                    rows.append({
                        "username": collection["username"],
                        "kind": collection["kind"],
                        "scope_key": collection["scope_key"],
                        "ff_alias": collection["ff_alias"],
                        "template_id": str(item.get("id") or f"__index__:{sort_order}"),
                        "sort_order": sort_order,
                        "name": str(item.get("name") or ""),
                        "payload_json": json.dumps(item, ensure_ascii=False),
                    })
        for row in rows:
            kind = str(row["kind"])
            report["scanned_by_kind"][kind] = report["scanned_by_kind"].get(kind, 0) + 1
        report["retired_legacy_components"] = {
            kind: count
            for kind, count in report["scanned_by_kind"].items()
            if kind != "global"
        }
        report["scanned"] = sum(report["scanned_by_kind"].values())
        for row in (item for item in rows if item["kind"] == "global"):
            try:
                legacy = json.loads(row["payload_json"])
                from server.modules.products.product_group_store import (
                    load_product_groups,
                )
                from server.modules.templates.backend_settings_migration import (
                    migrate_snapshot_backend_settings,
                )
                from server.modules.templates.snapshot_product_groups import (
                    refresh_template_product_group_paths,
                )

                snapshot = deepcopy(legacy.get("snapshot") or {})
                snapshot, _ = migrate_snapshot_backend_settings(
                    snapshot, load_product_groups(str(row["username"])),
                )
                wrapped = refresh_template_product_group_paths(
                    {"snapshot": snapshot}, load_product_groups(str(row["username"])),
                )
                legacy_id = f"{row['scope_key']}:{row['template_id']}"
                already = None
                if canonical_exists:
                    already = conn.execute(
                        "SELECT 1 FROM research_configurations WHERE owner=? AND legacy_template_id=?",
                        (row["username"], legacy_id),
                    ).fetchone()
                if already is not None:
                    report["skipped"] += 1
                    continue
                payload = legacy_snapshot_to_payload(
                    wrapped.get("snapshot") or {},
                    factor_family_alias=str(row["scope_key"] or legacy.get("ff_alias") or ""),
                    owner=str(row["username"]),
                )
                validate_payload(payload)
                if apply:
                    now = time.time()
                    conn.execute(
                        """
                        INSERT INTO research_configurations (
                            configuration_id, owner, role, name,
                            schema_version, revision, payload_json, legacy_template_id,
                            created_at, updated_at
                        ) VALUES (?, ?, 'template', ?, ?, 1, ?, ?, ?, ?)
                        """,
                        (
                            uuid.uuid4().hex, row["username"], str(row["name"] or ""),
                            SCHEMA_VERSION, _dumps(payload), legacy_id, now, now,
                        ),
                    )
                report["migrated"] += 1
            except Exception as exc:
                report["errors"].append({
                    "username": str(row["username"]),
                            "template_id": str(row["template_id"]),
                            "scope_key": str(row["scope_key"]),
                    "error": str(exc),
                })
        if apply and not report["errors"]:
            conn.execute("DROP TABLE IF EXISTS account_templates")
            conn.execute("DROP TABLE IF EXISTS account_template_collections")
    report["applied"] = bool(apply)
    return report


def migrate_legacy_workspaces_and_runs(*, apply: bool = False) -> dict[str, Any]:
    """Collapse historical draft revisions and adapt pre-configuration runs."""
    report: dict[str, Any] = {
        "legacy_workspace_schema": False,
        "workspaces_scanned": 0,
        "workspace_configurations_created": 0,
        "configuration_schema_upgrades": 0,
        "legacy_run_schema": False,
        "runs_scanned": 0,
        "errors": [],
        "applied": bool(apply),
    }
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        if apply:
            _ensure_schema(conn)
        canonical_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_configurations'"
        ).fetchone() is not None
        if canonical_exists:
            configuration_rows = conn.execute(
                "SELECT configuration_id, schema_version, payload_json "
                "FROM research_configurations WHERE deleted_at IS NULL"
            ).fetchall()
            for configuration_row in configuration_rows:
                if int(configuration_row["schema_version"] or 0) >= SCHEMA_VERSION:
                    continue
                try:
                    migrated_payload = migrate_execution_settings_payload(
                        _loads(configuration_row["payload_json"]) or {}
                    )
                    report["configuration_schema_upgrades"] += 1
                    if apply:
                        conn.execute(
                            "UPDATE research_configurations SET schema_version=?, "
                            "payload_json=?, revision=revision+1, updated_at=? "
                            "WHERE configuration_id=?",
                            (
                                SCHEMA_VERSION,
                                _dumps(migrated_payload),
                                time.time(),
                                configuration_row["configuration_id"],
                            ),
                        )
                except Exception as exc:
                    report["errors"].append({
                        "configuration_id": str(configuration_row["configuration_id"]),
                        "error": str(exc),
                    })
        workspace_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_workspaces'"
        ).fetchone()
        if workspace_exists is not None:
            columns = {
                str(row["name"])
                for row in conn.execute("PRAGMA table_info(research_workspaces)").fetchall()
            }
            legacy_workspace = "current_revision" in columns or "factor_family_alias" in columns
            report["legacy_workspace_schema"] = legacy_workspace
            rows = conn.execute("SELECT * FROM research_workspaces").fetchall()
            report["workspaces_scanned"] = len(rows)
            if legacy_workspace:
                revisions_exist = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_workspace_revisions'"
                ).fetchone() is not None
                for row in rows:
                    workspace_id = str(row["workspace_id"])
                    existing = None
                    if canonical_exists:
                        existing = conn.execute(
                            "SELECT 1 FROM research_configurations WHERE workspace_id=? AND role='workspace'",
                            (workspace_id,),
                        ).fetchone()
                    if existing is not None:
                        continue
                    try:
                        draft = {}
                        if revisions_exist:
                            revision_row = conn.execute(
                                """
                                SELECT draft_json FROM research_workspace_revisions
                                WHERE workspace_id=? AND revision=?
                                """,
                                (workspace_id, int(row["current_revision"])),
                            ).fetchone()
                            if revision_row is not None:
                                draft = _loads(revision_row["draft_json"]) or {}
                        elif "draft_json" in columns:
                            draft = _loads(row["draft_json"]) or {}
                        try:
                            payload = validate_payload(draft)
                        except ValueError:
                            family = str(row["factor_family_alias"] or "") if "factor_family_alias" in columns else ""
                            payload = legacy_snapshot_to_payload(
                                draft,
                                factor_family_alias=family,
                                owner=str(row["owner"]),
                            )
                        if apply:
                            now = time.time()
                            conn.execute(
                                """
                                INSERT INTO research_configurations (
                                    configuration_id, owner, role, workspace_id,
                                    schema_version, revision, payload_json, created_at, updated_at
                                ) VALUES (?, ?, 'workspace', ?, ?, 1, ?, ?, ?)
                                """,
                                (
                                    uuid.uuid4().hex, row["owner"], workspace_id,
                                    SCHEMA_VERSION, _dumps(payload), now, now,
                                ),
                            )
                        report["workspace_configurations_created"] += 1
                    except Exception as exc:
                        report["errors"].append({"workspace_id": workspace_id, "error": str(exc)})
                if apply and not report["errors"]:
                    conn.execute("ALTER TABLE research_workspaces RENAME TO research_workspaces_legacy")
                    conn.execute(
                        """
                        CREATE TABLE research_workspaces (
                            workspace_id TEXT PRIMARY KEY,
                            owner TEXT NOT NULL,
                            kind TEXT NOT NULL,
                            title TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL,
                            deleted_at REAL
                        )
                        """
                    )
                    conn.execute(
                        """
                        INSERT INTO research_workspaces (
                            workspace_id, owner, kind, title, created_at, updated_at, deleted_at
                        )
                        SELECT workspace_id, owner, 'factor_research', title,
                               created_at, updated_at, deleted_at
                        FROM research_workspaces_legacy
                        """
                    )
                    conn.execute("DROP TABLE research_workspaces_legacy")
                    if revisions_exist:
                        conn.execute("DROP TABLE research_workspace_revisions")

        run_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_runs'"
        ).fetchone()
        if run_exists is not None:
            run_columns = {
                str(row["name"])
                for row in conn.execute("PRAGMA table_info(research_runs)").fetchall()
            }
            legacy_runs = "configuration_id" not in run_columns
            report["legacy_run_schema"] = legacy_runs
            run_rows = conn.execute("SELECT * FROM research_runs").fetchall()
            report["runs_scanned"] = len(run_rows)
            if legacy_runs and apply and not report["errors"]:
                conn.execute("ALTER TABLE research_runs RENAME TO research_runs_legacy")
                conn.execute(
                    """
                    CREATE TABLE research_runs (
                        run_id TEXT PRIMARY KEY,
                        owner TEXT NOT NULL,
                        workspace_id TEXT NOT NULL,
                        configuration_id TEXT NOT NULL,
                        configuration_revision INTEGER NOT NULL,
                        kind TEXT NOT NULL,
                        run_spec_version INTEGER NOT NULL,
                        run_spec_hash TEXT NOT NULL,
                        run_spec_json TEXT NOT NULL,
                        trial_plan_id TEXT NOT NULL DEFAULT '',
                        trial_plan_hash TEXT NOT NULL DEFAULT '',
                        trial_plan_version INTEGER NOT NULL DEFAULT 0,
                        trial_role TEXT NOT NULL DEFAULT '',
                        trial_stage TEXT NOT NULL DEFAULT '',
                        comparison_id TEXT NOT NULL DEFAULT '',
                        created_at REAL NOT NULL
                    )
                    """
                )
                for row in run_rows:
                    config = conn.execute(
                        """
                        SELECT configuration_id, revision FROM research_configurations
                        WHERE workspace_id=? AND role='workspace' AND deleted_at IS NULL
                        """,
                        (row["workspace_id"],),
                    ).fetchone()
                    if config is None:
                        report["errors"].append({"run_id": str(row["run_id"]), "error": "workspace configuration missing"})
                        continue
                    conn.execute(
                        """
                        INSERT INTO research_runs (
                            run_id, owner, workspace_id, configuration_id,
                            configuration_revision, kind,
                            run_spec_version, run_spec_hash, run_spec_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            row["run_id"], row["owner"], row["workspace_id"],
                            config["configuration_id"], int(config["revision"]),
                            "factor_research", row["run_spec_version"],
                            row["run_spec_hash"], row["run_spec_json"], row["created_at"],
                        ),
                    )
                if report["errors"]:
                    raise RuntimeError("run migration failed: " + str(report["errors"]))
                conn.execute("DROP TABLE research_runs_legacy")
    return report
