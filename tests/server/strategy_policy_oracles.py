"""Independent references for strategy-family migration replays."""

from __future__ import annotations

from bisect import bisect_right
import csv
from datetime import datetime, timezone
from decimal import Decimal
import gzip
import heapq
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


def threshold_target_oracle(
    trace_path: Path, *, slots, products, q_entry, q_exit, signed_cutoffs=None,
):
    """Calculate threshold targets from timestamped factor values."""
    product_count = len(products)
    targets = [0] * product_count
    timestamps = []
    state_snapshots = []
    last_state = None
    changed_products = set()
    entry_start = int(slots["entry"]) * product_count
    exit_start = int(slots["exit"]) * product_count
    with trace_path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            values = row["values"]
            freshness = row["freshness"]
            entry_values = values[entry_start:entry_start + product_count]
            exit_values = values[exit_start:exit_start + product_count]
            entry_fresh = freshness[entry_start:entry_start + product_count]
            exit_fresh = freshness[exit_start:exit_start + product_count]
            fresh = any(
                batch and all(value == 1 for value in batch)
                for batch in (entry_fresh, exit_fresh)
            )
            if fresh:
                if signed_cutoffs is None:
                    long_entry = _linear_quantile(entry_values, q_entry)
                    short_entry = _linear_quantile(entry_values, 1.0 - q_entry)
                    long_exit = _linear_quantile(exit_values, q_exit)
                    short_exit = _linear_quantile(exit_values, 1.0 - q_exit)
                else:
                    long_entry, long_exit = signed_cutoffs
                    short_entry, short_exit = -long_entry, -long_exit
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
            timestamp = int(row["available_at_ns"])
            if timestamps and timestamp < timestamps[-1]:
                raise AssertionError("factor trace is not chronological")
            state = tuple(targets)
            if last_state is None or state != last_state:
                timestamps.append(timestamp)
                state_snapshots.append(state)
                last_state = state

    assert timestamps
    assert changed_products == set(range(product_count))
    assert {target for states in state_snapshots for target in states} >= {1, 2, 3}
    return timestamps, state_snapshots


def _order_matches_target_or_reduces_exposure(
    *, actual_side: str, target_side: str | None,
    exposure_before: Decimal, order_quantity: Decimal,
) -> bool:
    if actual_side == target_side:
        return True
    if order_quantity == 0:
        return True
    if actual_side == "SELL":
        return exposure_before > 0 and order_quantity <= exposure_before
    if actual_side == "BUY":
        return exposure_before < 0 and order_quantity <= abs(exposure_before)
    return False


def _timestamp_ns(value: str) -> int:
    """Normalize Nautilus integer-ns and ISO-8601 report timestamps."""
    try:
        return int(value)
    except ValueError:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        delta = parsed.astimezone(timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)
        return (
            (delta.days * 86_400 + delta.seconds) * 1_000_000_000
            + delta.microseconds * 1_000
        )


def _open_ledger(directory: Path, name: str):
    path = directory / name
    if path.is_file():
        return path.open(newline="", encoding="utf-8")
    return gzip.open(path.with_suffix(path.suffix + ".gz"), mode="rt", newline="", encoding="utf-8")


def assert_threshold_orders_follow_oracle(
    report_dir: Path, *, timestamps, targets, products,
    instrument_products: dict[str, str] | None = None,
    side_mode: str = "long_short",
):
    """Compare a chronologically streamed native ledger with target weights.

    Only one order and its fills are held at a time. Unfilled order quantity
    contributes to exposure until its terminal timestamp, matching the
    strategy's reconciliation against both positions and pending orders.
    """
    index_by_product = {product: index for index, product in enumerate(products)}

    def product_for_instrument(instrument_id):
        if instrument_products is not None:
            product = instrument_products.get(instrument_id)
            if product not in index_by_product:
                raise AssertionError(
                    f"no frozen product route for execution instrument {instrument_id}"
                )
            return product
        return next(
            product for product in sorted(products, key=len, reverse=True)
            if instrument_id.startswith(product)
        )

    terminal_statuses = {"CANCELED", "CANCELLED", "EXPIRED", "REJECTED", "DENIED"}
    exposure_by_instrument: dict[str, Decimal] = {}
    terminal_events = []
    event_sequence = 0
    side_mode = str(side_mode).strip().lower()
    if side_mode == "long_only":
        long_budget, short_budget = 1.0, 0.0
    elif side_mode == "short_only":
        long_budget, short_budget = 0.0, 1.0
    elif side_mode == "long_short":
        long_budget, short_budget = 0.5, 0.5
    else:
        raise ValueError(f"unsupported threshold oracle side mode: {side_mode}")
    checked_orders = 0
    checked_fills = 0
    order_count = 0
    fill_count = 0
    previous_order_timestamp = None
    with (
        _open_ledger(report_dir, "orders.csv") as order_stream,
        _open_ledger(report_dir, "fills.csv") as fill_stream,
    ):
        orders = csv.DictReader(order_stream)
        fills = csv.DictReader(fill_stream)
        next_fill = next(fills, None)
        for order in orders:
            order_count += 1
            order_id = order["client_order_id"]
            timestamp = int(order["ts_init"])
            if (previous_order_timestamp is not None
                    and timestamp < previous_order_timestamp):
                raise AssertionError("Nautilus order ledger is not chronological")
            previous_order_timestamp = timestamp
            while terminal_events and terminal_events[0][0] <= timestamp:
                _, _, instrument_id, delta = heapq.heappop(terminal_events)
                exposure_by_instrument[instrument_id] = (
                    exposure_by_instrument.get(instrument_id, Decimal(0)) + delta
                )

            snapshot_index = bisect_right(timestamps, timestamp) - 1
            assert snapshot_index >= 0
            product = product_for_instrument(order["instrument_id"])
            state = targets[snapshot_index]
            target = state[index_by_product[product]]
            long_count = sum(bool(value & 1) for value in state)
            short_count = sum(bool(value & 2) for value in state)
            target_weight = (
                (long_budget / long_count if target & 1 and long_count else 0.0)
                - (short_budget / short_count if target & 2 and short_count else 0.0)
            )
            expected_side = "BUY" if target_weight > 0 else (
                "SELL" if target_weight < 0 else None
            )
            actual_side = order["side"].upper()
            instrument_id = order["instrument_id"]
            exposure_before = exposure_by_instrument.get(instrument_id, Decimal(0))
            unsigned_quantity = Decimal(order["quantity"])
            signed_quantity = unsigned_quantity * (
                Decimal(-1) if actual_side == "SELL" else Decimal(1)
            )
            if not _order_matches_target_or_reduces_exposure(
                actual_side=actual_side,
                target_side=expected_side,
                exposure_before=exposure_before,
                order_quantity=unsigned_quantity,
            ):
                raise AssertionError(
                    "threshold order side mismatch: "
                    f"timestamp={timestamp}, product={product}, target={target}, "
                    f"target_weight={target_weight}, expected={expected_side}, "
                    f"actual={actual_side}, exposure_before={exposure_before}, "
                    f"order={order}"
                )
            if actual_side == expected_side:
                checked_orders += 1
            exposure_by_instrument[instrument_id] = exposure_before + signed_quantity

            filled_quantity = Decimal(0)
            while next_fill is not None and next_fill["client_order_id"] == order_id:
                fill = next_fill
                assert fill["instrument_id"] == instrument_id
                assert fill["order_side"].upper() == actual_side
                assert _timestamp_ns(fill["ts_event"]) >= timestamp
                assert fill["position_id"] == order["position_id"]
                filled_quantity += Decimal(fill["last_qty"])
                checked_fills += 1
                fill_count += 1
                next_fill = next(fills, None)
            assert filled_quantity == Decimal(order.get("filled_qty") or "0")

            if order.get("status", "").upper() in terminal_statuses:
                remainder = max(unsigned_quantity - filled_quantity, Decimal(0))
                delta = remainder if actual_side == "SELL" else -remainder
                heapq.heappush(
                    terminal_events,
                    (_timestamp_ns(order["ts_last"]), event_sequence, instrument_id, delta),
                )
                event_sequence += 1

        assert next_fill is None
    assert checked_orders >= 30
    assert checked_fills >= 20
