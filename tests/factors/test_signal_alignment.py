from __future__ import annotations

import numpy as np
import pandas as pd

from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.authoring import (
    ColumnRef,
    SignalAlign,
)
from tools.factors.adapters.alpha.inputs.timeline import PanelTimeline


def _context(index: pd.Index, **columns: list[float]) -> EvaluateContext:
    return EvaluateContext(
        products=["A"],
        freq=DataFreq.MIN1,
        cache={},
        preloaded={
            ("A", DataFreq.MIN1.name): pd.DataFrame(columns, index=index),
        },
    )


def test_nested_signal_align_carries_only_formed_values_onto_finer_timeline():
    idx = pd.date_range("2026-01-01 09:01", periods=4, freq="min", name="1m")
    expr = SignalAlign(ColumnRef(DataColumn.CLOSE), "2m") + ColumnRef(DataColumn.HIGH)

    result = expr.evaluate(
        ctx=_context(idx, CLOSE=[1.0, 2.0, 3.0, 4.0], HIGH=[10.0, 20.0, 30.0, 40.0]),
    )

    assert result.index.equals(idx)
    np.testing.assert_allclose(
        result["A"].to_numpy(),
        [np.nan, 22.0, 32.0, 44.0],
        equal_nan=True,
    )


def test_outer_finer_signal_align_carries_nested_signal_on_panel_timeline():
    idx = pd.date_range("2026-01-01 09:01", periods=4, freq="min", name="1m")
    timeline = PanelTimeline(
        index=idx,
        products=("A",),
        trading_days=pd.Index(idx.normalize(), name="DAY1"),
        observed_mask=pd.DataFrame(True, index=idx, columns=["A"]),
        same_session=True,
    )
    expr = SignalAlign(SignalAlign(ColumnRef(DataColumn.CLOSE), "2m"), "1m")

    result = expr.evaluate(
        ctx=_context(idx, CLOSE=[1.0, 2.0, 3.0, 4.0])._replace(panel_timeline=timeline),
    )

    np.testing.assert_allclose(
        result["A"].to_numpy(),
        [np.nan, 2.0, 2.0, 4.0],
        equal_nan=True,
    )


def test_outer_signal_align_uses_its_own_grid_after_nested_signal_hold(monkeypatch):
    idx = pd.date_range("2026-01-01 09:01", periods=6, freq="min", name="1m")
    timeline = PanelTimeline(
        index=idx,
        products=("A",),
        trading_days=pd.Index(idx.normalize(), name="DAY1"),
        observed_mask=pd.DataFrame(True, index=idx, columns=["A"]),
        same_session=True,
    )
    expr = SignalAlign(SignalAlign(ColumnRef(DataColumn.CLOSE), "2m"), "3m")

    def reject_legacy_builder(*_args, **_kwargs):
        raise AssertionError("SignalAlign entered the legacy matrix builder")

    from tools.factors.adapters.alpha.planning import batch as alpha_batch_plan
    monkeypatch.setattr(alpha_batch_plan, "_PlanBuilder", reject_legacy_builder, raising=False)

    result = expr.evaluate(
        ctx=_context(idx, CLOSE=[1.0, 2.0, 3.0, 4.0, 5.0, 6.0])._replace(panel_timeline=timeline),
    )

    assert list(result.index.get_level_values("_SIGNAL@MIN3")) == [idx[2], idx[5]]
    assert list(result["A"]) == [2.0, 6.0]


def test_two_nested_signal_frequencies_use_the_finer_signal_timeline():
    idx = pd.date_range("2026-01-01 09:01", periods=6, freq="min", name="1m")
    expr = SignalAlign(ColumnRef(DataColumn.CLOSE), "2m") + SignalAlign(
        ColumnRef(DataColumn.HIGH), "3m",
    )

    result = expr.evaluate(
        ctx=_context(
            idx,
            CLOSE=[1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
            HIGH=[10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        ),
    )

    assert list(result.index.get_level_values("_SIGNAL@MIN2")) == [
        idx[1], idx[3], idx[5],
    ]
    np.testing.assert_allclose(
        result["A"].to_numpy(),
        [np.nan, 34.0, 66.0],
        equal_nan=True,
    )


def test_daily_signal_align_waits_for_frozen_scope_close_in_batch_and_incremental_modes():
    from types import SimpleNamespace

    from alpha.factor import TradingSession, scope_trading_day

    times = pd.date_range("2026-01-05 09:30", periods=5, freq="min")
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    session = TradingSession(times[0].value, times[-1].value, "2026-01-05")
    expression = SignalAlign(
        ColumnRef(DataColumn.CLOSE),
        "1D",
        scope=scope_trading_day((session,)),
        partial="emit",
    )

    for prefix_size in range(1, len(times)):
        prefix = expression.evaluate(ctx=_context(
            times[:prefix_size], CLOSE=values[:prefix_size],
        ))
        assert prefix.empty

    batch = expression.evaluate(ctx=_context(times, CLOSE=values))
    assert list(batch.index) == [times[-1]]
    assert batch.iloc[-1, 0] == values[-1]

    executor = expression.compile_incremental(
        factor_alias="daily_close_signal",
        products=("A",),
        source_freq=DataFreq.MIN1,
        session_calendar=SimpleNamespace(sessions=(session,), timezone=None),
        execution_mode="live",
    )
    streamed = []
    for timestamp, value in zip(times, values, strict=True):
        executor.on_bar(timestamp, {"A": {DataColumn.CLOSE.name: value}})
        streamed.append(executor.on_signal(timestamp)["A"])
    np.testing.assert_equal(streamed, [np.nan, np.nan, np.nan, np.nan, values[-1]])


def test_daily_basepoint_signal_align_matches_incremental_rust_without_lookahead():
    from datetime import date
    from types import SimpleNamespace

    from alpha.factor import TradingSession, scope_trading_day

    timezone = "Asia/Shanghai"
    times = pd.date_range(
        "2026-01-05 09:30", periods=6, freq="min", tz=timezone,
    )
    session = TradingSession(
        times[0].tz_convert("UTC").value,
        times[-1].tz_convert("UTC").value,
        date(2026, 1, 5),
    )
    calendar = SimpleNamespace(sessions=(session,), timezone=timezone)
    values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]

    def make_expression(basepoint, include_current, partial):
        return SignalAlign(
            ColumnRef(DataColumn.CLOSE),
            "1D",
            scope=scope_trading_day((session,)),
            daily_basepoint="09:32:00",
            basepoint=basepoint,
            include_current=include_current,
            partial=partial,
        )

    for basepoint in ("first", "last"):
        for include_current in (True, False):
            for partial in ("drop", "emit"):
                expression = make_expression(basepoint, include_current, partial)

                def batch(sample_values, expr=expression):
                    return expr.evaluate(ctx=EvaluateContext(
                        products=("A",),
                        freq=DataFreq.MIN1,
                        preloaded={
                            "A": pd.DataFrame(
                                {DataColumn.CLOSE.name: sample_values},
                                index=times[:len(sample_values)],
                            ),
                        },
                    ))

                def replay(sample_values, execution_mode, expr=expression):
                    executor = expr.compile_incremental(
                        factor_alias="daily_basepoint_signal",
                        products=("A",),
                        source_freq=DataFreq.MIN1,
                        session_calendar=calendar,
                        execution_mode=execution_mode,
                    )
                    output = []
                    for timestamp, value in zip(times, sample_values, strict=True):
                        executor.on_bar(timestamp, {"A": {"CLOSE": value}})
                        output.append(executor.on_signal(timestamp)["A"])
                    return np.asarray(output)

                complete = batch(values)
                expected = complete["A"].reindex(times, method="ffill").to_numpy()
                backtest = replay(values, "backtest")
                live = replay(values, "live")
                np.testing.assert_equal(backtest, expected)
                np.testing.assert_equal(live, expected)

                for prefix_size in range(1, len(times)):
                    cutoff = times[prefix_size - 1]
                    expected_prefix = complete.loc[complete.index <= cutoff]
                    changed_future = [
                        *values[:prefix_size],
                        *[
                            1_000_000.0 + index
                            for index in range(len(times) - prefix_size)
                        ],
                    ]
                    changed_batch = batch(changed_future)
                    pd.testing.assert_frame_equal(
                        changed_batch.loc[changed_batch.index <= cutoff],
                        expected_prefix,
                    )
                    for mode, stream in (("backtest", backtest), ("live", live)):
                        np.testing.assert_equal(
                            stream[:prefix_size], replay(changed_future, mode)[:prefix_size],
                            err_msg=f"future bars changed {mode} daily output at {cutoff}",
                        )
