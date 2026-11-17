import csv
from decimal import Decimal
import gzip
import json

import pytest

from tests.server.strategy_policy_oracles import (
    _order_matches_target_or_reduces_exposure,
    assert_threshold_orders_follow_oracle,
    threshold_quantile_target_oracle,
)


@pytest.mark.parametrize(
    ("actual_side", "target_side", "exposure", "quantity", "expected"),
    [
        ("SELL", "SELL", "-10", "4", True),
        ("BUY", "SELL", "-10", "4", True),
        ("SELL", "BUY", "10", "4", True),
        ("BUY", "BUY", "10", "4", True),
        ("BUY", "SELL", "0", "4", False),
        ("BUY", "SELL", "0", "0", True),
        ("BUY", "SELL", "-3", "4", False),
        ("SELL", "BUY", "3", "4", False),
        ("SELL", None, "-3", "1", False),
        ("SELL", None, "4", "4", True),
    ],
)
def test_threshold_order_side_allows_only_target_or_non_crossing_reduction(
    actual_side, target_side, exposure, quantity, expected,
):
    assert _order_matches_target_or_reduces_exposure(
        actual_side=actual_side,
        target_side=target_side,
        exposure_before=Decimal(exposure),
        order_quantity=Decimal(quantity),
    ) is expected


@pytest.mark.parametrize("compressed", [False, True])
def test_streaming_threshold_oracle_checks_order_fill_links(tmp_path, compressed):
    order_fields = (
        "client_order_id", "instrument_id", "ts_init", "side", "quantity",
        "filled_qty", "status", "position_id",
    )
    fill_fields = (
        "client_order_id", "instrument_id", "order_side", "ts_event",
        "last_qty", "position_id",
    )
    order_path = tmp_path / "orders.csv"
    fill_path = tmp_path / "fills.csv"
    with order_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=order_fields)
        writer.writeheader()
        for index in range(30):
            writer.writerow({
                "client_order_id": f"order-{index:02d}",
                "instrument_id": "T2406.CFFEX", "ts_init": 100,
                "side": "BUY", "quantity": 1, "filled_qty": 1,
                "status": "FILLED", "position_id": "position-1",
            })
    with fill_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fill_fields)
        writer.writeheader()
        for index in range(30):
            writer.writerow({
                "client_order_id": f"order-{index:02d}",
                "instrument_id": "T2406.CFFEX", "order_side": "BUY",
                "ts_event": 101, "last_qty": 1, "position_id": "position-1",
            })

    if compressed:
        for path in (order_path, fill_path):
            path.with_suffix(".csv.gz").write_bytes(gzip.compress(path.read_bytes()))
            path.unlink()

    assert_threshold_orders_follow_oracle(
        tmp_path,
        timestamps=[100],
        targets=[(1, 0)],
        products=("T", "TL"),
        instrument_products={"T2406.CFFEX": "T"},
    )


def test_threshold_target_oracle_stores_only_state_transitions(tmp_path):
    trace = tmp_path / "factor-trace.jsonl"
    rows = [
        {"available_at_ns": 100, "values": [1.0, 0.0, 1.0, 0.0],
         "freshness": [1, 1, 1, 1]},
        {"available_at_ns": 200, "values": [0.5, 0.5, 0.5, 0.5],
         "freshness": [0, 0, 0, 0]},
        {"available_at_ns": 300, "values": [0.5, 0.5, 0.5, 0.5],
         "freshness": [1, 1, 1, 1]},
    ]
    trace.write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8",
    )

    timestamps, states = threshold_quantile_target_oracle(
        trace,
        slots={"entry": 0, "exit": 1},
        products=("T", "TL"),
        q_entry=0.8,
        q_exit=0.6,
    )

    assert timestamps == [100, 300]
    assert states == [(1, 2), (3, 3)]
