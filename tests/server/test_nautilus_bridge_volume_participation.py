"""Real Nautilus matching for the opt-in shared Bar-volume FillModel."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from tests.nautilus_runtime import require_nautilus


def test_volume_participation_shares_capacity_across_orders_in_real_engine():
    require_nautilus()

    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig
    from nautilus_trader.core.datetime import dt_to_unix_nanos
    from nautilus_trader.execution import PerContractFeeModel, VolumeParticipationFillModel
    from nautilus_trader.model import (
        AccountType,
        Bar,
        BarType,
        Money,
        OmsType,
        OrderSide,
        Price,
        Quantity,
        TimeInForce,
        TraderId,
        Venue,
    )
    from nautilus_trader.trading import Strategy

    example = (
        Path(__file__).resolve().parents[2]
        / "vendor/nautilus_trader/examples/backtest/synthetic_data_pnl_test.py"
    )
    spec = spec_from_file_location("volume_participation_example", example)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    engine = BacktestEngine(config=BacktestEngineConfig(
        trader_id=TraderId.from_str("TESTER-VOLUME"),
        bypass_logging=True,
        run_analysis=False,
    ))
    try:
        venue = Venue("SIM")
        engine.add_venue(
            venue=venue,
            oms_type=OmsType.NETTING,
            account_type=AccountType.MARGIN,
            base_currency=module.USD,
            fee_model=PerContractFeeModel(Money.from_str("0 USD")),
            fill_model=VolumeParticipationFillModel(participation_rate=0.25),
            starting_balances=[Money.from_str("1000000 USD")],
        )
        instrument = module.create_6E_instrument(venue)
        engine.add_instrument(instrument)
        bar_type = BarType.from_str(f"{instrument.id}-1-MINUTE-LAST-EXTERNAL")
        start = dt_to_unix_nanos(datetime(2024, 1, 1, tzinfo=UTC))
        minute = 60_000_000_000
        bars = [
            Bar(
                bar_type=bar_type,
                open=Price.from_str(open_px),
                high=Price.from_str(high_px),
                low=Price.from_str(low_px),
                close=Price.from_str(close_px),
                volume=Quantity.from_str("100"),
                ts_event=start + index * minute,
                ts_init=start + index * minute,
            )
            for index, (open_px, high_px, low_px, close_px) in enumerate((
                ("1.10000", "1.11000", "1.09000", "1.10000"),
                ("1.25000", "1.30000", "1.20000", "1.27500"),
            ), start=1)
        ]

        class SignalStrategy(Strategy):
            def __init__(self):
                super().__init__()
                self.sent = False

            def on_start(self):
                self.subscribe_bars(bar_type)

            def on_bar(self, _bar):
                if self.sent:
                    return
                self.sent = True
                for _ in range(2):
                    order = self.order_factory.market(
                        instrument_id=instrument.id,
                        order_side=OrderSide.BUY,
                        quantity=Quantity.from_str("20"),
                        time_in_force=TimeInForce.AT_THE_OPEN,
                    )
                    self.submit_order(order)

        engine.add_data(bars)
        engine.add_strategy(SignalStrategy())
        engine.run()

        fills = engine.generate_order_fills_report()
        if fills.empty:
            orders = engine.generate_orders_report()
            fields = [name for name in ("client_order_id", "order_type", "status", "filled_qty")
                      if name in orders]
            assert not fills.empty, orders[fields].to_dict(orient="records")
        quantities = sorted(Decimal(str(value)) for value in fills["filled_qty"])
        assert quantities == [Decimal("5"), Decimal("20")]
        assert sum(quantities) == Decimal("25")
    finally:
        engine.dispose()
