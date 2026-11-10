"""Independent references for strategy-family migration replays."""

from __future__ import annotations

from bisect import bisect_right
import csv
import json
import math
from pathlib import Path


def _linear_quantile(values, quantile):
    finite = sorted(
        float(value) for value in values
        if value is not None and math.isfinite(float(value))
    )
    if not finite:
        return None
    position = quantile * (len(finite) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    fraction = position - lower
    return finite[lower] + (finite[upper] - finite[lower]) * fraction


def threshold_quantile_target_oracle(
    trace_path: Path, *, slots, products, q_entry, q_exit,
):
    """Calculate historical linear-quantile targets from timestamped factor values."""
    traces = [
        json.loads(line)
        for line in trace_path.read_text(encoding="utf-8").splitlines()
    ]
    product_count = len(products)
    targets = [0] * product_count
    snapshots = []
    changed_products = set()
    for row in traces:
        values = row["values"]
        freshness = row["freshness"]
        entry_start = int(slots["entry"]) * product_count
        exit_start = int(slots["exit"]) * product_count
        entry_values = values[entry_start:entry_start + product_count]
        exit_values = values[exit_start:exit_start + product_count]
        entry_fresh = freshness[entry_start:entry_start + product_count]
        exit_fresh = freshness[exit_start:exit_start + product_count]
        fresh = any(
            batch and all(value == 1 for value in batch)
            for batch in (entry_fresh, exit_fresh)
        )
        if fresh:
            long_entry = _linear_quantile(entry_values, q_entry)
            short_entry = _linear_quantile(entry_values, 1.0 - q_entry)
            long_exit = _linear_quantile(exit_values, q_exit)
            short_exit = _linear_quantile(exit_values, 1.0 - q_exit)
            previous = targets[:]
            for index, (entry_value, exit_value) in enumerate(
                zip(entry_values, exit_values, strict=True)
            ):
                entry_finite = entry_value is not None and math.isfinite(float(entry_value))
                exit_finite = exit_value is not None and math.isfinite(float(exit_value))
                was_long = bool(previous[index] & 1)
                was_short = bool(previous[index] & 2)
                is_long = (
                    long_entry is not None and entry_finite
                    and float(entry_value) >= long_entry
                ) or (
                    was_long and long_exit is not None and exit_finite
                    and float(exit_value) >= long_exit
                )
                is_short = (
                    short_entry is not None and entry_finite
                    and float(entry_value) <= short_entry
                ) or (
                    was_short and short_exit is not None and exit_finite
                    and float(exit_value) <= short_exit
                )
                targets[index] = (1 if is_long else 0) | (2 if is_short else 0)
                if targets[index] != previous[index]:
                    changed_products.add(index)
        snapshots.append((int(row["available_at_ns"]), tuple(targets)))

    assert snapshots
    assert changed_products == set(range(product_count))
    assert {target for _, states in snapshots for target in states} >= {1, 2, 3}
    timestamps = [timestamp for timestamp, _ in snapshots]
    return timestamps, [states for _, states in snapshots]


def assert_threshold_orders_follow_oracle(
    report_dir: Path, *, timestamps, targets, products,
):
    index_by_product = {product: index for index, product in enumerate(products)}

    def product_for_instrument(instrument_id):
        return next(
            product for product in sorted(products, key=len, reverse=True)
            if instrument_id.startswith(product)
        )

    with (report_dir / "orders.csv").open(newline="", encoding="utf-8") as stream:
        orders = list(csv.DictReader(stream))
    order_by_id = {row["client_order_id"]: row for row in orders}
    checked_orders = 0
    for order in orders:
        timestamp = int(order["ts_init"])
        snapshot_index = bisect_right(timestamps, timestamp) - 1
        assert snapshot_index >= 0
        assert timestamps[snapshot_index] == timestamp
        product = product_for_instrument(order["instrument_id"])
        target = targets[snapshot_index][index_by_product[product]]
        expected_side = {1: "BUY", 2: "SELL"}.get(target)
        if expected_side is not None:
            assert order["side"].upper() == expected_side
            checked_orders += 1

    with (report_dir / "fills.csv").open(newline="", encoding="utf-8") as stream:
        fills = list(csv.DictReader(stream))
    checked_fills = 0
    for fill in fills:
        order = order_by_id.get(fill["client_order_id"])
        assert order is not None
        timestamp = int(order["ts_init"])
        snapshot_index = bisect_right(timestamps, timestamp) - 1
        product = product_for_instrument(fill["instrument_id"])
        target = targets[snapshot_index][index_by_product[product]]
        expected_side = {1: "BUY", 2: "SELL"}.get(target)
        if expected_side is not None:
            assert fill["order_side"].upper() == expected_side
            checked_fills += 1
    assert checked_orders >= 30
    assert checked_fills >= 20
