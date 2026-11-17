"""Frozen strategy-family configuration. Decisions execute only in Rust."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math

from tools.strategies.parameter_contract import (
    STRATEGY_PARAMETER_DEFAULTS,
    STRATEGY_PARAMETER_OPTIONS,
)


_FACTOR_ROLES = {
    "cross_sectional_group": frozenset({"signal", "ranking", "screen", "sizing"}),
    "threshold": frozenset({"signal", "entry", "exit"}),
}


def margin_target_ratio(value: object) -> float | None:
    """Normalize an optional strategy-side initial margin target."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("margin_target_ratio must be in [0, 1)")
    try:
        ratio = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("margin_target_ratio must be in [0, 1)") from exc
    if not 0 <= ratio < 1:
        raise ValueError("margin_target_ratio must be in [0, 1)")
    return ratio or None


def validate_factor_roles(kind: str, roles: object) -> None:
    if not isinstance(roles, Mapping) or "signal" not in roles:
        raise ValueError("strategy family requires an explicit signal factor role")
    unknown = roles.keys() - _FACTOR_ROLES[kind]
    if unknown:
        raise ValueError("strategy family has unconsumed factor roles: " + ", ".join(sorted(map(str, unknown))))


@dataclass(frozen=True, slots=True)
class CrossSectionalGroup:
    split_count: int
    group_index: int
    screen_rule: str = STRATEGY_PARAMETER_DEFAULTS["screen_rule"]
    screen_lower: float = 0.0
    screen_upper: float = 0.0
    position_policy: str = STRATEGY_PARAMETER_DEFAULTS["position_policy"]
    rebalance_trigger: str = STRATEGY_PARAMETER_DEFAULTS["rebalance_trigger"]
    allocation_policy: str = STRATEGY_PARAMETER_DEFAULTS["allocation_policy"]
    sizing_transform: str = STRATEGY_PARAMETER_DEFAULTS["sizing_transform"]
    volatility_lookback: int = STRATEGY_PARAMETER_DEFAULTS["volatility_lookback"]
    volatility_warmup: str = STRATEGY_PARAMETER_DEFAULTS["volatility_warmup"]
    quantity_rounding_policy: str = STRATEGY_PARAMETER_DEFAULTS["quantity_rounding_policy"]

    def __post_init__(self) -> None:
        if type(self.split_count) is not int:
            raise ValueError("split_count must be an integer")
        if type(self.group_index) is not int:
            raise ValueError("group_index must be an integer")
        if type(self.volatility_lookback) is not int:
            raise ValueError("volatility_lookback must be an integer")
        if self.split_count < 2:
            raise ValueError("split_count must be >= 2")
        if not 1 <= self.group_index <= self.split_count:
            raise ValueError("group_index must be within split_count")
        if self.screen_rule not in STRATEGY_PARAMETER_OPTIONS["screen_rule"]:
            raise ValueError("invalid screen_rule")
        if not math.isfinite(self.screen_lower) or not math.isfinite(self.screen_upper):
            raise ValueError("screen bounds must be finite")
        if self.screen_rule == "between" and self.screen_lower > self.screen_upper:
            raise ValueError("screen_lower must be <= screen_upper")
        if self.position_policy not in STRATEGY_PARAMETER_OPTIONS["position_policy"]:
            raise ValueError("invalid position_policy")
        if self.rebalance_trigger not in STRATEGY_PARAMETER_OPTIONS["rebalance_trigger"]:
            raise ValueError("invalid rebalance_trigger")
        if self.rebalance_trigger == "membership_change" and self.allocation_policy != "equal_notional":
            raise ValueError("membership_change requires equal_notional allocation")
        if self.allocation_policy not in STRATEGY_PARAMETER_OPTIONS["allocation_policy"]:
            raise ValueError("invalid allocation_policy")
        if self.allocation_policy == "factor_sizing" and self.sizing_transform not in STRATEGY_PARAMETER_OPTIONS["sizing_transform"]:
            raise ValueError("invalid sizing_transform")
        if (
            self.allocation_policy == "inverse_volatility"
            and self.volatility_lookback < 2
        ):
            raise ValueError("volatility_lookback must be at least two")
        if self.allocation_policy == "inverse_volatility" and self.volatility_warmup not in STRATEGY_PARAMETER_OPTIONS["volatility_warmup"]:
            raise ValueError("invalid volatility_warmup")
        if self.quantity_rounding_policy not in STRATEGY_PARAMETER_OPTIONS["quantity_rounding_policy"]:
            raise ValueError("invalid quantity_rounding_policy")



@dataclass(frozen=True, slots=True)
class ThresholdState:
    entry: float
    exit: float
    side_mode: str = STRATEGY_PARAMETER_DEFAULTS["side_mode"]
    quantity_rounding_policy: str = STRATEGY_PARAMETER_DEFAULTS["quantity_rounding_policy"]
    threshold_mode: str = "absolute"
    quantile_entry: float = 0.8
    quantile_exit: float = 0.6

    def __post_init__(self) -> None:
        if not math.isfinite(self.entry) or not math.isfinite(self.exit):
            raise ValueError("thresholds must be finite")
        if self.entry < 0:
            raise ValueError("entry threshold must be non-negative")
        if self.threshold_mode not in {"absolute", "cross_section_quantile"}:
            raise ValueError("invalid threshold_mode")
        if self.threshold_mode == "absolute" and self.exit > self.entry:
            raise ValueError("exit threshold must not exceed entry threshold")
        if any(
            not math.isfinite(value) or not 0.0 <= value <= 1.0
            for value in (self.quantile_entry, self.quantile_exit)
        ):
            raise ValueError("threshold quantiles must be finite values in [0, 1]")
        if (
            self.threshold_mode == "cross_section_quantile"
            and self.quantile_exit > self.quantile_entry
        ):
            raise ValueError("exit quantile must not exceed entry quantile")
        if self.side_mode not in STRATEGY_PARAMETER_OPTIONS["side_mode"]:
            raise ValueError("invalid side_mode")
        if self.quantity_rounding_policy not in STRATEGY_PARAMETER_OPTIONS["quantity_rounding_policy"]:
            raise ValueError("invalid quantity_rounding_policy")
