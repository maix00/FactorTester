"""Resolve frozen strategy references into grouped research settings."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

def strategy_plan_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    value = payload.get("strategy_plan")
    if value is None:
        value = payload.get("strategy_specs")
    return [item for item in (value or []) if isinstance(item, dict)]


def strategy_aliases_for_plan(plan: list[dict[str, Any]], available_aliases: list[str]) -> dict[int, str]:
    available = set(map(str, available_aliases))
    assigned: dict[int, str] = {}
    used: set[str] = set()
    for index, spec in enumerate(plan):
        identity = str(spec.get("strategy_id") or "").strip()
        if not identity:
            source_name = str(spec.get("source_name") or spec.get("source") or "")
            identity = PurePosixPath(source_name.split(":", 1)[-1]).stem
            if identity not in available and len(plan) == 1 and len(available) == 1:
                identity = next(iter(available))
        if identity not in available:
            raise ValueError(f"strategy {identity!r} is not declared by the group run")
        if identity in used:
            raise ValueError(f"multiple strategy specs target {identity!r}")
        used.add(identity)
        assigned[index] = identity
    return assigned


def apply_custom_strategy_overrides(
    settings_by_alias: dict[str, dict[str, Any]],
    plan: list[dict[str, Any]],
    aliases: dict[int, str],
    *,
    overrides: dict[str, Any] | None = None,
    product_mask: list[str] | tuple[str, ...] | None = None,
) -> dict[str, dict[str, Any]]:
    """Apply the nested custom-strategy scope without widening other strategies."""
    normalized_overrides = dict(overrides or {})
    normalized_products = tuple(
        dict.fromkeys(str(value).strip() for value in (product_mask or ()) if str(value).strip())
    )
    for index, spec in enumerate(plan):
        if str(spec.get("strategy_kind") or "custom") != "custom":
            continue
        alias = aliases[index]
        resolved = settings_by_alias[alias]
        resolved.update(normalized_overrides)
        if normalized_products:
            resolved["product_mask_names"] = normalized_products
    return settings_by_alias
