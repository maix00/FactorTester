"""Project strategy identities and scopes without loading strategy source code."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def execution_groups(backtest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return authored group rows plus bindings with no matching group row."""
    groups = backtest.get("groups") or []
    if not isinstance(groups, list) or not all(isinstance(group, dict) for group in groups):
        raise ValueError("Nautilus RunSpec backtest groups must be a list of objects")
    result = [dict(group) for group in groups]
    by_id = {str(group.get("id") or "").strip(): group for group in result}
    bindings = backtest.get("factor_strategy_bindings") or []
    if not isinstance(bindings, list):
        raise ValueError("factor strategy bindings must be a list")
    for binding in bindings:
        if not isinstance(binding, dict):
            raise ValueError("factor strategy binding must be an object")
        strategy_id = str(binding.get("strategy_id") or "").strip()
        scope_ref = str(binding.get("product_group_ref") or "").strip()
        if not strategy_id or not scope_ref:
            raise ValueError("strategy requires identity and product group")
        group = by_id.get(strategy_id)
        if group is not None:
            prior = str(
                group.get("product_path_selection_id")
                or group.get("product_scope_ref")
                or group.get("product_group_ref")
                or ""
            ).strip()
            if prior != scope_ref:
                raise ValueError("strategy has conflicting product groups")
            group["product_path_selection_id"] = scope_ref
            continue
        group = {"id": strategy_id, "product_path_selection_id": scope_ref}
        result.append(group)
        by_id[strategy_id] = group
    return result
