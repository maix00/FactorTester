"""Keep the live factor-evaluation session free of retired task APIs."""

from __future__ import annotations

import importlib.util

from tools.factors.FactorTester import FactorTester
from tools.products.Product import Product


def _session() -> FactorTester:
    product = Product(name="P1", point_value=1, currency="CNY")
    return FactorTester(products=[product], alias="evaluation-session")


def test_session_forwards_live_evaluation_state():
    session = _session()
    assert session.products == session.state.products
    assert session.results is session.state.results
    assert session.factors is session.state.factors


def test_retired_generic_dispatch_and_unused_product_tasks_are_absent():
    session = _session()

    for name in (
        "dispatch",
        "resolve_factor",
        "sift_product",
        "sift_product_by_empty_data",
        "sift_product_by_volumes",
        "ic_stats",
    ):
        assert not hasattr(session, name)

    assert not hasattr(session.state, "all_products")
    assert not hasattr(session.state, "group_calendar_freq")
    assert not hasattr(session.state, "sync_signal_index")
    assert not hasattr(session.state, "sync_signal_index_replaced")


def test_factor_evaluation_session_does_not_own_backtest_account_or_runner():
    session = _session()
    assert not hasattr(session, "account")
    assert not hasattr(session.state, "account")
    assert importlib.util.find_spec("tools.factors.backtest_progress") is None
    assert importlib.util.find_spec("tools.factors.factor_tester_tasks") is None
