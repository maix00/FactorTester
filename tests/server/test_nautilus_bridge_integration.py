"""Real-engine smoke test against the extension built from the pinned submodule."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from server.services.nautilus_bridge import export_backtest_reports
from tests.nautilus_runtime import require_nautilus


def test_real_engine_exports_execution_and_margin_history(tmp_path):
    require_nautilus()
    example = (Path(__file__).resolve().parents[2] / "vendor/nautilus_trader"
               / "examples/backtest/synthetic_data_pnl_test.py")
    assert example.is_file(), "Initialize vendor/nautilus_trader before running integration tests."

    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig
    from nautilus_trader.core.datetime import dt_to_unix_nanos
    from nautilus_trader.execution import PerContractFeeModel
    from nautilus_trader.model import (
        AccountType,
        Bar,
        BarType,
        Money,
        OmsType,
        Quantity,
        TraderId,
        Venue,
    )

    spec = spec_from_file_location("upstream_synthetic_example", example)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = BacktestEngine(config=BacktestEngineConfig(
        trader_id=TraderId.from_str("TESTER-001"),
    ))
    try:
        venue = Venue("SIM")
        engine.add_venue(
            venue=venue, oms_type=OmsType.NETTING,
            account_type=AccountType.MARGIN, base_currency=module.USD,
            fee_model=PerContractFeeModel(Money.from_str("2.50 USD")),
            starting_balances=[Money.from_str("1000000 USD")],
        )
        instrument = module.create_6E_instrument(venue)
        engine.add_instrument(instrument)
        bar_type = BarType.from_str(f"{instrument.id}-1-MINUTE-LAST-EXTERNAL")
        first = dt_to_unix_nanos(datetime(2024, 1, 1, tzinfo=UTC))
        bars = [Bar(
            bar_type=bar_type,
            open=instrument.make_price(1.1 + i * .0001),
            high=instrument.make_price(1.2 + i * .0001),
            low=instrument.make_price(1.1 + i * .0001),
            close=instrument.make_price(1.1 + i * .0001),
            volume=Quantity.from_str("100"),
            ts_event=first + i * 60_000_000_000,
            ts_init=first + i * 60_000_000_000,
        ) for i in range(12)]
        engine.add_data(bars)
        engine.add_strategy(module.MinimalStrategy(
            config=module.MinimalStrategyConfig(
                instrument_id=instrument.id, bar_type=bar_type,
            ),
        ))
        engine.run()

        destination = tmp_path / "native"
        receipt = export_backtest_reports(
            engine, destination, venue=venue,
            output_requests=frozenset({
                "backtest_report", "backtest_orders", "backtest_fills", "backtest_order_events",
                "backtest_positions", "backtest_account",
            }),
        )
        assert len((destination / "fills.csv").read_text().splitlines()) == 3
        assert "MarginBalance" in (destination / "account.csv").read_text()
        assert (destination / "tearsheet.html").stat().st_size > 1000
        assert len(receipt["artifacts"]) == 6
        with (destination / "order_events.csv").open(newline="", encoding="utf-8") as source:
            events = list(csv.DictReader(source))
        native = {
            str(order.client_order_id): [event.to_dict() for event in order.events()]
            for order in engine.cache.orders()
        }
        for order_id, trail in native.items():
            rows = [row for row in events if row["client_order_id"] == order_id]
            assert [int(row["sequence"]) for row in rows] == list(range(len(trail)))
            assert [row["type"] for row in rows] == [event["type"] for event in trail]
            assert [row["event_id"] for row in rows] == [event["event_id"] for event in trail]
            assert [row["ts_event"] for row in rows] == [str(event["ts_event"]) for event in trail]
            assert {"OrderInitialized", "OrderSubmitted", "OrderFilled"} <= {row["type"] for row in rows}

        events_only = tmp_path / "events-only"
        standalone = export_backtest_reports(
            engine, events_only, venue=venue,
            output_requests=frozenset({"backtest_order_events"}),
        )
        assert standalone["output_requests"] == ["backtest_order_events"]
        assert [item["name"] for item in standalone["artifacts"]] == ["order_events.csv"]
        assert (events_only / "order_events.csv").read_bytes() == (destination / "order_events.csv").read_bytes()
    finally:
        engine.dispose()
