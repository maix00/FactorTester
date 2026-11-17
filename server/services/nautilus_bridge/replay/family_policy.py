"""Nautilus strategy family policy and engine bindings."""
from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from typing import Any

from server.services.nautilus_bridge.strategy_families import (
    CrossSectionalGroup, ThresholdState,
)

def _family_rule(family):
    if isinstance(family,CrossSectionalGroup):
        values = asdict(family)
        return {
            "kind": "cross_sectional_group",
            **{
                key: values[key]
                for key in (
                    "split_count", "group_index", "screen_rule", "screen_lower",
                    "screen_upper", "position_policy", "rebalance_trigger",
                    "allocation_policy",
                )
            },
        }
    if isinstance(family,ThresholdState):
        return {
            "kind": "threshold",
            "entry": family.entry,
            "exit": family.exit,
            "side_mode": family.side_mode,
            "threshold_mode": family.threshold_mode,
            "quantile_entry": family.quantile_entry,
            "quantile_exit": family.quantile_exit,
        }
    raise ValueError("unsupported native strategy family")


def _family_integer(value: Any, name: str, *, default: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"{name} must be an integer") from error
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError(f"{name} must be an integer")
    return int(number)


def _family_volatility_expression(lookback: int):
    """Build inverse-volatility history with Alpha's public factor DSL."""
    from alpha.factor import ColumnRef
    from tools.data.types import DataColumn

    close = ColumnRef(DataColumn.CLOSE)
    returns = close / close.shift(1) - 1
    return returns.rolling(int(lookback)).semantics(
        min_periods=int(lookback),
    ).std()


def _family_factor_expressions(consumers):
    """Include hidden strategy dependencies in staging and warm-up planning."""
    from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup

    expressions = [
        expression
        for consumer in consumers
        for expression in consumer["factor_bindings"].values()
    ]
    expressions.extend(
        _family_volatility_expression(consumer["family"].volatility_lookback)
        for consumer in consumers
        if isinstance(consumer["family"], CrossSectionalGroup)
        and consumer["family"].allocation_policy == "inverse_volatility"
    )
    return tuple(expressions)


def _build_strategy_family_engine(
    execution_plan, instruments, *, by_strategy=None, bypass_logging=False,
    settlement_eligibility=None, historical_fee_schedules=None,
):
    from nautilus_trader.model import Venue
    from server.services.nautilus_bridge.engine_factory import build_backtest_engine
    if by_strategy is None:
        if len(execution_plan.strategy_venue_bindings)!=1:
            raise ValueError('multiple strategy routes require explicit per-strategy instruments')
        by_strategy={str(execution_plan.strategy_venue_bindings[0]['strategy_id']):instruments}
    # NETTING exposes one position per instrument; independent target strategies
    # sharing that position cannot use per-strategy position attribution.
    for venue in execution_plan.venues if len(by_strategy)>1 else []:
        if str(venue.get("oms_type","NETTING")).upper()=="NETTING":
            seen=set()
            for rows in by_strategy.values():
                ids={str(x.id) for x in rows if str(x.id.venue).upper()==str(venue["name"]).upper()}
                if seen & ids:raise ValueError("overlapping per-strategy targets require Nautilus HEDGING OMS")
                seen.update(ids)
    engine=build_backtest_engine(
        execution_plan, by_strategy, trader_id="TR-STRATEGY-001",
        bypass_logging=bypass_logging,
        settlement_eligibility=settlement_eligibility,
        historical_fee_schedules=historical_fee_schedules,
    )
    return engine,Venue.from_str(sorted(str(x['name']).upper() for x in execution_plan.venues)[0])


def _validate_route_exclusivity(routes, scopes):
    """Reject simultaneous logical targets that map to one physical position."""
    by_product: dict[str, list[tuple[int, str]]] = {}
    for route in routes:
        available = max(int(route["effective_at_ns"]), int(route["observed_at_ns"]))
        by_product.setdefault(str(route["product_ref"]), []).append((
            available, str(route["execution_instrument_id"]),
        ))
    for strategy_id, scope in scopes.items():
        intervals_by_instrument: dict[str, list[tuple[int, int | None, str]]] = {}
        for product in scope:
            rows = sorted(by_product.get(str(product), ()))
            for index, (start, instrument_id) in enumerate(rows):
                end = rows[index + 1][0] if index + 1 < len(rows) else None
                intervals_by_instrument.setdefault(instrument_id, []).append(
                    (start, end, str(product)),
                )
        for instrument_id, intervals in intervals_by_instrument.items():
            intervals.sort(key=lambda row: (row[0], row[1] or 2**63 - 1))
            previous_end = -1
            previous_product = None
            for start, end, product in intervals:
                if start < previous_end and product != previous_product:
                    raise ValueError(
                        f"strategy {strategy_id} has overlapping signal products routed "
                        f"to the same physical position {instrument_id}: "
                        f"{previous_product} and {product}"
                    )
                if end is None or end > previous_end:
                    previous_end, previous_product = (2**63 - 1 if end is None else end), product


