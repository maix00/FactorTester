"""Shared, dependency-free strategy callback names."""

from typing import Final

STRATEGY_CALLBACKS: Final[tuple[str, ...]] = (
    "on_start",
    "on_stop",
    "on_event",
    "on_market_feed",
    "on_bar",
    "on_timer",
    "on_quote",
    "on_trade",
    "on_book_delta",
    "on_book_snapshot",
    "on_order_event",
    "on_order_blocked",
    "on_order_submitted",
    "on_order_accepted",
    "on_order_partially_filled",
    "on_order_pending_cancel",
    "on_order_pending_update",
    "on_order_filled",
    "on_order_canceled",
    "on_order_rejected",
    "on_order_expired",
    "on_position_event",
    "on_position_opened",
    "on_position_changed",
    "on_position_closed",
)

__all__ = ["STRATEGY_CALLBACKS"]
