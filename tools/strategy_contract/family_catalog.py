"""TradeResearch-owned public strategy families.

A strategy family is a reusable public rule template.  A strategy binds a
family to frozen parameters, factor-role bindings and a product scope.  The
Nautilus bridge is an execution adapter only; it must consume a frozen
strategy plan and must not define or interpret the family catalog itself.
"""

from __future__ import annotations

PUBLIC_STRATEGY_FAMILIES = (
    {
        "family_id": "threshold",
        "name": "因子阈值策略家族",
        "description": "按绝对阈值或截面分位进出场，支持多空方向与因子角色。",
        "parameters": (
            "threshold_mode", "entry_threshold", "exit_threshold",
            "quantile_entry", "quantile_exit", "side_mode",
            "quantity_rounding_policy", "margin_target_ratio",
        ),
    },
    {
        "family_id": "cross_sectional_group",
        "name": "因子分组第N组策略家族",
        "description": "按因子横截面排序分组，交易指定第 N 组。",
        "parameters": (
            "split_count", "group_index", "screen_rule", "screen_lower", "screen_upper",
            "position_policy", "rebalance_trigger", "allocation_policy",
            "sizing_transform", "volatility_lookback", "volatility_warmup",
            "quantity_rounding_policy", "margin_target_ratio",
        ),
    },
)


def list_public_strategy_families() -> list[dict]:
    return [dict(item, parameters=list(item["parameters"]))
            for item in PUBLIC_STRATEGY_FAMILIES]


def strategy_family(family_id: str) -> dict | None:
    return next((dict(item, parameters=list(item["parameters"]))
                 for item in PUBLIC_STRATEGY_FAMILIES
                 if item["family_id"] == family_id), None)
