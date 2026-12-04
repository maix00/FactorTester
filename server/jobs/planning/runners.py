"""Importable worker runners that derive compact plans from frozen job specs."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any


def plan_job(payload: dict[str, Any], sink: Any, cancel_event: Any) -> None:
    """Validate a frozen job spec and emit a bounded execution plan."""
    spec = payload.get("job_spec")
    if not isinstance(spec, dict):
        raise ValueError("job_spec must be an object")
    if cancel_event.is_set():
        sink.emit_error("planning cancelled", cancelled=True)
        return
    runner_path = str(payload.get("runner_path") or "").strip()
    if not runner_path:
        raise ValueError("runner_path is required")
    if payload.get("kind") == "screening":
        from server.services.screening_strategy_runs import build_execution_plan
        sink.emit_plan({"success": True, "plan": build_execution_plan(spec), "notices": [], "requires_confirmation": False})
        return
    from server.services.factor_inputs.resolver import (
        frozen_factor_param_scope,
    )
    from server.services.factor_registry import transient_factor_source_scope

    owner = str(spec.get("_owner") or payload.get("_owner") or "").strip()
    resolver = nullcontext()
    if owner:
        run_spec = spec.get("run_spec") or spec
        frozen_factors = (run_spec.get("configuration") or {}).get(
            "shared", {},
        ).get("factors") or spec.get("factors") or []
        resolver = frozen_factor_param_scope(owner, frozen_factors)
    from server.jobs.planning.research_execution import build_execution_plan

    with resolver, transient_factor_source_scope(
        str(payload.get("transient_factor_source_scope_id") or ""),
        owner=owner,
    ):
        kind = str(payload.get("kind") or "")
        plan = build_execution_plan(kind, spec)
        if kind == "ic":
            from server.jobs.planning.ic_roll_sources import freeze_ic_roll_sources

            plan["ic_roll_sources"] = freeze_ic_roll_sources(spec)
    sink.emit_plan({
        "success": True,
        "plan": plan,
        "notices": list(plan.get("notices") or []),
        "requires_confirmation": bool(plan.get("requires_confirmation")),
    })
