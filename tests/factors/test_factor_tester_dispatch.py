"""FactorTester is a thin task-dispatch wrapper -- state lives on
FactorTesterState, behavior lives in factor_tester_tasks.py. These tests
confirm dispatch("task_name", **kwargs) produces identical results to the
equivalent direct method call, and that attribute access still forwards
to .state unchanged (the contract tools/factors/Factors.py and
tools/factors/FactorFamily.py rely on via duck typing).
"""

from __future__ import annotations

import importlib.util

import pytest

from tools.factors.FactorTester import FactorTester
from tools.products.Product import Product


def _tester(alias: str = "T") -> FactorTester:
    products = [Product(name="P1", point_value=1, currency="CNY")]
    return FactorTester(products=products, alias=alias)


def test_attribute_access_forwards_to_state():
    tester = _tester()
    assert tester.products == tester.state.products
    tester.sync_signal_index = "marker"
    assert tester.state.sync_signal_index == "marker"


def test_dispatch_sift_product_matches_direct_call_semantics():
    tester = _tester()
    product = next(iter(tester.products))
    tester.dispatch("sift_product", sift_func=lambda p: p is product)
    assert tester.products == {product}


def test_dispatch_get_result_returns_same_object_as_private_method():
    tester = _tester()

    class _FakeFactor:
        pass

    factor = _FakeFactor()
    direct = tester._get_result(factor)
    via_dispatch = tester.dispatch("get_result", factor=factor)
    assert direct is via_dispatch


def test_dispatch_resolve_factor_unknown_alias_returns_none():
    tester = _tester()
    assert tester.dispatch("resolve_factor", factor_alias="nope") is None
    assert tester.resolve_factor("nope") is None


def test_backtest_dispatch_cannot_fall_back_to_factor_tester_executor():
    tester = _tester()
    with pytest.raises(RuntimeError, match="no longer owns backtest execution"):
        tester.dispatch("backtest")


def test_factor_tester_no_longer_exposes_legacy_account_state():
    tester = _tester()
    assert not hasattr(tester, "account")
    assert not hasattr(tester.state, "account")


def test_orphaned_legacy_backtest_progress_registry_stays_removed():
    assert importlib.util.find_spec("tools.factors.backtest_progress") is None
