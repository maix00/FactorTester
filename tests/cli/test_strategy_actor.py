from __future__ import annotations

import json
import runpy

import click
import pytest
from click.testing import CliRunner

from tools.cli.commands.strategy_actor import register_strategy_actor_commands


def test_actor_scaffold_uses_canonical_strategy_package(tmp_path) -> None:
    root = click.Group("root")
    strategy = click.Group("strategy")
    root.add_command(strategy)
    register_strategy_actor_commands(strategy)

    output = tmp_path / "demo"
    result = CliRunner().invoke(
        root,
        ["strategy", "actor", "scaffold", "Demo", "--output", str(output)],
    )

    assert result.exit_code == 0, result.output
    source = (output / "actor.py").read_text(encoding="utf-8")
    assert "from nautilus_trader.trading import Strategy" in source
    inspected = CliRunner().invoke(root, ["strategy", "actor", "inspect", str(output / "actor.py"), "--json"])
    assert inspected.exit_code == 0, inspected.output
    assert json.loads(inspected.output)["callbacks"] == ["on_bar", "on_start"]


def test_actor_inspection_uses_shared_callback_contract(tmp_path) -> None:
    root = click.Group("root")
    strategy = click.Group("strategy")
    root.add_command(strategy)
    register_strategy_actor_commands(strategy)
    source = tmp_path / "actor.py"
    source.write_text(
        "from nautilus_trader.trading import Strategy\n"
        "class Demo(Strategy):\n"
        "    def on_bar(self, bar):\n"
        "        return None\n"
        "    def on_custom_event(self, event):\n"
        "        return None\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        root, ["strategy", "actor", "inspect", str(source), "--json"],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["valid_actor"] is False
    assert payload["callbacks"] == ["on_bar"]
    assert payload["unknown_callbacks"] == ["on_custom_event"]


@pytest.mark.parametrize("event", ["bar", "market_feed"])
def test_generated_strategy_receives_native_backtest_events(tmp_path, event):
    from tests.nautilus_runtime import require_nautilus

    require_nautilus()
    from nautilus_trader.execution import MakerTakerFeeModel
    from nautilus_trader.model import AggressorSide, Price, Quantity, QuoteTick, TradeId, TradeTick

    from tests.server.test_nautilus_bridge_historical_rule_events import _bars, _engine, _instrument

    root = click.Group("root")
    strategy = click.Group("strategy")
    root.add_command(strategy)
    register_strategy_actor_commands(strategy)
    output = tmp_path / "native-probe"
    result = CliRunner().invoke(
        root,
        ["strategy", "actor", "scaffold", "Demo", "--output", str(output), "--event", event],
    )
    assert result.exit_code == 0, result.output
    generated = runpy.run_path(str(output / "actor.py"))["Demo"]

    class Probe(generated):
        def on_bar(self, bar):
            super().on_bar(bar)
            self.received.append(("bar", bar.ts_event))

        def on_quote(self, quote):
            super().on_quote(quote)
            self.received.append(("quote", quote.ts_event))

        def on_trade(self, trade):
            super().on_trade(trade)
            self.received.append(("trade", trade.ts_event))

    instrument = _instrument()
    bars = _bars(instrument, count=3)
    if event == "bar":
        events = bars
        instance = Probe(bars[0].bar_type)
        expected = [("bar", bar.ts_event) for bar in bars]
    else:
        at = bars[0].ts_event
        price = Price.from_str("102.950")
        quantity = Quantity.from_str("1")
        events = [
            QuoteTick(instrument.id, price, price, quantity, quantity, at, at),
            TradeTick(instrument.id, price, quantity, AggressorSide.BUY, TradeId("1"), at + 1, at + 1),
        ]
        instance = Probe(instrument.id)
        expected = [("quote", at), ("trade", at + 1)]
    instance.received = []
    engine = _engine(instrument, MakerTakerFeeModel(maker_rate=0, taker_rate=0))
    try:
        engine.add_strategy(instance)
        engine.add_data(events)
        engine.run()
        assert instance.received == expected
    finally:
        engine.dispose()
