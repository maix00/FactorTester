"""Versioned public factor-strategy templates for NautilusTrader Runs.

Templates are executable contracts, not user-authored source files. Their
definitions live in TradeResearch while their events, orders, and positions are
owned by NautilusTrader.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any


_THRESHOLD_V3 = {
    "template_ref": "nautilus-factor-strategy:threshold",
    "revision_ref": "nautilus-factor-strategy-revision:threshold:3",
    "family_revision_ref": "nautilus-strategy-family-revision:factor-threshold:3",
    "version": 3,
    "kind": "threshold",
    "name": "因子阈值买卖策略",
    "description": "按绝对阈值或截面分位进出场；中间区域保持现有目标。",
    "factor_roles": [
        {"key": "signal", "label": "信号因子", "required": True},
        {"key": "entry", "label": "入场因子", "required": False},
        {"key": "exit", "label": "退出因子", "required": False},
    ],
    "parameters": [
        {"key": "threshold_mode", "label": "阈值模式", "type": "enum",
         "values": ["absolute", "cross_section_quantile"], "default": "absolute"},
        {"key": "entry_threshold", "label": "入场阈值（绝对值）", "type": "number", "minimum": 0, "default": 1,
         "visible_when": {"threshold_mode": ["absolute"]}},
        {"key": "exit_threshold", "label": "退出阈值（绝对值）", "type": "number", "minimum": 0, "default": 0,
         "visible_when": {"threshold_mode": ["absolute"]}},
        {"key": "quantile_entry", "label": "入场分位", "type": "number", "minimum": 0, "maximum": 1, "step": 0.01, "default": 0.8,
         "visible_when": {"threshold_mode": ["cross_section_quantile"]}},
        {"key": "quantile_exit", "label": "退出分位", "type": "number", "minimum": 0, "maximum": 1, "step": 0.01, "default": 0.6,
         "visible_when": {"threshold_mode": ["cross_section_quantile"]}},
        {"key": "side_mode", "label": "方向", "type": "enum", "values": ["long_short", "long_only", "short_only"], "default": "long_short"},
        {"key": "quantity_rounding_policy", "label": "下单数量取整", "type": "enum",
         "values": ["floor_to_lot", "nearest_lot"], "default": "floor_to_lot"},
    ],
    "execution": "nautilus_strategy",
    "batch_optimization": "相同信号因子只发布一次事件时间因子值；各阈值策略在同一发布结果上生成目标。",
}

_TEMPLATES_V4: tuple[dict[str, Any], ...] = (
    {
        "template_ref": "nautilus-factor-strategy:cross-sectional-group",
        "revision_ref": "nautilus-factor-strategy-revision:cross-sectional-group:4",
        "family_revision_ref": "nautilus-strategy-family-revision:factor-cross-sectional-group:4",
        "version": 4,
        "kind": "cross_sectional_group",
        "name": "因子横截面分组第 N 组",
        "description": "可先按筛选因子确定候选产品，再按信号因子排序分组。",
        "factor_roles": [
            {"key": "signal", "label": "分组因子", "required": True},
            {"key": "ranking", "label": "排序因子", "required": False},
            {"key": "screen", "label": "筛选因子", "required": False,
             "visible_when": {"screen_rule": ["gte", "lte", "between"]},
             "required_when": {"screen_rule": ["gte", "lte", "between"]}},
            {"key": "sizing", "label": "权重因子", "required": False,
             "visible_when": {"allocation_policy": ["factor_sizing"]},
             "required_when": {"allocation_policy": ["factor_sizing"]}},
        ],
        "parameters": [
            {"key": "split_count", "label": "分组数", "type": "integer", "minimum": 2, "maximum": 100, "default": 5},
            {"key": "group_index", "label": "第 N 组", "type": "integer", "minimum": 1, "maximum_from": "split_count", "default": 1},
            {"key": "screen_rule", "label": "筛选规则", "type": "enum", "values": ["disabled", "gte", "lte", "between"], "default": "disabled"},
            {"key": "screen_lower", "label": "筛选下限", "type": "number", "default": 0,
             "visible_when": {"screen_rule": ["gte", "between"]}},
            {"key": "screen_upper", "label": "筛选上限", "type": "number", "default": 0,
             "visible_when": {"screen_rule": ["lte", "between"]}},
            {"key": "position_policy", "label": "持仓政策", "type": "enum",
             "values": ["rebalance_to_target", "buy_and_hold", "incremental_buy_and_hold_fixed_leverage"],
             "default": "rebalance_to_target"},
            {"key": "rebalance_trigger", "label": "调仓触发", "type": "enum",
             "values": ["on_factor_signal", "membership_change"], "default": "on_factor_signal"},
            {"key": "allocation_policy", "label": "目标分配", "type": "enum",
             "values": ["equal_notional", "inverse_volatility", "equal_margin", "factor_sizing"],
             "default": "equal_notional"},
            {"key": "sizing_transform", "label": "权重变换", "type": "enum",
             "values": ["proportional", "inverse"], "default": "proportional",
             "visible_when": {"allocation_policy": ["factor_sizing"]}},
            {"key": "volatility_lookback", "label": "波动窗口", "type": "integer", "minimum": 2,
             "default": 20, "visible_when": {"allocation_policy": ["inverse_volatility"]}},
            {"key": "volatility_warmup", "label": "波动预热", "type": "enum",
             "values": ["equal_notional", "error"], "default": "equal_notional",
             "visible_when": {"allocation_policy": ["inverse_volatility"]}},
            {"key": "quantity_rounding_policy", "label": "下单数量取整", "type": "enum",
             "values": ["floor_to_lot", "nearest_lot"], "default": "floor_to_lot"},
        ],
        "execution": "nautilus_strategy",
        "batch_optimization": "同一因子、产品范围、时点和分组数只计算一次因子横截面排序；结果分发给各组策略。",
    },
    {
        **_THRESHOLD_V3,
        "revision_ref": "nautilus-factor-strategy-revision:threshold:4",
        "family_revision_ref": "nautilus-strategy-family-revision:factor-threshold:4",
        "version": 4,
        "description": "按固定阈值或截面分位进出场。固定退出阈值可为负，多空分别使用镜像阈值。",
        "parameters": [
            {key: value for key, value in spec.items() if key != "minimum"} | {"label": "退出阈值（多头）"}
            if spec["key"] == "exit_threshold" else spec
            for spec in _THRESHOLD_V3["parameters"]
        ],
    },
)
_TEMPLATES = tuple({
    **template,
    "revision_ref": template["revision_ref"].removesuffix(":4") + ":5",
    "family_revision_ref": template["family_revision_ref"].removesuffix(":4") + ":5",
    "version": 5,
    "parameters": [*template["parameters"], {
        "key": "margin_target_ratio", "label": "目标保证金占比（0 为停用）", "type": "number",
        "default": 0, "minimum": 0, "exclusiveMaximum": 1,
    }],
} for template in _TEMPLATES_V4)
_BY_REF = {item["template_ref"]: item for item in _TEMPLATES}
_HISTORICAL_TEMPLATES: tuple[dict[str, Any], ...] = (
    *_TEMPLATES_V4,
    _THRESHOLD_V3,
    {
        "template_ref": "nautilus-factor-strategy:threshold",
        "revision_ref": "nautilus-factor-strategy-revision:threshold:2",
        "family_revision_ref": "nautilus-strategy-family-revision:factor-threshold:2",
        "version": 2,
        "kind": "threshold",
        "name": "因子阈值买卖策略",
        "description": "因子达到入场阈值时建立方向仓位，回到退出阈值时退出；中间区域保持现有目标。",
        "factor_roles": [{"key": "signal", "label": "信号因子", "required": True}],
        "parameters": [
            {"key": "entry_threshold", "label": "入场阈值（绝对值）", "type": "number", "minimum": 0, "default": 1},
            {"key": "exit_threshold", "label": "退出阈值（绝对值）", "type": "number", "minimum": 0, "default": 0},
            {"key": "side_mode", "label": "方向", "type": "enum", "values": ["long_short", "long_only", "short_only"], "default": "long_short"},
            {"key": "quantity_rounding_policy", "label": "下单数量取整", "type": "enum",
             "values": ["floor_to_lot", "nearest_lot"], "default": "floor_to_lot"},
        ],
        "execution": "nautilus_strategy",
    },
    {
        "template_ref": "nautilus-factor-strategy:cross-sectional-group",
        "revision_ref": "nautilus-factor-strategy-revision:cross-sectional-group:3",
        "family_revision_ref": "nautilus-strategy-family-revision:factor-cross-sectional-group:3",
        "version": 3,
        "kind": "cross_sectional_group",
        "name": "因子横截面分组第 N 组",
        "description": "可先按筛选因子确定候选产品，再按信号因子排序分组。",
        "factor_roles": [
            {"key": "signal", "label": "分组因子", "required": True},
            {"key": "ranking", "label": "排序因子", "required": False},
            {"key": "screen", "label": "筛选因子", "required": False,
             "visible_when": {"screen_rule": ["gte", "lte", "between"]},
             "required_when": {"screen_rule": ["gte", "lte", "between"]}},
            {"key": "sizing", "label": "权重因子", "required": False,
             "visible_when": {"allocation_policy": ["factor_sizing"]},
             "required_when": {"allocation_policy": ["factor_sizing"]}},
        ],
        "parameters": [
            {"key": "split_count", "label": "分组数", "type": "integer", "minimum": 2, "maximum": 100, "default": 5},
            {"key": "group_index", "label": "第 N 组", "type": "integer", "minimum": 1, "maximum_from": "split_count", "default": 1},
            {"key": "screen_rule", "label": "筛选规则", "type": "enum", "values": ["disabled", "gte", "lte", "between"], "default": "disabled"},
            {"key": "screen_lower", "label": "筛选下限", "type": "number", "default": 0,
             "visible_when": {"screen_rule": ["gte", "between"]}},
            {"key": "screen_upper", "label": "筛选上限", "type": "number", "default": 0,
             "visible_when": {"screen_rule": ["lte", "between"]}},
            {"key": "position_policy", "label": "持仓政策", "type": "enum",
             "values": ["rebalance_to_target", "buy_and_hold", "incremental_buy_and_hold_fixed_leverage"],
             "default": "rebalance_to_target"},
            {"key": "rebalance_trigger", "label": "调仓触发", "type": "enum",
             "values": ["on_factor_signal", "membership_change"], "default": "on_factor_signal"},
            {"key": "allocation_policy", "label": "目标分配", "type": "enum",
             "values": ["equal_notional", "inverse_volatility", "equal_margin", "factor_sizing"],
             "default": "equal_notional"},
            {"key": "sizing_transform", "label": "权重变换", "type": "enum",
             "values": ["proportional", "inverse"], "default": "proportional",
             "visible_when": {"allocation_policy": ["factor_sizing"]}},
            {"key": "volatility_lookback", "label": "波动窗口", "type": "integer", "minimum": 2,
             "default": 20, "visible_when": {"allocation_policy": ["inverse_volatility"]}},
            {"key": "volatility_warmup", "label": "波动预热", "type": "enum",
             "values": ["equal_notional", "error"], "default": "equal_notional",
             "visible_when": {"allocation_policy": ["inverse_volatility"]}},
        ],
        "execution": "nautilus_strategy",
    },
    {
        "template_ref": "nautilus-factor-strategy:cross-sectional-group",
        "revision_ref": "nautilus-factor-strategy-revision:cross-sectional-group:2",
        "family_revision_ref": "nautilus-strategy-family-revision:factor-cross-sectional-group:2",
        "version": 2,
        "kind": "cross_sectional_group",
        "name": "因子横截面分组第 N 组",
        "description": "可先按筛选因子确定候选产品，再按信号因子排序分组。",
        "factor_roles": [
            {"key": "signal", "label": "分组因子", "required": True},
            {"key": "screen", "label": "筛选因子", "required": False,
             "visible_when": {"screen_rule": ["gte", "lte", "between"]},
             "required_when": {"screen_rule": ["gte", "lte", "between"]}},
        ],
        "parameters": [
            {"key": "split_count", "label": "分组数", "type": "integer", "minimum": 2, "maximum": 100, "default": 5},
            {"key": "group_index", "label": "第 N 组", "type": "integer", "minimum": 1, "maximum_from": "split_count", "default": 1},
            {"key": "screen_rule", "label": "筛选规则", "type": "enum", "values": ["disabled", "gte", "lte", "between"], "default": "disabled"},
            {"key": "screen_lower", "label": "筛选下限", "type": "number", "default": 0,
             "visible_when": {"screen_rule": ["gte", "between"]}},
            {"key": "screen_upper", "label": "筛选上限", "type": "number", "default": 0,
             "visible_when": {"screen_rule": ["lte", "between"]}},
        ],
        "execution": "nautilus_strategy",
    },
    {
        "template_ref": "nautilus-factor-strategy:cross-sectional-group",
        "revision_ref": "nautilus-factor-strategy-revision:cross-sectional-group:1",
        "family_revision_ref": "nautilus-strategy-family-revision:factor-cross-sectional-group:1",
        "version": 1,
        "kind": "cross_sectional_group",
        "factor_roles": [{"key": "signal", "label": "分组因子", "required": True}],
        "parameters": [
            {"key": "split_count", "label": "分组数", "type": "integer", "minimum": 2, "maximum": 100, "default": 5},
            {"key": "group_index", "label": "第 N 组", "type": "integer", "minimum": 1, "maximum_from": "split_count", "default": 1},
        ],
    },
    {
        "template_ref": "nautilus-factor-strategy:threshold",
        "revision_ref": "nautilus-factor-strategy-revision:threshold:1",
        "family_revision_ref": "nautilus-strategy-family-revision:factor-threshold:1",
        "version": 1,
        "kind": "threshold",
        "name": "因子阈值买卖策略",
        "description": "因子达到入场阈值时建立方向仓位，回到退出阈值时退出；中间区域保持现有目标。",
        "factor_roles": [{"key": "signal", "label": "信号因子", "required": True}],
        "parameters": [
            {"key": "entry_threshold", "label": "入场阈值（绝对值）", "type": "number", "minimum": 0, "default": 1},
            {"key": "exit_threshold", "label": "退出阈值（绝对值）", "type": "number", "minimum": 0, "default": 0},
            {"key": "side_mode", "label": "方向", "type": "enum", "values": ["long_short", "long_only", "short_only"], "default": "long_short"},
        ],
        "execution": "nautilus_strategy",
    },
)
_BY_REVISION = {
    item["revision_ref"]: item for item in (*_TEMPLATES, *_HISTORICAL_TEMPLATES)
}
_FACTOR_REF = re.compile(r"^factor:v2:[A-Za-z0-9_-]{43}$")
_ROLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

_FAMILY_DEFINITIONS: dict[str, dict[str, Any]] = {
    "cross_sectional_group": {
        "family_ref": "nautilus-strategy-family:factor-cross-sectional-group",
        "family_revision_ref": "nautilus-strategy-family-revision:factor-cross-sectional-group:5",
        "name": "因子横截面分组",
        "description": "按因子横截面排序形成可独立回测的分组策略。",
    },
    "threshold": {
        "family_ref": "nautilus-strategy-family:factor-threshold",
        "family_revision_ref": "nautilus-strategy-family-revision:factor-threshold:5",
        "name": "因子阈值交易",
        "description": "使用因子阈值生成进出场目标。",
    },
}


def _configuration_schema(template: Mapping[str, Any]) -> dict[str, Any]:
    """Build the one typed form contract shared by catalog and validation."""
    factor_fields = [
        {
            "key": str(role["key"]),
            "label": str(role["label"]),
            "type": "factor_ref",
            "required": bool(role.get("required", False)),
            "section": "因子",
            **({"visible_when": dict(role["visible_when"])} if role.get("visible_when") else {}),
            **({"required_when": dict(role["required_when"])} if role.get("required_when") else {}),
        }
        for role in template["factor_roles"]
    ]
    product_fields = [{
        "key": "product_group_ref",
        "label": "产品组",
        "type": "product_group_ref",
        "required": True,
        "section": "产品范围",
    }]
    parameter_fields = [
        {**dict(spec), "required": True, "section": "参数"}
        for spec in template["parameters"]
    ]
    return {
        "schema_ref": f"{template['template_ref']}:configuration-schema:{template['version']}",
        "version": int(template["version"]),
        "fields": [*factor_fields, *product_fields, *parameter_fields],
    }


def _family_catalog() -> list[dict[str, Any]]:
    families = []
    for kind, definition in _FAMILY_DEFINITIONS.items():
        members = [item for item in _TEMPLATES if item["kind"] == kind]
        if not members:
            continue
        families.append({
            **definition,
            "object_kind": "strategy_family",
            "library_scope": "public",
            "read_only": True,
            "strategy_refs": [item["template_ref"] for item in members],
            "configuration_schema": _configuration_schema(members[0]),
        })
    return families


def _public_strategy(template: Mapping[str, Any]) -> dict[str, Any]:
    family = _FAMILY_DEFINITIONS[template["kind"]]
    return {
        **template,
        "object_kind": "strategy",
        "strategy_ref": template["template_ref"],
        "strategy_revision_ref": template["revision_ref"],
        "family_ref": family["family_ref"],
        "family_revision_ref": template.get("family_revision_ref", family["family_revision_ref"]),
        "configuration_schema": _configuration_schema(template),
        "library_scope": "public",
        "library_kind": "factor_strategy_template",
        "read_only": True,
    }


def factor_strategy_template(template_ref: str, revision_ref: str | None = None) -> dict[str, Any] | None:
    """Project one exact revision using the same definition as the RunSpec compiler."""
    template = _BY_REF.get(template_ref) if revision_ref is None else _BY_REVISION.get(revision_ref)
    if template is None or template["template_ref"] != template_ref:
        return None
    return _public_strategy(template)


def factor_strategy_catalog() -> dict[str, Any]:
    """Return versioned public families and their strategies without reading user data."""
    return {
        "success": True,
        "scope": "public",
        "families": _family_catalog(),
        "items": [_public_strategy(template) for template in _TEMPLATES],
    }


def normalize_factor_bindings(value: object, *, field: str = "factor_bindings") -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must map role names to frozen factor:v2 refs")
    result: dict[str, str] = {}
    for raw_role, raw_ref in value.items():
        role = str(raw_role or "").strip()
        ref = str(raw_ref or "").strip()
        if not _ROLE.fullmatch(role):
            raise ValueError(f"{field} contains an invalid factor role: {role!r}")
        if not _FACTOR_REF.fullmatch(ref):
            raise ValueError(f"{field}.{role} must be an immutable factor:v2 reference")
        if role in result:
            raise ValueError(f"{field} contains a duplicate role: {role}")
        result[role] = ref
    if not result:
        raise ValueError(f"{field} must bind at least one factor")
    return dict(sorted(result.items()))


def normalize_factor_strategy_binding(
    raw: object,
    *,
    available_factor_refs: set[str] | None = None,
) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError("factor strategy binding must be an object")
    template_ref = str(raw.get("template_ref") or "").strip()
    template = _BY_REF.get(template_ref)
    if template is None:
        raise ValueError(f"unknown public factor strategy template: {template_ref}")
    revision_ref = str(raw.get("revision_ref") or "").strip()
    revision_template = _BY_REVISION.get(revision_ref)
    if revision_template is None or revision_template["template_ref"] != template_ref:
        raise ValueError("public factor strategy revision is missing or unsupported")
    template = revision_template
    strategy_id = str(raw.get("strategy_id") or raw.get("target_strategy_id") or "").strip()
    binding_id = str(raw.get("binding_id") or "").strip()
    if not strategy_id or len(strategy_id) > 256 or any(ord(c) < 32 or ord(c) == 127 for c in strategy_id):
        raise ValueError("factor strategy requires a bounded strategy_id")
    if not binding_id or len(binding_id) > 256 or any(ord(c) < 32 or ord(c) == 127 for c in binding_id):
        raise ValueError("factor strategy requires a bounded binding_id")
    factor_bindings = normalize_factor_bindings(raw.get("factor_bindings"))
    allowed_roles = {str(item["key"]) for item in template["factor_roles"]}
    unknown_roles = set(factor_bindings) - allowed_roles
    if unknown_roles:
        raise ValueError(
            "factor strategy contains unsupported factor roles: "
            + ", ".join(sorted(unknown_roles))
        )
    required_roles = {
        str(item["key"]) for item in template["factor_roles"] if item.get("required")
    }
    if not required_roles.issubset(factor_bindings):
        raise ValueError("factor strategy is missing required factor roles: " + ", ".join(sorted(required_roles - set(factor_bindings))))
    if available_factor_refs is not None:
        missing = set(factor_bindings.values()) - set(available_factor_refs)
        if missing:
            raise ValueError("factor strategy references factors not frozen in this configuration: " + ", ".join(sorted(missing)))
    parameters = raw.get("parameters") or {}
    if not isinstance(parameters, Mapping):
        raise ValueError("factor strategy parameters must be an object")
    normalized_parameters = _normalize_parameters(template, parameters)
    for role in template["factor_roles"]:
        role_key = str(role["key"])
        condition = role.get("required_when") or role.get("visible_when")
        if not condition:
            continue
        enabled = all(
            normalized_parameters.get(key) in allowed
            for key, allowed in condition.items()
        )
        if enabled != (role_key in factor_bindings):
            label = " and ".join(
                f"{key}={','.join(map(str, allowed))}"
                for key, allowed in condition.items()
            )
            raise ValueError(
                f"{role_key} factor role must be bound exactly when {label}"
            )
    product_group_ref = str(raw.get("product_group_ref") or "").strip()
    if not product_group_ref or len(product_group_ref) > 512:
        raise ValueError("product_group_ref must identify one selected product group")
    return {
        "strategy_id": strategy_id,
        "binding_id": binding_id,
        "strategy_kind": "factor_template",
        "template_kind": template["kind"],
        "template_ref": template_ref,
        "revision_ref": revision_ref,
        "template_version": template["version"],
        "strategy_ref": template_ref,
        "strategy_revision_ref": revision_ref,
        "family_ref": _FAMILY_DEFINITIONS[template["kind"]]["family_ref"],
        "family_revision_ref": template.get(
            "family_revision_ref",
            _FAMILY_DEFINITIONS[template["kind"]]["family_revision_ref"],
        ),
        "configuration_schema_ref": _configuration_schema(template)["schema_ref"],
        "product_group_ref": product_group_ref,
        "factor_bindings": factor_bindings,
        "parameters": normalized_parameters,
        "requirements": {},
    }


def normalize_factor_template_plan(raw: object) -> dict[str, Any]:
    """Validate the source-free form stored in a canonical RunSpec plan."""
    if not isinstance(raw, Mapping):
        raise ValueError("factor strategy plan must be an object")
    source = raw.get("source")
    if source != "factor-template":
        raise ValueError("public factor strategy plan must use the factor-template source")
    value = normalize_factor_strategy_binding(raw)
    return {
        **value,
        "source": "factor-template",
        "source_kind": "factor_template",
        "source_name": value["template_ref"],
        "strategy_origin": "public_factor_strategy",
    }


def compile_factor_strategy_bindings(
    configuration: dict[str, Any],
) -> list[dict[str, Any]]:
    payload = configuration.get("payload") if isinstance(configuration.get("payload"), dict) else configuration
    if not isinstance(payload, dict):
        raise ValueError("strategy configuration must be an object")
    shared = payload.get("shared") or {}
    analyses = payload.get("analyses") or {}
    backtest = analyses.get("backtest") or {}
    if not isinstance(shared, dict) or not isinstance(backtest, dict):
        raise ValueError("factor strategy requires shared and backtest configuration objects")
    raw_factors = shared.get("factors") or []
    if not isinstance(raw_factors, list):
        raise ValueError("shared.factors must be an array of frozen factor records")
    available: set[str] = set()
    for item in raw_factors:
        if not isinstance(item, Mapping):
            raise ValueError("shared.factors contains a non-object record")
        ref = str(item.get("ref") or "").strip()
        if not _FACTOR_REF.fullmatch(ref):
            raise ValueError("all factors referenced by a strategy must be frozen factor:v2 records")
        available.add(ref)
    bindings = backtest.get("factor_strategy_bindings") or []
    if not isinstance(bindings, list):
        raise ValueError("analyses.backtest.factor_strategy_bindings must be an array")
    result: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw in bindings:
        item = normalize_factor_strategy_binding(raw, available_factor_refs=available)
        if item["strategy_id"] in seen_ids:
            raise ValueError(f"duplicate strategy_id: {item['strategy_id']}")
        seen_ids.add(item["strategy_id"])
        result.append({"source": "factor-template", **item})
    return result


def _normalize_parameters(template: Mapping[str, Any], raw: Mapping[str, Any]) -> dict[str, Any]:
    specs = {str(item["key"]): item for item in template["parameters"]}
    unknown = set(raw) - set(specs)
    if unknown:
        raise ValueError("unknown factor strategy parameter: " + ", ".join(sorted(map(str, unknown))))
    result: dict[str, Any] = {}
    for key, spec in specs.items():
        if key not in raw:
            if "default" not in spec:
                raise ValueError(f"factor strategy parameter is required: {key}")
            value = spec["default"]
        else:
            value = raw[key]
        kind = spec["type"]
        if kind == "integer":
            if isinstance(value, bool):
                raise ValueError(f"{key} must be an integer")
            try:
                number = int(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"{key} must be an integer") from exc
            if str(value).strip() not in {str(number), f"{number}.0"}:
                raise ValueError(f"{key} must be an integer")
            if number < int(spec["minimum"]):
                raise ValueError(f"{key} must be at least {spec['minimum']}")
            maximum = int(result.get(spec.get("maximum_from") or "", spec.get("maximum", 2**31 - 1)))
            if number > maximum:
                raise ValueError(f"{key} must be no greater than {maximum}")
            result[key] = number
        elif kind == "number":
            if isinstance(value, bool):
                raise ValueError(f"{key} must be a finite number")
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"{key} must be a finite number") from exc
            if not math.isfinite(number) or number < float(spec.get("minimum", -math.inf)):
                raise ValueError(f"{key} must be a finite number at or above {spec.get('minimum', '-infinity')}")
            if number > float(spec.get("maximum", math.inf)):
                raise ValueError(f"{key} must be no greater than {spec['maximum']}")
            if number >= float(spec.get("exclusiveMaximum", math.inf)):
                raise ValueError(f"{key} must be less than {spec['exclusiveMaximum']}")
            result[key] = number
        elif kind == "enum":
            selected = str(value or "")
            if selected not in spec["values"]:
                raise ValueError(f"{key} is not an allowed value")
            result[key] = selected
        elif kind == "boolean":
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be a boolean")
            result[key] = value
    if template["kind"] == "threshold":
        if result.get("threshold_mode", "absolute") == "absolute" and result["exit_threshold"] > result["entry_threshold"]:
            raise ValueError("exit_threshold must not exceed entry_threshold")
        if result.get("threshold_mode") == "cross_section_quantile" and result["quantile_exit"] > result["quantile_entry"]:
            raise ValueError("quantile_exit must not exceed quantile_entry")
    if template["kind"] == "cross_sectional_group" and result["group_index"] > result["split_count"]:
        raise ValueError("group_index must not exceed split_count")
    if template["kind"] == "cross_sectional_group":
        if (
            result.get("rebalance_trigger") == "membership_change"
            and result.get("allocation_policy") != "equal_notional"
        ):
            raise ValueError("membership_change requires equal_notional allocation")
    return result


__all__ = [
    "compile_factor_strategy_bindings",
    "factor_strategy_catalog",
    "normalize_factor_bindings",
    "normalize_factor_strategy_binding",
    "normalize_factor_template_plan",
]
