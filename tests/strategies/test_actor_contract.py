from __future__ import annotations

import ast
from pathlib import Path

from tools.strategy_contract.source_inspection import STRATEGY_CALLBACKS, _NO_EVENT_ARGUMENT


def test_static_callback_contract_matches_the_vendored_nautilus_strategy() -> None:
    root = Path(__file__).resolve().parents[2]
    stub = root / "vendor/nautilus_trader/python/nautilus_trader/trading/__init__.pyi"
    tree = ast.parse(stub.read_text(encoding="utf-8"))
    native = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Strategy")
    callbacks = {
        node.name: len(node.args.args) - 1 for node in native.body if isinstance(node, ast.FunctionDef)
        and (node.name.startswith("on_") or node.name == "post_market_exit")
    }
    assert STRATEGY_CALLBACKS == callbacks.keys()
    assert _NO_EVENT_ARGUMENT == {name for name, count in callbacks.items() if count == 0}
    assert set(callbacks.values()) == {0, 1}


def test_nautilus_supplies_configured_strategy_identity() -> None:
    from tests.nautilus_runtime import require_nautilus

    require_nautilus()
    from nautilus_trader.model import StrategyId
    from nautilus_trader.trading import Strategy, StrategyConfig

    class Probe(Strategy):
        pass

    first = Probe(StrategyConfig(strategy_id=StrategyId("First-001")))
    second = Probe(StrategyConfig(strategy_id=StrategyId("Second-001")))
    assert first.strategy_id == StrategyId("First-001")
    assert second.strategy_id == StrategyId("Second-001")
    assert first.strategy_id != second.strategy_id
