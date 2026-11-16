"""Write the complete native order and fill reports with bounded row batches."""

from __future__ import annotations

import csv
from itertools import batched
from typing import Any, TextIO


def _read_order(cache: Any, order_id: Any) -> Any:
    order = cache.order(order_id)
    if order is None:
        raise RuntimeError("Nautilus cache lost an order while exporting")
    return order


def write_order_ledgers(
    engine: Any, orders: TextIO | None, fills: TextIO | None, *, batch_size: int = 2048,
) -> None:
    from nautilus_trader.analysis.reporter import ReportProvider

    cache = engine.cache
    order_ids = sorted(cache.client_order_ids(), key=str)
    if len(order_ids) != cache.orders_total_count():
        raise RuntimeError("Nautilus cache order index changed during report export")
    if not order_ids:
        if orders is not None:
            ReportProvider.generate_orders_report([]).to_csv(orders)
        if fills is not None:
            ReportProvider.generate_fills_report([]).to_csv(fills)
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

    wrote_fills = False
    for ids in batched(order_ids, batch_size):
        batch = [_read_order(cache, order_id) for order_id in ids]
        if writer is not None:
            writer.writerows(order.to_dict() for order in batch)
        if fills is not None:
            frame = ReportProvider.generate_fills_report(batch)
            if not frame.empty:
                frame.to_csv(fills, header=not wrote_fills)
                wrote_fills = True
            del frame
        del batch
    if fills is not None and not wrote_fills:
        ReportProvider.generate_fills_report([]).to_csv(fills)
