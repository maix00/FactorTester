"""Immutable research runs created from canonical configurations."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import sqlite3
import threading
import time
import uuid
from typing import Any

import orjson

import settings as Settings
from server.services.research_run_schema import (
    ensure_schema as ensure_research_run_schema,
)
from server.services.research_run_identity import (
    NAUTILUS_RUN_SPEC_VERSION,
    RUN_SPEC_VERSION,
    hash_run_spec,
    run_spec_version_for_configuration,
)
from server.services.research_sample_exposure import (
    validate_sample_use_exposure,
)
from server.services.research_sample_use import normalize_sample_use
from server.services.research_run_inputs import (
    derive_sample_identity_or_none,
    persisted_sample_identity,
)
from server.services.research_run_report_binding import (
    normalize_report_binding,
)
from server.services.research_report_presentations import (
    run_spec_presentation,
)
from server.services.research_run_projections import (
    project_job_evidence,
    project_run,
)
from tools.data.sqlite.db import connect_sqlite


_SCHEMA_READY_PATHS: set[str] = set()
_SCHEMA_LOCK = threading.Lock()


def _ensure_schema(conn) -> None:
    ensure_research_run_schema(conn)


def _connect() -> sqlite3.Connection:
    path = str(Path(Settings.CACHE_DB_PATH))
    conn = connect_sqlite(Settings.CACHE_DB_PATH)
    if path not in _SCHEMA_READY_PATHS:
        with _SCHEMA_LOCK:
            if path not in _SCHEMA_READY_PATHS:
                try:
                    _ensure_schema(conn)
                except Exception:
                    conn.close()
                    raise
                _SCHEMA_READY_PATHS.add(path)
    return conn


def ensure_schema() -> None:
    with _connect():
        pass


def create_run(
    *, owner: str, workspace_id: str, configuration_id: str,
    configuration_revision: int, run_spec: dict[str, Any],
    sample_use: dict[str, Any] | None = None,
    report_binding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    run_spec_version = int(run_spec.get("run_spec_version") or 0)
    configuration = run_spec.get("configuration")
    analyses = run_spec.get("analyses")
    if not isinstance(configuration, dict) or run_spec_version not in {
        RUN_SPEC_VERSION, NAUTILUS_RUN_SPEC_VERSION,
    }:
        raise ValueError("unsupported run_spec_version")
    if not isinstance(analyses, list) or not all(
        isinstance(kind, str) for kind in analyses
    ):
        raise ValueError("RunSpec analyses must be an array of names")
    if run_spec_version != run_spec_version_for_configuration(
        configuration, analyses,
    ):
        raise ValueError("run_spec_version does not match execution backend")
    if run_spec_version == RUN_SPEC_VERSION and "backtest" in analyses:
        raise ValueError("legacy backtest RunSpec v4 is read-only")
    if run_spec_version == NAUTILUS_RUN_SPEC_VERSION:
        from server.services.nautilus_bridge.version import (
            NAUTILUS_BACKTEST_CONTRACT_VERSION,
            NAUTILUS_BRIDGE_CONTRACT_VERSION,
        )
        configured_analyses = configuration.get("analyses")
        backtest = (
            configured_analyses.get("backtest")
            if isinstance(configured_analyses, dict) else None
        )
        execution = backtest.get("execution") if isinstance(backtest, dict) else None
        if (
            "backtest" not in analyses
            or not isinstance(execution, dict)
            or execution.get("contract_version") != NAUTILUS_BACKTEST_CONTRACT_VERSION
        ):
            raise ValueError("NautilusTrader RunSpec requires backtest contract version 4")
        from server.services.nautilus_bridge.config import (
            NATIVE_BAR_REPLAY_CAPABILITIES,
            UnsupportedExecutionConfig,
            compile_frozen_execution_plan,
        )

        settings = execution.get("settings")
        if not isinstance(settings, dict) or "instrument_ids" in settings:
            raise ValueError(
                "NautilusTrader RunSpec requires compact frozen product-scope references"
            )
        scopes = settings.get("product_scope_refs")
        if not isinstance(scopes, list) or not scopes or any(
            not isinstance(scope, str) or not scope.strip() for scope in scopes
        ):
            raise ValueError("NautilusTrader RunSpec requires frozen product_scope_refs")
        nautilus_contract = execution.get("nautilus_contract")
        if (
            not isinstance(nautilus_contract, dict)
            or nautilus_contract.get("contract_version")
            != NAUTILUS_BRIDGE_CONTRACT_VERSION
        ):
            raise ValueError(
                "NautilusTrader RunSpec requires the current frozen execution contract"
            )
        blockers = nautilus_contract.get("blockers")
        if not isinstance(blockers, list) or blockers:
            first = blockers[0] if isinstance(blockers, list) and blockers else {}
            reason = first.get("reason") if isinstance(first, dict) else None
            raise ValueError(
                "NautilusTrader RunSpec has unresolved execution settings"
                + (f": {reason}" if reason else "")
            )
        canonical = nautilus_contract.get("settings")
        source_adapter = nautilus_contract.get("source_adapter")
        if (
            not isinstance(canonical, dict)
            or not isinstance(source_adapter, dict)
            or source_adapter.get("feed_kind") != "bar"
        ):
            raise ValueError("NautilusTrader RunSpec requires a frozen Bar source adapter")
        try:
            compile_frozen_execution_plan(
                canonical, feed_kind="bar",
                adapter_capabilities=NATIVE_BAR_REPLAY_CAPABILITIES,
            )
        except UnsupportedExecutionConfig as exc:
            raise ValueError(f"invalid NautilusTrader execution contract: {exc}") from exc
    run_id = uuid.uuid4().hex
    # Persist the schema's insertion order for human inspection.  The hash
    # function canonicalizes a temporary encoding independently and must not
    # rewrite the displayed/downloaded RunSpec.
    raw = orjson.dumps(run_spec)
    run_spec_hash = hash_run_spec(run_spec)
    sample_identity = derive_sample_identity_or_none(run_spec)
    persisted_sample_use = normalize_sample_use(
        sample_use,
        run_spec_hash=run_spec_hash,
        sample_identity=sample_identity,
    )
    persisted_sample = persisted_sample_identity(
        sample_identity=sample_identity,
    )
    created_at = time.time()
    with _connect() as conn:
        # The overlap check and immutable Run insert form one atomic decision,
        # including when this Run omitted the optional sample-use contract.
        conn.execute("BEGIN IMMEDIATE")
        validate_sample_use_exposure(
            conn,
            owner=owner,
            run_spec_hash=run_spec_hash,
            sample_identity=sample_identity,
            sample_use=persisted_sample_use,
        )
        persisted_report_binding = normalize_report_binding(
            report_binding,
        )
        conn.execute(
            """
            INSERT INTO research_runs (
                run_id, owner, workspace_id, configuration_id,
                configuration_revision, kind, run_spec_version,
                run_spec_hash, run_spec_json, trial_plan_id, trial_plan_hash,
                trial_plan_schema_version, trial_plan_version,
                trial_role, trial_stage, comparison_id,
                sample_ref, sample_hash,
                sample_identity_hash, sample_start, sample_end,
                sample_universe_hash, sample_universe_members_json,
                sample_design_context_hash,
                sample_identity_assurance,
                sample_use_json, sample_use_hash,
                report_binding_json,
                created_at
            ) VALUES (
                ?, ?, ?, ?, ?, 'factor_research',
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                run_id, owner, workspace_id, configuration_id,
                int(configuration_revision), run_spec_version,
                run_spec_hash, raw.decode(),
                "", "", 0, 0, "", "", "", "", "",
                persisted_sample["sample_identity_hash"],
                persisted_sample["sample_start"],
                persisted_sample["sample_end"],
                persisted_sample["sample_universe_hash"],
                persisted_sample["sample_universe_members_json"],
                persisted_sample["sample_design_context_hash"],
                persisted_sample["sample_identity_assurance"],
                orjson.dumps(
                    persisted_sample_use or {},
                    option=orjson.OPT_SORT_KEYS,
                ).decode(),
                str((persisted_sample_use or {}).get("sample_use_hash") or ""),
                orjson.dumps(
                    persisted_report_binding or {},
                    option=orjson.OPT_SORT_KEYS,
                ).decode(),
                created_at,
            ),
        )
    value = {
        "run_id": run_id,
        "owner": owner,
        "workspace_id": workspace_id,
        "configuration_id": configuration_id,
        "configuration_revision": int(configuration_revision),
        "kind": "factor_research",
        "run_spec_version": run_spec_version,
        "run_spec_hash": run_spec_hash,
        "run_spec": deepcopy(run_spec),
        "report_binding": deepcopy(persisted_report_binding),
        "sample_use": deepcopy(persisted_sample_use),
        **persisted_sample,
        "created_at": created_at,
    }
    return value


def load_run(*, run_id: str, owner: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM research_runs WHERE run_id=? AND owner=?", (run_id, owner)
        ).fetchone()
    if row is None:
        return None
    return project_run(row)


def normalise_run_spec_hash(run_spec_hash: str) -> str:
    digest = str(run_spec_hash).removeprefix("sha256:")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError("RunSpec hash must be 64 lowercase hexadecimal characters")
    return digest


def load_run_spec(
    *, run_spec_hash: str, owner: str,
) -> dict[str, Any] | None:
    """Return one owner-scoped immutable RunSpec by its content hash."""
    digest = normalise_run_spec_hash(run_spec_hash)
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT * FROM research_runs
            WHERE run_spec_hash=? AND owner=?
            ORDER BY created_at, run_id
            LIMIT 1
            """,
            (digest, owner),
        ).fetchone()
    if row is None:
        return None
    run = project_run(row)
    if hash_run_spec(run["run_spec"]) != digest:
        raise ValueError("stored RunSpec content does not match its hash")
    presentation = run_spec_presentation(
        run["run_spec"],
        run_spec_hash=digest,
        run_id=str(run["run_id"]),
        sample_identity={
            "sample_start": run.get("sample_start"),
            "sample_end": run.get("sample_end"),
            "sample_hash": run.get("sample_hash"),
        },
    )
    return {
        "run_spec_hash": digest,
        "run_spec_version": int(run["run_spec_version"]),
        "run_spec": deepcopy(run["run_spec"]),
        "configuration_id": str(run["configuration_id"]),
        "configuration_revision": int(run["configuration_revision"]),
        "alias_zh": str(presentation["alias_zh"]),
        "summary_zh": str(presentation["summary_zh"]),
        "complete_parameters_json": str(
            presentation["complete_parameters_json"]
        ),
    }


def load_job_trial_binding(
    *,
    job_id: str,
    owner: str,
) -> dict[str, Any] | None:
    """Project a JobAttempt's immutable binding from its owning ResearchRun."""
    projection = load_job_evidence_projection(job_id=job_id, owner=owner)
    return (
        dict(projection["trial_binding"])
        if projection is not None
        else None
    )


def load_job_evidence_projection(
    *,
    job_id: str,
    owner: str,
) -> dict[str, Any] | None:
    """Load one JobAttempt's trial binding and immutable evidence identity."""
    with _connect() as conn:
        return project_job_evidence(conn, job_id=job_id, owner=owner)
