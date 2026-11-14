"""Batch FactorExpr and incremental streaming must agree bar by bar."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
from tools.factors.adapters.alpha.refs import ColumnRef
from tools.factors.adapters.alpha.scopes.lookback import scope_bars
from tools.factors.adapters.alpha.execution.compiler import compile_incremental_factor


def _batch(expression, values):
    return expression.evaluate(
        ctx=EvaluateContext(
            products=["A"], freq=DataFreq.MIN1, cache={},
            preloaded={
                ("A", DataFreq.MIN1.name): pd.DataFrame({
                    DataColumn.CLOSE.name: values,
                }),
            },
        ),
    )


@pytest.fixture(autouse=True)
def _require_alpha_plan(monkeypatch):
    def reject_legacy_builder(*args, **kwargs):
        pytest.fail("batch/stream parity used the legacy matrix planner")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)


def _stream(expression, values, *, event_line=None):
    executor = compile_incremental_factor(
        "reconcile", expression, ("A",), source_freq=DataFreq.MIN1,
        event_line=event_line,
    )
    collection = []
    for index, value in enumerate(values):
        stamp = pd.Timestamp("2026-01-05 09:31") + pd.Timedelta(minutes=index)
        executor.on_bar(stamp, {"A": {DataColumn.CLOSE.name: float(value)}})
        collection.append(executor.on_signal(stamp)["A"])
    return np.asarray(collection, dtype=float)


@pytest.mark.parametrize(
    "build",
    [
        lambda close: close.rolling(3).mean(),
        lambda close: close.rolling(3).sum(),
        lambda close: close.rolling(3).std(),
        lambda close: close.rolling(3).min(),
        lambda close: close.rolling(3).max(),
        lambda close: close.rolling(3).median(),
        lambda close: close.rolling(3).quantile(0.25),
        lambda close: close.rolling(3).mad(),
        lambda close: close.rolling(4).skew(),
    ],
)
def test_rolling_batch_and_streaming_agree(build):
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    expression = build(ColumnRef(DataColumn.CLOSE))
    expected = _batch(expression, values).iloc[:, 0].to_numpy(dtype=float)
    actual = _stream(build(ColumnRef(DataColumn.CLOSE)), values)
    np.testing.assert_allclose(actual, expected, rtol=1e-10, atol=1e-10)


def test_scope_batch_and_streaming_agree():
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    expression = GroupByScopeExprAdapter(scope_bars(3), ColumnRef(DataColumn.CLOSE)).mean()
    expected = _batch(expression, values).iloc[:, 0].to_numpy(dtype=float)
    actual = _stream(expression, values)
    np.testing.assert_allclose(actual, expected, rtol=1e-10, atol=1e-10)


def test_default_semantics_propagate_nan_and_full_window():
    values = [1.0, np.nan, 3.0, 4.0]
    batch = ColumnRef(DataColumn.CLOSE).rolling(2).mean()
    expected = _batch(batch, values)
    actual = _stream(ColumnRef(DataColumn.CLOSE).rolling(2).mean(), values)
    np.testing.assert_allclose(actual, expected.iloc[:, 0].to_numpy(dtype=float), equal_nan=True)


def test_explicit_skip_semantics_matches_batch_and_streaming():
    from alpha.factor.semantics import NanPolicy

    values = [1.0, np.nan, 3.0, 4.0]
    expression = ColumnRef(DataColumn.CLOSE).rolling(2).semantics(
        min_periods=1, nan_policy=NanPolicy.SKIP,
    ).mean()
    expected = _batch(expression, values)
    actual = _stream(expression, values)
    np.testing.assert_allclose(actual, expected.iloc[:, 0].to_numpy(dtype=float), equal_nan=True)


def test_ema_batch_and_streaming_share_semantics():
    from alpha.factor.semantics import NanPolicy

    values = [1.0, 2.0, np.nan, 4.0]
    for semantics in (
        {},
        {"min_periods": 1, "nan_policy": NanPolicy.SKIP},
    ):
        batch_expr = ColumnRef(DataColumn.CLOSE).rolling(3).semantics(**semantics).ema()
        expected = _batch(batch_expr, values)
        stream_expr = batch_expr
        actual = _stream(stream_expr, values)
        np.testing.assert_allclose(
            actual, expected.iloc[:, 0].to_numpy(dtype=float), equal_nan=True,
        )
