"""``groupby_scope`` aggregates inside a lookback partition (当日／会话／每 K 根).

Unlike ``rolling(K)``, which slides a fixed-length window and therefore reaches
across the trading-day boundary, these kernels use only the current partition up
to and including the current bar.  At 1-minute frequency with 255 bars per day,
``rolling('1d')`` is "the last 255 bars", not "today".
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
from tools.factors.adapters.alpha.refs import ColumnRef, ConstExpr
from tools.factors.adapters.alpha.scopes.lookback import scope_bars, scope_trading_day
from tools.factors.adapters.alpha.inputs.timeline import PanelTimeline

BARS_PER_DAY = 255


def _two_days(values: np.ndarray) -> tuple[pd.DatetimeIndex, pd.DataFrame]:
    """Two trading days of 1-minute bars, 255 bars each (T 合约节奏)."""
    index = pd.date_range(
        "2026-01-05 09:31", periods=BARS_PER_DAY, freq="min",
    ).append(pd.date_range("2026-01-06 09:31", periods=BARS_PER_DAY, freq="min"))
    return index, pd.DataFrame({"A": values}, index=index)


def _ctx(index: pd.Index, values: np.ndarray | None = None) -> EvaluateContext:
    timeline = PanelTimeline(
        index=index,
        products=("A",),
        trading_days=pd.Index(pd.DatetimeIndex(index).normalize(), name="DAY1"),
        observed_mask=pd.DataFrame(True, index=index, columns=("A",)),
        same_session=True,
    )
    return EvaluateContext(
        products=("A",), freq=DataFreq.MIN1,
        preloaded={("A", DataFreq.MIN1.name): pd.DataFrame(
            {DataColumn.CLOSE.name: values}, index=index,
        )} if values is not None else {},
        cache={}, panel_timeline=timeline,
    )


@pytest.fixture(autouse=True)
def _reject_legacy_batch_planner(monkeypatch):
    def reject(*_args, **_kwargs):
        raise AssertionError("group scope evaluation entered the legacy planner")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder", reject, raising=False)


def _daily_values() -> np.ndarray:
    day_one = np.arange(BARS_PER_DAY, dtype=float)
    day_two = np.arange(BARS_PER_DAY, dtype=float) + 1000.0
    return np.r_[day_one, day_two]


def test_morning_mean_uses_only_the_current_trading_day():
    """当日午前均值 = 当日前 120 根；rolling('1d') 会混入前一交易日。"""
    index, frame = _two_days(_daily_values())
    values = frame["A"].to_numpy()
    ctx = _ctx(index, values)
    data = ColumnRef(DataColumn.CLOSE)

    # 观察时点为第二日第 201 根（14:21）
    target = BARS_PER_DAY + 200
    grouped = GroupByScopeExprAdapter(scope_trading_day(), data).truncate(0, 119).mean()
    got = grouped.evaluate(ctx=ctx)["A"].iloc[target]
    expected = float(np.mean(np.arange(120, dtype=float) + 1000.0))
    assert got == expected, f"当日午前均值应为 {expected}，实际 {got}"

    # 固定 255 根尾窗在同一时点会混入前一交易日：手算该窗口前 120 根均值作对照
    values = _daily_values()
    window = values[target - BARS_PER_DAY + 1: target + 1]
    crossed = float(np.mean(window[:120]))
    assert crossed != got, "rolling 式尾窗与 groupby_scope 在跨日边界上必须不同"
    # 该窗口里确实有跨日观测，证明这不是等价实现
    assert int(np.sum(window[:120] < 1000.0)) == 54


def test_partitions_do_not_cross_group_boundaries():
    """scope_bars(5) 每 5 根一组、不重叠；第 7 根处与 rolling(5) 不同。"""
    values = np.arange(20, dtype=float)
    index, frame = _two_days(np.r_[values, np.full(BARS_PER_DAY * 2 - len(values), np.nan)])
    values = frame["A"].to_numpy()
    ctx = _ctx(index, values)
    data = ColumnRef(DataColumn.CLOSE)

    grouped = GroupByScopeExprAdapter(scope_bars(5), data).mean().evaluate(ctx=ctx)["A"]
    sliding = data.rolling(5).mean().evaluate(ctx=ctx)["A"]

    # 第 7 根（0-based）= 第二组第 3 根：组内 [5,6,7] 均值 = 6
    assert grouped.iloc[7] == 6.0, f"组内累计应为 6，实际 {grouped.iloc[7]}"
    # 滑动窗口 [3,4,5,6,7] 均值 = 5
    assert sliding.iloc[7] == 5.0
    assert grouped.iloc[7] != sliding.iloc[7]


def test_aggregation_is_causal():
    """改动未来根不得改变历史输出。"""
    index, frame = _two_days(_daily_values())
    values = frame["A"].to_numpy()
    ctx = _ctx(index, values)
    target = BARS_PER_DAY + 200

    before = GroupByScopeExprAdapter(
        scope_trading_day(), ColumnRef(DataColumn.CLOSE),
    ).argmax().evaluate(ctx=ctx)
    mutated = frame.copy()
    mutated.iloc[-1, 0] = -1e9           # 改动当日最后一根（使其不再是最优）
    after = GroupByScopeExprAdapter(
        scope_trading_day(), ColumnRef(DataColumn.CLOSE),
    ).argmax().evaluate(ctx=_ctx(index, mutated["A"].to_numpy()))

    np.testing.assert_allclose(before["A"].iloc[: BARS_PER_DAY + 1],
                               after["A"].iloc[: BARS_PER_DAY + 1], equal_nan=True)
    assert after["A"].iloc[-1] != before["A"].iloc[-1] or before["A"].iloc[-1] != before["A"].iloc[target], \
        "未来根变化应改变其后的取值"


def test_argmax_normalisation_matches_rolling_convention():
    """0 = 最新、1 = 组内最早，与 rolling().argmax() 的方向一致。"""
    index, frame = _two_days(_daily_values())
    values = frame["A"].to_numpy()
    ctx = _ctx(index, values)
    data = ColumnRef(DataColumn.CLOSE)

    series = GroupByScopeExprAdapter(scope_trading_day(), data).argmax().evaluate(ctx=ctx)["A"]
    # 单调递增：最大值始终是当前根 → 归一化位置恒为 0
    assert series.iloc[BARS_PER_DAY - 1] == 0.0
    assert series.iloc[-1] == 0.0
    # 单调递减时最大值是组内最早根 → 1
    falling, fall_frame = _two_days(-_daily_values())
    fall = GroupByScopeExprAdapter(
        scope_trading_day(), ColumnRef(DataColumn.CLOSE),
    ).argmax().evaluate(
        ctx=_ctx(falling, fall_frame["A"].to_numpy()),
    )["A"]
    assert fall.iloc[BARS_PER_DAY - 1] == 1.0


def test_quantile_and_truncate_bounds():
    index, frame = _two_days(_daily_values())
    values = frame["A"].to_numpy()
    ctx = _ctx(index, values)
    data = ColumnRef(DataColumn.CLOSE)

    quantile = GroupByScopeExprAdapter(scope_trading_day(), data).quantile(
        ConstExpr(0.5),
    ).evaluate(ctx=ctx)["A"]
    # 当日中位数：第 k 根的组内中位数位于 [1000, 1000+k] 的中位
    assert quantile.iloc[BARS_PER_DAY] == 1000.0
    assert quantile.iloc[BARS_PER_DAY + 2] == 1001.0


def test_alpha_scope_mad_runs_through_the_alpha_batch_plan():
    index, frame = _two_days(np.arange(BARS_PER_DAY * 2, dtype=float))
    ctx = _ctx(index, frame["A"].to_numpy())
    result = GroupByScopeExprAdapter(
        scope_bars(3), ColumnRef(DataColumn.CLOSE),
    ).mad().evaluate(ctx=ctx)
    np.testing.assert_allclose(result["A"].iloc[:6], [0.0, 0.5, 1.0, 0.0, 0.5, 1.0])


def test_arg_extreme_rust_batch_matches_scalar_oracle(monkeypatch):
    """公开 Alpha/Rust 表达式入口对账独立标量 oracle。"""
    from tests.factors._scope_extrema_oracle import _prefix_arg_extreme_loop
    from alpha.factor.semantics import NanPolicy

    index, _ = _two_days(np.zeros(BARS_PER_DAY * 2))
    values = np.resize(
        np.array([1.0, 5.0, 5.0, 2.0, 5.0, 0.0, 3.0, 3.0, 4.0, 4.0, 9.0, 9.0]), len(index)
    ).astype(float)
    values[0] = np.nan
    values[BARS_PER_DAY] = np.nan
    values[BARS_PER_DAY + 7] = np.nan
    values[-1] = np.nan
    index, frame = _two_days(values)
    ctx = _ctx(index, values)
    data = ColumnRef(DataColumn.CLOSE)

    def reject_legacy_builder(*_args, **_kwargs):
        raise AssertionError("group scope truncation entered the legacy planner")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)

    cases = [
        (op, scope, start, end)
        for op in ("argmax", "argmin")
        for scope in (scope_trading_day(), scope_bars(5))
        for start, end in ((0, None), (0, 119), (3, 40), (0, 0))
    ]
    for op, scope, start, end in cases:
        grouped = GroupByScopeExprAdapter(
            scope, data, min_periods=1, nan_policy=NanPolicy.SKIP,
        ).truncate(start, end)
        aggregate = getattr(grouped, op)()
        vectorised = aggregate.evaluate(ctx=ctx)["A"].to_numpy(dtype=float)
        per_bar = np.full(len(frame), np.nan)
        width = BARS_PER_DAY if scope.kind == "trading_day" else 5
        for base in range(0, len(frame), width):
            group = values[base:base + width]
            if start >= len(group):
                continue
            per_bar[base:base + len(group)] = _prefix_arg_extreme_loop(group, op, start, end)
        label = f"{op}/trunc({start},{end})"
        assert np.array_equal(np.isnan(vectorised), np.isnan(per_bar)), label
        np.testing.assert_allclose(
            vectorised[~np.isnan(vectorised)], per_bar[~np.isnan(per_bar)],
            rtol=1e-12, atol=1e-12, err_msg=label,
        )
