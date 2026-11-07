from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tools.data.types import DataFreq
from tools.factors.expr import ConstExpr, FactorExpr
from tools.factors.evaluation.timeline import build_panel_timeline
from tools.factors.expr.core import EvaluateContext
from tools.factors.adapters.shift import ShiftOp
from tools.factors.adapters.rolling_builder import RollingBuilderAdapter


class _Product:
    def __init__(self, name: str, day_periods: int = 240):
        self.name = name
        self.MIN1 = type("_Meta", (), {"day_periods": day_periods})()

    def __repr__(self):
        return self.name


class _FrameInput(FactorExpr):
    _rust_frame_input = True

    def __init__(self, frame: pd.DataFrame):
        self.frame = frame

    def _structural_key(self):
        return (
            "SessionAwareFrameInput", tuple(self.frame.columns),
            tuple(map(str, self.frame.index)),
            tuple(map(str, self.frame.dtypes)),
            self.frame.to_numpy().tobytes(),
        )


def _timeline(data, products):
    preloaded = {
        (product, "MIN1"): data.loc[data[product].notna(), [product]].rename(columns={product: "CLOSE"})
        for product in products
    }
    return build_panel_timeline(products, DataFreq.MIN1, preloaded)


def _evaluate(expression, products, *, freq=DataFreq.MIN1, timeline=None):
    return expression.evaluate(ctx=EvaluateContext(
        products=products,
        freq=freq,
        cache={},
        panel_timeline=timeline,
    ))


def _mean(data, products, window):
    # These cases assert explicit warm-up behavior; make partial periods part
    # of the expression contract instead of relying on a hidden default.
    expression = RollingBuilderAdapter(_FrameInput(data), ConstExpr(window)).semantics(
        min_periods=1,
    )
    return _evaluate(expression.mean(), products, timeline=_timeline(data, products))


def test_same_observed_slots_rolling_matches_master_path():
    left = _Product("left")
    right = _Product("right")
    index = pd.to_datetime(["2026-05-25 09:00", "2026-05-25 09:01", "2026-05-25 09:02"])
    data = pd.DataFrame({left: [1.0, 2.0, 3.0], right: [10.0, 20.0, 30.0]}, index=index)

    result = _mean(data, [left, right], 2)

    pd.testing.assert_frame_equal(result, data.rolling(2, min_periods=1).mean())


def test_numeric_string_window_uses_current_frequency_bar_count():
    product = _Product("p")
    index = pd.to_datetime(["2026-05-25 09:00", "2026-05-25 09:01", "2026-05-25 09:02"])
    data = pd.DataFrame({product: [1.0, 2.0, 3.0]}, index=index)

    result = _mean(data, [product], "2")

    pd.testing.assert_frame_equal(result, data.rolling(2, min_periods=1).mean())


def test_numeric_window_requires_resolved_frequency():
    product = _Product("p")
    data = pd.DataFrame({product: [1.0, 2.0, 3.0]})

    with pytest.raises(ValueError, match="裸数字滚动窗口需要先解析数据频率"):
        _evaluate(
            RollingBuilderAdapter(_FrameInput(data), ConstExpr("2")).mean(),
            [product], freq=None,
        )


def test_shift_zero_is_current_bar_not_invalid_window():
    product = _Product("p")
    data = pd.DataFrame({product: [1.0, 2.0, 3.0]})

    result = _evaluate(ShiftOp("shift", ConstExpr(0), _FrameInput(data)), [product])

    pd.testing.assert_frame_equal(result, data)


def test_shift_negative_bar_count_is_forward_shift():
    product = _Product("p")
    data = pd.DataFrame({product: [1.0, 2.0, 3.0]})

    result = _evaluate(ShiftOp("shift", ConstExpr(-1), _FrameInput(data)), [product])

    pd.testing.assert_frame_equal(result, data.shift(-1))


def test_async_rolling_skips_rows_absent_from_initial_observed_mask():
    short = _Product("short")
    long = _Product("long")
    index = pd.to_datetime(["2026-05-25 09:00", "2026-05-25 09:01", "2026-05-25 09:02"])
    data = pd.DataFrame({short: [1.0, np.nan, 9.0], long: [10.0, 11.0, 12.0]}, index=index)

    result = _mean(data, [short, long], 2)

    assert result.loc[index[2], short] == 5.0
    assert np.isnan(result.loc[index[1], short])
    assert result.loc[index[2], long] == 11.5


def test_async_mixed_window_groups_each_products_resolved_periods():
    short = _Product("short", day_periods=2)
    long = _Product("long", day_periods=3)
    index = pd.to_datetime(
        ["2026-05-25 09:00", "2026-05-25 09:01", "2026-05-25 09:02",
         "2026-05-26 09:00", "2026-05-26 09:01", "2026-05-26 09:02"]
    )
    data = pd.DataFrame({
        short: [1.0, 3.0, np.nan, 5.0, 7.0, np.nan],
        long: [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
    }, index=index)

    result = _mean(data, [short, long], pd.Timedelta(days=1, minutes=1))

    assert result.loc[index[4], short] == 5.0
    assert result.loc[index[5], long] == 45.0
    assert np.isnan(result.loc[index[5], short])


def test_async_rolling_argmin_uses_compacted_matrix():
    short = _Product("short")
    long = _Product("long")
    index = pd.to_datetime(["2026-05-25 09:00", "2026-05-25 09:01", "2026-05-25 09:02"])
    data = pd.DataFrame({short: [5.0, np.nan, 1.0], long: [8.0, 4.0, 3.0]}, index=index)

    result = _evaluate(
        RollingBuilderAdapter(_FrameInput(data), ConstExpr(2)).argmin_raw(),
        [short, long], timeline=_timeline(data, [short, long]),
    )

    assert result.loc[index[2], short] == 1.0


def test_bars_rejects_async_day_window():
    short = _Product("short", day_periods=2)
    long = _Product("long", day_periods=3)
    index = pd.to_datetime(["2026-05-25 09:00"])
    data = pd.DataFrame({short: [1.0], long: [2.0]}, index=index)
    timeline = _timeline(data, [short, long])

    with pytest.raises(ValueError, match="scalar bar count"):
        _evaluate(
            RollingBuilderAdapter(_FrameInput(data), ConstExpr(pd.Timedelta(days=1))).bars,
            [short, long], timeline=timeline,
        )
