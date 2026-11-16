"""Translate authored factor strategy families into native execution plans."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from server.services.nautilus_bridge.strategy_families import validate_factor_roles


def freeze_strategy_families(specs: list, shared: dict) -> list[dict]:
    if not isinstance(specs, list):
        raise ValueError("strategy_specs must be an array")
    factors = shared.get("factors") or ()
    factors_by_ref = {
        str(item["ref"]): str(item.get("alias") or "")
        for item in factors if isinstance(item, Mapping) and item.get("ref")
    }
    refs_by_alias = defaultdict(set)
    for ref, alias in factors_by_ref.items():
        if alias:
            refs_by_alias[alias].add(ref)
    result = []
    used_ids = set()
    for spec in specs:
        if not isinstance(spec, Mapping):
            raise ValueError("strategy specification must be an object")
        identity = str(spec.get("strategy_id") or spec.get("id") or "").strip()
        if not identity or identity in used_ids:
            raise ValueError("duplicate or missing strategy family id")
        used_ids.add(identity)
        result.append({
            "strategy_id": identity,
            **_freeze_family(spec, factors_by_ref, refs_by_alias),
        })
    return result


def _freeze_family(
    spec: Mapping[str, Any], factors_by_ref: dict[str, str], refs_by_alias: dict[str, set[str]],
) -> dict[str, Any]:
    kind = str(spec.get("template_kind") or spec.get("strategy_kind") or spec.get("source_name") or "").strip()
    parameters = spec.get("parameters") if isinstance(spec.get("parameters"), dict) else {}
    if kind == "threshold":
        family = {
            "threshold_mode": parameters.get("threshold_mode", "absolute"),
            "entry_threshold": parameters.get("entry_threshold", parameters.get("entry", 0)),
            "exit_threshold": parameters.get("exit_threshold", parameters.get("exit", 0)),
            "quantile_entry": parameters.get("quantile_entry", 0.8),
            "quantile_exit": parameters.get("quantile_exit", 0.6),
            "side_mode": parameters.get("side_mode", "long_short"),
            "quantity_rounding_policy": parameters.get("quantity_rounding_policy", "floor_to_lot"),
        }
    elif kind in {"cross_sectional_group", "group_quantile"}:
        family = {
            "split_count": parameters.get("split_count", 0),
            "group_index": parameters.get("group_index", 0),
            "screen_rule": parameters.get("screen_rule", "disabled"),
            "screen_lower": parameters.get("screen_lower", 0.0),
            "screen_upper": parameters.get("screen_upper", 0.0),
            "position_policy": parameters.get("position_policy", "rebalance_to_target"),
            "rebalance_trigger": parameters.get("rebalance_trigger", "on_factor_signal"),
            "allocation_policy": parameters.get("allocation_policy", "equal_notional"),
            "sizing_transform": parameters.get("sizing_transform", "proportional"),
            "volatility_lookback": parameters.get("volatility_lookback", 20),
            "volatility_warmup": parameters.get("volatility_warmup", "equal_notional"),
            "quantity_rounding_policy": parameters.get("quantity_rounding_policy", "floor_to_lot"),
        }
        kind = "cross_sectional_group"
    else:
        raise ValueError(f"strategy has no supported native factor family execution: {kind}")
    roles = spec.get("factor_roles")
    if roles is None and spec.get("factor_bindings") is not None:
        bindings = spec["factor_bindings"]
        if not isinstance(bindings, Mapping):
            raise ValueError("strategy factor_bindings must be an object")
        roles = {role: {"ref": ref} for role, ref in bindings.items()}
    if roles is None:
        data = spec.get("data") or {}
        alias = str(data.get("factor") or "").strip()
        refs = refs_by_alias.get(alias, ())
        if len(refs) != 1:
            raise ValueError("legacy strategy factor must name exactly one frozen factor")
        role = spec.get("factor_role") or "signal"
        roles = {"signal" if role == "factor" else role: {"ref": next(iter(refs))}}
    validate_factor_roles(kind, roles)
    roles = {role: _freeze_factor(binding, factors_by_ref) for role, binding in roles.items()}
    return {
        "kind": kind,
        "family_id": kind,
        "parameters": family,
        "factor_roles": roles,
        "products": list((spec.get("data") or {}).get("products") or ()),
    }


def _freeze_factor(binding: Any, factors_by_ref: dict[str, str]) -> dict[str, str]:
    ref = binding.get("ref") if isinstance(binding, Mapping) else None
    if not isinstance(ref, str) or ref not in factors_by_ref or not ref.startswith("factor:v2:"):
        raise ValueError("strategy factor role must reference a frozen factor:v2 in this RunSpec")
    return {"ref": ref, "alias": factors_by_ref[ref]}
