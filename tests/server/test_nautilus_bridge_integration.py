"""Real-engine smoke test against the extension built from the pinned submodule."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path

import pytest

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
        other_venue = Venue("SIM2")
        engine.add_venue(
            venue=other_venue, oms_type=OmsType.NETTING,
            account_type=AccountType.MARGIN, base_currency=module.USD,
            fee_model=PerContractFeeModel(Money.from_str("0 USD")),
            starting_balances=[Money.from_str("125000 USD")],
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
            engine, destination,
            output_requests=frozenset({
                "backtest_report", "backtest_orders", "backtest_fills", "backtest_order_events",
                "backtest_positions", "backtest_account",
            }),
        )
        assert len((destination / "fills.csv").read_text().splitlines()) == 3
        assert "MarginBalance" in (destination / "account.csv").read_text()
        with (destination / "account.csv").open(newline="", encoding="utf-8") as source:
            account_rows = list(csv.DictReader(source))
        assert len({row["account_id"] for row in account_rows}) == 2
        for report_venue in (venue, other_venue):
            reference_csv = engine.generate_account_report(venue=report_venue).to_csv()
            reference = list(csv.DictReader(StringIO(reference_csv)))
            assert reference
            assert [row for row in account_rows if row["account_id"] == reference[0]["account_id"]] == reference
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

        assert not (destination / "portfolio_equity.json").exists()
        equity_only = tmp_path / "equity-only"
        equity_receipt = export_backtest_reports(
            engine, equity_only,
            output_requests=frozenset({"backtest_portfolio_equity"}),
        )
        assert [item["name"] for item in equity_receipt["artifacts"]] == ["portfolio_equity.json"]
        projection = json.loads((equity_only / "portfolio_equity.json").read_text())
        account = engine.cache.account_for_venue(venue)
        curve, = [series for series in projection["series"] if series["label"] == str(account.id)]
        snapshots = {item.ts_event: item for item in engine.portfolio.snapshots(account.id)}
        expected = [
            item.base_currency_equity.as_double()
            if not item.is_stale and not item.unpriced_instruments else None
            for _, item in sorted(snapshots.items())
        ]
        assert curve["currency"] == "USD"
        assert curve["values"] == expected
        assert curve["values"][0] == 1_000_000
        assert len(set(curve["timestamps"])) == len(expected)
        assert curve["drawdown"][0] == 0
        assert all(value <= 0 for value in curve["max_drawdown"] if value is not None)

        failed = tmp_path / "equity-too-large"
        with pytest.raises(RuntimeError, match="equity report exceeds the byte budget"):
            export_backtest_reports(
                engine, failed, max_artifact_bytes=32,
                output_requests=frozenset({"backtest_portfolio_equity"}),
            )
        assert not failed.exists()

        events_only = tmp_path / "events-only"
        standalone = export_backtest_reports(
            engine, events_only,
            output_requests=frozenset({"backtest_order_events"}),
        )
        assert standalone["output_requests"] == ["backtest_order_events"]
        assert [item["name"] for item in standalone["artifacts"]] == ["order_events.csv"]
        assert (events_only / "order_events.csv").read_bytes() == (destination / "order_events.csv").read_bytes()
    finally:
        engine.dispose()
