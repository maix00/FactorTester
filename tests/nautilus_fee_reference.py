"""Python reference for checking and benchmarking the native commission path."""

from bisect import bisect_right
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from server.services.nautilus_bridge.historical_fees import FeeRuleAt

FeeAction = Literal["open", "close", "close_today"]


def reference_commission(
    rule: FeeRuleAt, action: FeeAction, quantity: Decimal, price: Decimal,
) -> Decimal:
    actions = ("open", "close", "close_today")
    if action not in actions:
        raise ValueError(f"unknown fill action {action!r}")
    by_money, by_volume = rule.rates[actions.index(action)]
    return price * quantity * rule.multiplier * by_money + quantity * by_volume


def make_reference_fee_model(
    schedule: tuple[FeeRuleAt, ...], *,
    clock: object,
    currency: str,
):
    """Benchmark reference for the previous Python commission callback."""
    from nautilus_trader.execution import FeeModel
    from nautilus_trader.model import Money

    if not schedule or any(a.effective_ns >= b.effective_ns
                           for a, b in pairwise(schedule)):
        raise ValueError("invalid effective-dated fee schedule")
    if not currency:
        raise ValueError("commission currency is required")
    boundaries = tuple(rule.effective_ns for rule in schedule)

    class HistoricalFeeModel(FeeModel):
        def _rule_at_fill(self):
            now_ns = int(clock.timestamp_ns())
            offset = bisect_right(boundaries, now_ns) - 1
            if offset < 0:
                raise ValueError("no historical fee rule effective at fill time")
            return schedule[offset]

        def get_commission(self, order, fill_quantity, fill_px, instrument):
            rule = self._rule_at_fill()
            amount = reference_commission(
                rule,
                "open", Decimal(str(fill_quantity)), Decimal(str(fill_px)),
            )
            return Money.from_str(f"{amount} {currency}")

        def get_commission_with_position_context(
            self, order, fill_quantity, fill_px, instrument, underlying_px,
            open_qty, close_today_qty, close_yesterday_qty,
        ):
            rule = self._rule_at_fill()
            price = Decimal(str(fill_px))
            amount = (
                reference_commission(rule, "open", Decimal(str(open_qty)), price)
                + reference_commission(rule, "close_today", Decimal(str(close_today_qty)), price)
                + reference_commission(rule, "close", Decimal(str(close_yesterday_qty)), price)
            )
            return Money.from_str(f"{amount} {currency}")

    return HistoricalFeeModel()
