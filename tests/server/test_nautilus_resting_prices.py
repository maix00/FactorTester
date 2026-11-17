"""Verify display intervals against the exchange simulator's native order events."""

from __future__ import annotations

import csv
import gzip
from decimal import Decimal

import pytest

from server.services.nautilus_bridge import export_backtest_reports
from tests.nautilus_runtime import require_nautilus
from tests.server.test_nautilus_bridge_historical_rule_events import _bars, _engine, _instrument


def test_native_resting_prices_follow_accept_replace_and_cancel(tmp_path):
    require_nautilus()
    from nautilus_trader.execution import MakerTakerFeeModel
    from nautilus_trader.model import OrderSide, Price, Quantity
    from nautilus_trader.trading import Strategy

    instrument = _instrument()
    bars = _bars(instrument, count=6)

    class RestingProbe(Strategy):
        def __new__(cls, *args, **kwargs):
            return super().__new__(cls)

        def __init__(self):
            super().__init__()
            self.count = 0
            self.order_id = None

        def on_start(self):
            self.subscribe_bars(bars[0].bar_type)

        def on_bar(self, bar):
            self.count += 1
            if self.count == 1:
                order = self.order_factory.limit(
                    instrument_id=instrument.id, order_side=OrderSide.BUY,
                    quantity=Quantity.from_str("2"), price=Price.from_str("102.940"),
                )
                self.order_id = order.client_order_id
                self.submit_order(order)
            if self.count == 2:
                self.modify_order(self.order_id, price=Price.from_str("102.930"))
            if self.count == 4:
                self.cancel_order(self.order_id)

    engine = _engine(instrument, MakerTakerFeeModel(maker_rate=Decimal(0), taker_rate=Decimal(0)))
    destination = tmp_path / "reports"
    try:
        strategy = RestingProbe()
        engine.add_strategy(strategy)
        engine.add_data(bars)
        engine.run()
        order = engine.cache.order(strategy.order_id)
        journal = [event.to_dict() for event in order.events()]
        events = {row["type"]: row for row in journal}
        assert {"OrderAccepted", "OrderUpdated", "OrderCanceled"} <= events.keys()
        assert "OrderFilled" not in events
        assert events["OrderUpdated"]["price"] == "102.930"

        receipt = export_backtest_reports(
            engine, destination, venue=instrument.id.venue,
            output_requests=frozenset({"backtest_resting_prices"}),
        )
        assert [item["name"] for item in receipt["artifacts"]] == ["resting_prices.csv.gz"]
        with gzip.open(destination / "resting_prices.csv.gz", "rt", newline="") as stream:
            actual = list(csv.DictReader(stream))
        assert [(row["price"], row["leaves_qty"], int(row["start_ns"]), int(row["end_ns"])) for row in actual] == [
            ("102.940", "2", events["OrderAccepted"]["ts_event"], events["OrderUpdated"]["ts_event"]),
            ("102.930", "2", events["OrderUpdated"]["ts_event"], events["OrderCanceled"]["ts_event"]),
        ]
        assert all(row["instrument_id"] == str(instrument.id) and row["side"] == "BUY" for row in actual)
        assert [event.to_dict() for event in engine.cache.order(strategy.order_id).events()] == journal

        with pytest.raises(RuntimeError, match="budget"):
            export_backtest_reports(
                engine, tmp_path / "too-small", venue=instrument.id.venue, max_artifact_bytes=10,
                output_requests=frozenset({"backtest_resting_prices"}),
            )
        assert not (tmp_path / "too-small").exists()
    finally:
        engine.dispose()
