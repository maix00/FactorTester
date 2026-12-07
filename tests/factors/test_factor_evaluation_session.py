"""Keep the live factor-evaluation session free of retired task APIs."""

from __future__ import annotations

import importlib.util

from tools.factors.adapters.alpha.evaluation.session import FactorEvaluationSession
from tools.products.Product import Product


def _session() -> FactorEvaluationSession:
    product = Product(name="P1", point_value=1, currency="CNY")
    return FactorEvaluationSession(products=[product], alias="evaluation-session")


def test_session_owns_only_the_live_evaluation_state():
    session = _session()
    assert session.products
    assert session.results == {}
    assert session.factors == []
    assert not hasattr(session, "state")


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

    for name in (
        "all_products",
        "group_calendar_freq",
        "sync_signal_index",
        "sync_signal_index_replaced",
        "sift_product_by_empty_data_bool",
    ):
        assert not hasattr(session, name)


def test_factor_evaluation_session_does_not_own_backtest_account_or_runner():
    session = _session()
    assert not hasattr(session, "account")
    assert importlib.util.find_spec("tools.factors.backtest_progress") is None
    assert importlib.util.find_spec("tools.factors.factor_tester_tasks") is None
    assert importlib.util.find_spec("tools.factors.FactorTester") is None
    assert importlib.util.find_spec("tools.factors.factor_tester_state") is None


def test_delete_releases_only_session_owned_references_and_result_caches():
    session = _session()
    factor = object()

    class _Result:
        cleared = False

        def clear_caches(self):
            self.cleared = True

    result = _Result()
    session.factors.append(factor)
    session.results[factor] = result
    product = next(iter(session.products))

    session.delete()

    assert result.cleared
    assert session.results == {}
    assert session.factors == []
    assert session.products == set()
    assert session.selected_paths == []
    assert session.product_selection is None
    assert session.user is None
    assert product.name == "P1"
