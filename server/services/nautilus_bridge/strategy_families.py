"""Frozen strategy-family configuration. Decisions execute only in Rust."""

from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True, slots=True)
class CrossSectionalGroup:
    split_count: int
    group_index: int
    screen_rule: str = "disabled"
    screen_lower: float = 0.0
    screen_upper: float = 0.0
    position_policy: str = "rebalance_to_target"
    rebalance_trigger: str = "on_factor_signal"
    allocation_policy: str = "equal_notional"
    sizing_transform: str = "proportional"
    volatility_lookback: int = 20
    volatility_warmup: str = "equal_notional"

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
        if self.screen_rule not in {"disabled", "gte", "lte", "between"}:
            raise ValueError("invalid screen_rule")
        if not math.isfinite(self.screen_lower) or not math.isfinite(self.screen_upper):
            raise ValueError("screen bounds must be finite")
        if self.screen_rule == "between" and self.screen_lower > self.screen_upper:
            raise ValueError("screen_lower must be <= screen_upper")
        if self.position_policy not in {
            "rebalance_to_target",
            "buy_and_hold",
            "incremental_buy_and_hold_fixed_leverage",
        }:
            raise ValueError("invalid position_policy")
        if self.rebalance_trigger not in {"on_factor_signal", "membership_change"}:
            raise ValueError("invalid rebalance_trigger")
        if self.rebalance_trigger == "membership_change" and self.allocation_policy != "equal_notional":
            raise ValueError("membership_change requires equal_notional allocation")
        if self.allocation_policy not in {
            "equal_notional", "inverse_volatility", "equal_margin", "factor_sizing",
        }:
            raise ValueError("invalid allocation_policy")
        if self.allocation_policy == "factor_sizing" and self.sizing_transform not in {"proportional", "inverse"}:
            raise ValueError("invalid sizing_transform")
        if (
            self.allocation_policy == "inverse_volatility"
            and self.volatility_lookback < 2
        ):
            raise ValueError("volatility_lookback must be at least two")
        if self.allocation_policy == "inverse_volatility" and self.volatility_warmup not in {"equal_notional", "error"}:
            raise ValueError("invalid volatility_warmup")



@dataclass(frozen=True, slots=True)
class ThresholdState:
    entry: float
    exit: float
    side_mode: str = "long_short"

    def __post_init__(self) -> None:
        if self.entry < 0 or self.exit < 0:
            raise ValueError("thresholds must be non-negative")
        if self.exit > self.entry:
            raise ValueError("exit threshold must not exceed entry threshold")
        if self.side_mode == "long_short_spread":
            object.__setattr__(self, "side_mode", "long_short")
        if self.side_mode not in {"long_short", "long_only", "short_only"}:
            raise ValueError("invalid side_mode")
