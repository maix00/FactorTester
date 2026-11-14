"""Window metadata and causal interval counts must survive both compilers."""
import numpy as np
import pandas as pd

from tools.data.types import DataFreq
from tools.factors import interval_bars, window_bars
from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.planning.batch import evaluate_alpha_batch_plan
from tools.factors.adapters.alpha.planning.incremental import compile_alpha_incremental


def context():
    index = pd.to_datetime([0, 1, 2, 3, 4], unit="ns")
    return EvaluateContext(products=["A"], freq=DataFreq.MIN1,
                           preloaded={("A", "MIN1"): pd.DataFrame(index=index)}, cache={})


def test_window_count_is_a_standalone_rust_leaf(monkeypatch):
    expression = window_bars("30m")
    spec = alpha_plan_spec(expression, source_freq=DataFreq.MIN1, products=("A",))
    assert spec is not None
    executor = compile_alpha_incremental({"n": expression}, ("A",), source_freq=DataFreq.MIN1)
    executor.on_bar(pd.Timestamp(1), {"A": {}})
    assert executor.on_signal(pd.Timestamp(1))["n"]["A"] == 30

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError("window count used the legacy batch builder")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)
    result = evaluate_alpha_batch_plan([expression], context())
    assert result is not None
    np.testing.assert_array_equal(result[0]["A"], 30)


def test_window_count_is_product_specific_in_alpha_plan(monkeypatch):
    from types import SimpleNamespace

    class Product:
        def __init__(self, day_periods):
            self.MIN1 = SimpleNamespace(day_periods=day_periods)

    products = (Product(2), Product(3))
    index = pd.to_datetime([0, 1, 2], unit="ns")
    ctx = EvaluateContext(
        products=products, freq=DataFreq.MIN1,
        preloaded={
            (product, "MIN1"): pd.DataFrame(index=index)
            for product in products
        },
        cache={},
    )

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError("product-specific window count used the legacy batch builder")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)
    result = evaluate_alpha_batch_plan([window_bars("1d")], ctx)

    assert result is not None
    np.testing.assert_array_equal(result[0][products[0]], [2.0, 2.0, 2.0])
    np.testing.assert_array_equal(result[0][products[1]], [3.0, 3.0, 3.0])


def test_interval_counts_are_causal_inclusive_and_match_incremental_rust(monkeypatch):
    expression = interval_bars(1, 3)
    expected = [0, 1, 2, 3, 3]
    ctx = context()

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError("interval bar count used the legacy batch builder")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)
    result = evaluate_alpha_batch_plan([expression], ctx)
    assert result is not None
    np.testing.assert_array_equal(result[0]["A"], expected)
    executor = compile_alpha_incremental({"n": expression}, ("A",), source_freq=DataFreq.MIN1)
    actual = []
    for timestamp in ctx.preloaded[("A", "MIN1")].index:
        executor.on_bar(timestamp, {"A": {}})
        actual.append(executor.on_signal(timestamp)["n"]["A"])
    np.testing.assert_array_equal(actual, expected)


def test_interval_counts_do_not_count_union_padding(monkeypatch):
    ctx = context()
    ctx = ctx._replace(products=["A", "B"])
    ctx.preloaded[("B", "MIN1")] = ctx.preloaded[("A", "MIN1")].iloc[[0, 2, 4]]

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError("interval bar count used the legacy batch builder")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)
    result = evaluate_alpha_batch_plan([interval_bars(1, 3)], ctx)
    assert result is not None
    np.testing.assert_allclose(result[0]["B"], [0, np.nan, 1, np.nan, 1], equal_nan=True)
