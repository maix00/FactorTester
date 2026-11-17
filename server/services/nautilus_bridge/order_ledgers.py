"""Export native orders, fills and order events with bounded row batches."""

from __future__ import annotations

import csv
from itertools import batched
from typing import Any, TextIO

_ORDER_FIELDS = (
    "client_order_id", "instrument_id", "strategy_id", "account_id",
    "side", "quantity", "price", "filled_qty", "status", "ts_init",
)
_FILL_FIELDS = (
    "client_order_id", "instrument_id", "strategy_id", "account_id",
    "order_side", "last_qty", "last_px", "ts_event", "trade_id",
)
_ORDER_EVENT_FIELDS = (
    "client_order_id", "sequence", "type", "event_id", "ts_event", "ts_init",
    "instrument_id", "strategy_id", "account_id", "venue_order_id",
    "order_side", "last_qty", "last_px", "trade_id", "reason",
)


def _read_order(cache: Any, order_id: Any) -> Any:
    order = cache.order(order_id)
    if order is None:
        raise RuntimeError("Nautilus cache lost an order while exporting")
    return order


def write_order_ledgers(
    engine: Any, orders: TextIO | None, fills: TextIO | None, *,
    events: TextIO | None = None, batch_size: int = 2048,
) -> None:
    cache = engine.cache
    order_ids = sorted(cache.client_order_ids(), key=str)
    if len(order_ids) != cache.orders_total_count():
        raise RuntimeError("Nautilus cache order index changed during report export")
    event_writer = None
    if events is not None:
        event_writer = csv.DictWriter(events, fieldnames=_ORDER_EVENT_FIELDS, lineterminator="\n")
        event_writer.writeheader()
    if not order_ids:
        if orders is not None:
            csv.writer(orders, lineterminator="\n").writerow(_ORDER_FIELDS)
        if fills is not None:
            csv.writer(fills, lineterminator="\n").writerow(_FILL_FIELDS)
        return

    # Native order types can contribute different fields. Discover the
    # full header without retaining the per-order dictionaries or events.
    writer = None
    if orders is not None:
        columns = {"client_order_id": None}
        for order_id in order_ids:
            columns.update(dict.fromkeys(_read_order(cache, order_id).to_dict()))
        writer = csv.DictWriter(orders, fieldnames=tuple(columns), lineterminator="\n")
        writer.writeheader()

    if fills is not None:
        from nautilus_trader.analysis.reporter import ReportProvider

    wrote_fills = False
    for ids in batched(order_ids, batch_size):
        batch = [_read_order(cache, order_id) for order_id in ids]
        if writer is not None:
            writer.writerows(order.to_dict() for order in batch)
        if event_writer is not None:
            for order in batch:
                for sequence, event in enumerate(order.events()):
                    native = event.to_dict()
                    row = {field: native.get(field) for field in _ORDER_EVENT_FIELDS}
                    row["client_order_id"] = str(order.client_order_id)
                    row["sequence"] = sequence
                    event_writer.writerow(row)
        if fills is not None:
            frame = ReportProvider.generate_fills_report(batch)
            if not frame.empty:
                frame.to_csv(fills, header=not wrote_fills)
                wrote_fills = True
            del frame
        del batch
    if fills is not None and not wrote_fills:
        csv.writer(fills, lineterminator="\n").writerow(_FILL_FIELDS)
