"""Canonical value contracts for built-in strategy parameters.

Strategy values are authored on strategy definitions and consumed by runtime
engines. This module keeps their defaults and accepted values independent of
the retired backtest settings registry.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


ALLOCATION_POLICY = "allocation_policy"
REBALANCE_TRIGGER = "rebalance_trigger"
POSITION_POLICY = "position_policy"
EXECUTION_TIMING = "execution_timing"
EXECUTION_PRICE_BASIS = "execution_price_basis"
EXECUTION_DELAY_BARS = "execution_delay_bars"

STRATEGY_PARAMETER_DEFAULTS: dict[str, Any] = {
    "allocation_policy": "equal_notional",
    "rebalance_trigger": "on_factor_signal",
    "position_policy": "rebalance_to_target",
    "execution_timing": "next_bar",
    "execution_price_basis": "open",
    "execution_delay_bars": 1,
    "sizing_transform": "proportional",
    "volatility_lookback": 20,
    "volatility_warmup": "equal_notional",
    "screen_rule": "disabled",
    "screen_lower": 0.0,
    "screen_upper": 0.0,
    "side_mode": "long_short",
    "quantity_rounding_policy": "floor_to_lot",
}

STRATEGY_PARAMETER_OPTIONS: dict[str, tuple[str, ...]] = {
    "allocation_policy": (
        "equal_notional", "inverse_volatility", "equal_margin", "factor_sizing",
    ),
    "rebalance_trigger": ("on_factor_signal", "membership_change"),
    "position_policy": (
        "rebalance_to_target", "buy_and_hold",
        "incremental_buy_and_hold_fixed_leverage",
    ),
    "execution_timing": ("next_bar",),
    "execution_price_basis": ("open",),
    "sizing_transform": ("proportional", "inverse"),
    "volatility_warmup": ("equal_notional", "error"),
    "screen_rule": ("disabled", "gte", "lte", "between"),
    "side_mode": ("long_short", "long_only", "short_only"),
    "quantity_rounding_policy": ("floor_to_lot", "nearest_lot"),
}


def registered_option_values(key: str) -> frozenset[str]:
    return frozenset(STRATEGY_PARAMETER_OPTIONS.get(key, ()))


def registered_default_value(key: str) -> Any:
    try:
        return STRATEGY_PARAMETER_DEFAULTS[key]
    except KeyError as exc:
        raise ValueError(f"missing default for strategy parameter: {key}") from exc


def strategy_value(config: Mapping[str, Any], key: str) -> str:
    value = str(config[key] if key in config else registered_default_value(key))
    allowed = registered_option_values(key)
    if allowed and value not in allowed:
        raise ValueError(f"unsupported {key}: {value}")
    return value


def required_strategy_value(config: Mapping[str, Any], key: str) -> str:
    if key not in config:
        raise ValueError(f"missing registered strategy setting: {key}")
    return strategy_value(config, key)


def validate_resolved_strategy_settings(config: Mapping[str, Any]) -> None:
    if "rebalance_mode" in config:
        raise ValueError(
            "rebalance_mode is obsolete; use rebalance_trigger and position_policy"
        )
    required_strategy_value(config, "rebalance_trigger")
    required_strategy_value(config, "position_policy")
    strategy_value(config, "allocation_policy")
    strategy_value(config, "execution_timing")
    strategy_value(config, "execution_price_basis")
    strategy_value(config, "quantity_rounding_policy")

