"""Edit the versioned factor strategy bindings consumed by Nautilus."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from tools.cli.identities.factor import require_factor_reference


def strategy_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    backtest = (payload.get("analyses") or {}).get("backtest") or {}
    return list(backtest.get("factor_strategy_bindings") or [])


def configure_strategy(
    payload: dict[str, Any], templates: list[dict[str, Any]], strategy_id: str,
    *, bindings: dict[str, str], clear_roles: tuple[str, ...] = (),
    settings: dict[str, Any], template_ref: str = "", product_group_ref: str = "",
) -> tuple[dict[str, Any], dict[str, Any]]:
    result = deepcopy(payload)
    backtest = result.setdefault("analyses", {}).setdefault("backtest", {})
    rows = backtest.setdefault("factor_strategy_bindings", [])
    binding = next((item for item in rows if item["strategy_id"] == strategy_id), None)
    if binding is None:
        if not template_ref or not product_group_ref:
            raise ValueError("new strategy requires --template and --product-group")
        if any(
            item.get("target_strategy_id") == strategy_id
            for item in backtest.get("strategy_bindings") or ()
        ):
            raise ValueError(f"strategy ID already belongs to a library strategy: {strategy_id}")
        template = next((item for item in templates if item["template_ref"] == template_ref), None)
        if template is None:
            raise ValueError(f"unknown factor strategy template: {template_ref}")
        binding = {
            "binding_id": f"tr-strategy-binding:{strategy_id}", "strategy_id": strategy_id,
            "template_ref": template_ref, "revision_ref": template["revision_ref"],
            "product_group_ref": product_group_ref, "factor_bindings": {}, "parameters": {},
        }
        rows.append(binding)
    elif template_ref and template_ref != binding["template_ref"]:
        raise ValueError("use a new strategy ID to choose another template")

    if product_group_ref:
        binding["product_group_ref"] = product_group_ref
    factors = {item.get("ref") for item in (result.get("shared") or {}).get("factors") or ()}
    current = binding.setdefault("factor_bindings", {})
    for role in clear_roles:
        current.pop(role, None)
    for role, ref in bindings.items():
        if ref not in factors:
            raise ValueError(f"{role} factor is not frozen in this workspace: {ref}")
        current[role] = ref
    if "signal" not in current:
        raise ValueError("strategy requires an explicit signal factor role")

    parameters = binding.setdefault("parameters", {})
    parameters.update({name: value for name, value in settings.items() if value is not None})
    # Latest template metadata is applicable only to the revision it describes.
    # The Manager validates historical revisions when it freezes the RunSpec.
    template = next((item for item in templates if item["revision_ref"] == binding["revision_ref"]), None)
    if template is not None:
        _validate_intent(template, current, parameters)
    return result, binding


def _validate_intent(template: dict, bindings: dict, parameters: dict) -> None:
    defaults = {item["key"]: item.get("default") for item in template["parameters"]}
    unknown = parameters.keys() - defaults.keys()
    if unknown:
        raise ValueError(f"unknown strategy parameters: {', '.join(sorted(unknown))}")
    effective = {**defaults, **parameters}
    roles = {item["key"]: item for item in template["factor_roles"]}
    if unknown := bindings.keys() - roles.keys():
        raise ValueError(f"incompatible strategy roles: {', '.join(sorted(unknown))}")
    for name, role in roles.items():
        condition = role.get("required_when") or role.get("visible_when")
        required = bool(role.get("required"))
        if condition:
            required = all(effective.get(key) in values for key, values in condition.items())
            if not required and name in bindings:
                raise ValueError(f"{name} factor role is disabled by the strategy parameters")
        if required and name not in bindings:
            raise ValueError(f"strategy requires factor role: {name}")


def parse_bindings(values: tuple[str, ...]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for raw in values:
        role, separator, ref = raw.partition("=")
        role = role.strip()
        if not separator or not role or role in parsed:
            raise ValueError("--role must bind each ROLE=FACTOR_REF once")
        parsed[role] = require_factor_reference(ref.strip())
    return parsed
