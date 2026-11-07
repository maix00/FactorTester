from __future__ import annotations

import re

from tools.strategies.actor import Strategy


def test_strategy_name_has_alias_uuid_suffix():
    s = Strategy(alias="GroupA1")
    assert re.fullmatch(r"GroupA1:[0-9a-f]{32}", s.name)


def test_strategy_same_name_returns_same_instance():
    s1 = Strategy(alias="GroupA1")
    s2 = Strategy(name=s1.name)
    assert s1 is s2


def test_strategy_different_alias_not_equal():
    s1 = Strategy(alias="GroupA1")
    s2 = Strategy(alias="GroupA2")
    assert s1 != s2
    assert hash(s1) != hash(s2)


def test_actor_contract_has_one_canonical_non_backtest_module() -> None:
    from importlib.util import find_spec

    assert Strategy.__module__ == "tools.strategies.actor"
    assert find_spec("tools.testers.backtest.engines.native.strategy") is None


def test_callback_discovery_includes_inherited_user_callbacks() -> None:
    from tools.strategies.actor import STRATEGY_CALLBACKS, overridden_strategy_callbacks

    class Base(Strategy):
        def on_bar(self, ctx, bar):
            return None

    class Derived(Base):
        def on_quote(self, ctx, quote):
            return None

    assert "on_bar" in STRATEGY_CALLBACKS
    assert overridden_strategy_callbacks(Derived()) == frozenset({"on_bar", "on_quote"})
