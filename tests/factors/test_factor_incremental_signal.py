"""SignalAlign batch and incremental contracts in TradeResearch."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.factors._incremental_support import (
    batch_eval as _batch_eval,
)
from tests.factors._incremental_support import (
    live_eval as _live_eval,
)
from tests.factors._incremental_support import (
    panel as _panel,
)
from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.columns import CLOSE
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.authoring import (
    ColumnRef,
    SignalAlign,
)


def test_incremental_nested_signal_align_holds_last_formed_value():
    expr = SignalAlign(CLOSE, "2m") + CLOSE
    executor = expr.compile_incremental(
        factor_alias="nested_signal_hold",
        products=("P1",),
        source_freq=DataFreq.MIN1,
    )

    observed = []
    for minute, close in enumerate([1.0, 2.0, 3.0, 4.0], start=1):
        timestamp = pd.Timestamp(f"2024-01-01 09:0{minute}:00")
        executor.on_bar(timestamp, {"P1": {"CLOSE": close}})
        observed.append(executor.on_signal(timestamp)["P1"])

    np.testing.assert_allclose(
        observed,
        [np.nan, 4.0, 5.0, 8.0],
        equal_nan=True,
    )

@pytest.mark.parametrize("basepoint", ["first", "last"])
@pytest.mark.parametrize("include_current", [True, False])
@pytest.mark.parametrize("partial", ["drop", "emit"])
def test_clock_anchored_signal_batch_and_live_modes_stay_causal(
    basepoint, include_current, partial,
):
    from datetime import date
    from types import SimpleNamespace

    from alpha.factor import TradingSession

    timezone = "Asia/Shanghai"
    times = pd.date_range("2026-01-05 09:30", periods=6, freq="min", tz=timezone)
    start = times[0].tz_convert("UTC")
    end = times[-1].tz_convert("UTC")
    calendar = SimpleNamespace(
        sessions=(TradingSession(start.value, end.value, date(2026, 1, 5)),),
        timezone=timezone,
    )
    raw = ColumnRef(DataColumn.CLOSE)
    expression = SignalAlign(
        raw, "2min", scope_anchor="09:32:00", basepoint=basepoint,
        include_current=include_current, partial=partial,
    ) + raw

    def replay(values: list[float], execution_mode: str) -> np.ndarray:
        executor = expression.compile_incremental(
            factor_alias="clock_signal",
            products=("P1",),
            source_freq=DataFreq.MIN1,
            session_calendar=calendar,
            execution_mode=execution_mode,
        )
        observed = []
        for timestamp, value in zip(times, values, strict=True):
            executor.on_bar(timestamp, {"P1": {"CLOSE": value}})
            observed.append(executor.on_signal(timestamp)["P1"])
        return np.asarray(observed, dtype=float)

    def batch(values: list[float]) -> pd.DataFrame:
        return expression.evaluate(ctx=EvaluateContext(
            products=("P1",),
            freq=DataFreq.MIN1,
            preloaded={
                "P1": pd.DataFrame(
                    {DataColumn.CLOSE.name: values},
                    index=times[:len(values)],
                ),
            },
        ))

    values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]
    live = replay(values, "live")
    backtest = replay(values, "backtest")
    complete = batch(values)

    np.testing.assert_equal(live, backtest)
    np.testing.assert_equal(
        live,
        complete["P1"].reindex(times, method="ffill").to_numpy(),
    )
    if basepoint == "first" and not include_current:
        # Each first sample in this fixture is stamped exactly on its target;
        # strict sampling excludes it, so the expected result is NaN.
        assert np.isnan(live).all()
    else:
        assert np.isfinite(live).any()
    for prefix_size in range(1, len(times) + 1):
        cutoff = times[prefix_size - 1]
        prefix = batch(values[:prefix_size])
        expected_prefix = complete.loc[complete.index <= cutoff]
        pd.testing.assert_frame_equal(prefix, expected_prefix)

        if prefix_size < len(times):
            changed_future = [
                *values[:prefix_size],
                *[300.0 + i for i in range(len(times) - prefix_size)],
            ]
            perturbed = batch(changed_future)
            pd.testing.assert_frame_equal(
                perturbed.loc[perturbed.index <= cutoff], expected_prefix,
            )
            changed_live = replay(changed_future, "live")
            np.testing.assert_equal(live[:prefix_size], changed_live[:prefix_size])

@pytest.mark.parametrize("scope_anchor", ["start", "end"])
@pytest.mark.parametrize("basepoint", ["first", "last"])
@pytest.mark.parametrize("include_current", [True, False])
@pytest.mark.parametrize("partial", ["drop", "emit"])
def test_trade_research_signal_align_options_stay_causal_in_rust_modes(
    scope_anchor, basepoint, include_current, partial,
):
    from alpha.factor import TradingSession
    from alpha.factor import scope_session as alpha_scope_session

    times = pd.date_range("2026-01-05 09:30", periods=6, freq="min")
    values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]
    session = TradingSession(times[0].value, times[-1].value)
    expression = SignalAlign(
        ColumnRef(DataColumn.CLOSE),
        "2min",
        scope=alpha_scope_session((session,)),
        scope_anchor=scope_anchor,
        basepoint=basepoint,
        include_current=include_current,
        partial=partial,
    )

    def batch(sample_values):
        return expression.evaluate(ctx=EvaluateContext(
            products=("P1",),
            freq=DataFreq.MIN1,
            preloaded={
                "P1": pd.DataFrame(
                    {DataColumn.CLOSE.name: sample_values},
                    index=times[:len(sample_values)],
                ),
            },
        ))

    complete = batch(values)
    batch_asof = complete["P1"].reindex(times, method="ffill").to_numpy()
    def replay(samples, execution_mode):
        executor = expression.compile_incremental(
            factor_alias="signal_align_options",
            products=("P1",),
            source_freq=DataFreq.MIN1,
            execution_mode=execution_mode,
        )
        output = []
        for timestamp, value in zip(times, samples, strict=True):
            executor.on_bar(timestamp, {"P1": {DataColumn.CLOSE.name: value}})
            output.append(executor.on_signal(timestamp)["P1"])
        return np.asarray(output)

    changed_future = [*values[:3], 1_000_000.0, 1_000_001.0, 1_000_002.0]
    streamed_modes = {}
    for execution_mode in ("backtest", "live"):
        stream = replay(values, execution_mode)
        streamed_modes[execution_mode] = stream
        np.testing.assert_equal(stream, batch_asof)
        changed_stream = replay(changed_future, execution_mode)
        np.testing.assert_equal(
            stream[:3], changed_stream[:3],
            err_msg=f"future bars changed {execution_mode} signal output",
        )
    np.testing.assert_equal(
        streamed_modes["backtest"], streamed_modes["live"],
    )

    for prefix_size in range(1, len(times) + 1):
        cutoff = times[prefix_size - 1]
        prefix = batch(values[:prefix_size])
        expected_prefix = complete.loc[complete.index <= cutoff]
        pd.testing.assert_frame_equal(prefix, expected_prefix)

        prefix_with_changed_future = [
            *values[:prefix_size],
            *[1_000_000.0 + i for i in range(len(times) - prefix_size)],
        ]
        perturbed = batch(prefix_with_changed_future)
        pd.testing.assert_frame_equal(
            perturbed.loc[perturbed.index <= cutoff], expected_prefix,
        )
        for execution_mode, stream in streamed_modes.items():
            changed_stream = replay(prefix_with_changed_future, execution_mode)
            np.testing.assert_equal(
                stream[:prefix_size], changed_stream[:prefix_size],
                err_msg=(
                    f"future bars changed {execution_mode} output at prefix "
                    f"{prefix_size}"
                ),
            )


@pytest.mark.parametrize("scope_anchor", ["start", "end"])
@pytest.mark.parametrize("basepoint", ["first", "last"])
@pytest.mark.parametrize("include_current", [True, False])
@pytest.mark.parametrize("partial", ["drop", "emit"])
def test_observed_gap_signal_options_stay_causal_in_rust_modes(
    scope_anchor, basepoint, include_current, partial,
):
    from alpha.factor import TradingSession
    from alpha.factor import scope_session as alpha_scope_session

    times = pd.to_datetime([
        "2026-01-05 09:00", "2026-01-05 09:01", "2026-01-05 09:02",
        "2026-01-05 12:00", "2026-01-05 12:01", "2026-01-05 12:02",
        "2026-01-05 12:03", "2026-01-05 12:04", "2026-01-05 12:05",
    ])
    values = [10.0 * index for index in range(1, len(times) + 1)]
    session = TradingSession(times[0].value, times[-1].value)
    expression = SignalAlign(
        ColumnRef(DataColumn.CLOSE),
        "2min",
        scope=alpha_scope_session((session,)),
        scope_anchor=scope_anchor,
        basepoint=basepoint,
        include_current=include_current,
        partial=partial,
        end_session_skip=True,
        end_session_gap=pd.Timedelta("2h50m"),
    )

    from tools.factors.adapters.alpha.planning.incremental import shared_factor_plan_spec

    spec, _ = shared_factor_plan_spec(
        {"signal": expression}, ("P1",), source_freq=DataFreq.MIN1,
    )
    signal_node = spec["nodes"][spec["outputs"][0]]
    assert signal_node["kind"] == "signal"
    assert signal_node["observed_period"] == 2
    assert signal_node["gap_ns"] == pd.Timedelta("2h50m").value

    def batch(sample_values):
        return expression.evaluate(ctx=EvaluateContext(
            products=("P1",),
            freq=DataFreq.MIN1,
            preloaded={
                "P1": pd.DataFrame(
                    {DataColumn.CLOSE.name: sample_values},
                    index=times[:len(sample_values)],
                ),
            },
        ))

    def replay(samples, execution_mode):
        executor = expression.compile_incremental(
            factor_alias="observed_gap_signal_options",
            products=("P1",),
            source_freq=DataFreq.MIN1,
            execution_mode=execution_mode,
        )
        output = []
        for timestamp, value in zip(times, samples, strict=True):
            executor.on_bar(timestamp, {"P1": {DataColumn.CLOSE.name: value}})
            output.append(executor.on_signal(timestamp)["P1"])
        return np.asarray(output)

    complete = batch(values)
    batch_asof = complete["P1"].reindex(times, method="ffill").to_numpy()
    streams = {}
    for execution_mode in ("backtest", "live"):
        stream = replay(values, execution_mode)
        streams[execution_mode] = stream
        np.testing.assert_equal(stream, batch_asof)

    np.testing.assert_equal(streams["backtest"], streams["live"])

    for prefix_size in range(1, len(times)):
        cutoff = times[prefix_size - 1]
        expected = complete.loc[complete.index <= cutoff]
        pd.testing.assert_frame_equal(
            batch(values[:prefix_size]), expected,
        )
        changed_future = [
            *values[:prefix_size],
            *[1_000_000.0 + index for index in range(len(times) - prefix_size)],
        ]
        perturbed = batch(changed_future)
        pd.testing.assert_frame_equal(
            perturbed.loc[perturbed.index <= cutoff], expected,
        )
        for execution_mode, stream in streams.items():
            changed_stream = replay(changed_future, execution_mode)
            np.testing.assert_equal(
                stream[:prefix_size], changed_stream[:prefix_size],
                err_msg=(
                    f"future bars changed {execution_mode} output at prefix "
                    f"{prefix_size}"
                ),
            )

def test_incremental_nested_signal_align_resets_cadence_at_session_gap():
    expr = SignalAlign(
        CLOSE,
        "2m",
        end_session_skip=True,
        end_session_gap=pd.Timedelta("3h"),
    )
    executor = expr.compile_incremental(
        factor_alias="session_signal_hold",
        products=("P1",),
        source_freq=DataFreq.MIN1,
    )

    observed = []
    for timestamp, close in zip(
        pd.to_datetime([
            "2024-01-01 09:01", "2024-01-01 09:02", "2024-01-01 09:03",
            "2024-01-01 21:01", "2024-01-01 21:02",
        ]),
        [1.0, 2.0, 3.0, 4.0, 5.0],
        strict=True,
    ):
        executor.on_bar(timestamp, {"P1": {"CLOSE": close}})
        observed.append(executor.on_signal(timestamp)["P1"])

    np.testing.assert_allclose(
        observed,
        [np.nan, 2.0, 2.0, 2.0, 5.0],
        equal_nan=True,
    )

def test_incremental_nested_signal_align_matches_batch_hold_semantics():
    products, rows = _panel()
    close = ColumnRef(DataColumn.CLOSE)
    expr = SignalAlign(close, "2m") + close

    batch = _batch_eval(expr, products, rows)
    live = _live_eval(expr, products, rows)

    pd.testing.assert_frame_equal(
        live,
        batch.reindex(index=live.index, columns=live.columns),
        check_exact=False,
        rtol=1e-12,
        atol=1e-12,
    )

def test_incremental_multilevel_signal_align_matches_batch_semantics():
    products = ("P1",)
    index = pd.date_range("2024-01-01 09:01", periods=12, freq="min")
    rows = pd.DataFrame(
        {("P1", DataColumn.CLOSE.name): np.arange(1.0, 13.0)},
        index=index,
    )
    rows.columns = pd.MultiIndex.from_tuples(rows.columns)
    close = ColumnRef(DataColumn.CLOSE)
    inner = SignalAlign(close.rolling(2).mean(), "2m")
    middle = SignalAlign(inner + close, "3m")
    expr = SignalAlign(middle * 2.0, "4m") + close

    batch = _batch_eval(expr, products, rows)
    live = _live_eval(expr, products, rows)

    pd.testing.assert_frame_equal(
        live,
        batch.reindex(index=live.index, columns=live.columns),
        check_exact=False,
        rtol=1e-12,
        atol=1e-12,
    )

def test_incremental_shared_nested_signal_advances_cadence_once_per_bar():
    aligned = SignalAlign(CLOSE, "2m")
    expr = aligned + aligned
    executor = expr.compile_incremental(
        factor_alias="shared_nested_signal",
        products=("P1",),
        source_freq=DataFreq.MIN1,
    )

    observed = []
    for minute, close in enumerate([1.0, 2.0, 3.0, 4.0], start=1):
        timestamp = pd.Timestamp(f"2024-01-01 09:0{minute}:00")
        executor.on_bar(timestamp, {"P1": {"CLOSE": close}})
        observed.append(executor.on_signal(timestamp)["P1"])

    np.testing.assert_allclose(
        observed,
        [np.nan, 4.0, 4.0, 8.0],
        equal_nan=True,
    )

def test_incremental_shared_stateful_child_advances_once_across_signal_layers():
    shifted = ColumnRef(DataColumn.CLOSE).shift(1)
    expr = SignalAlign(shifted, "2m") + SignalAlign(shifted, "3m")
    executor = expr.compile_incremental(
        factor_alias="shared_stateful_child",
        products=("P1",),
        source_freq=DataFreq.MIN1,
    )

    observed = []
    for minute, close in enumerate(np.arange(1.0, 9.0), start=1):
        timestamp = pd.Timestamp(f"2024-01-01 09:0{minute}:00")
        executor.on_bar(timestamp, {"P1": {"CLOSE": close}})
        observed.append(executor.on_signal(timestamp)["P1"])

    np.testing.assert_allclose(
        observed,
        [np.nan, np.nan, 3.0, 5.0, 5.0, 10.0, 10.0, 12.0],
        equal_nan=True,
    )

def test_signal_align_sampling_contract_is_part_of_factor_identity():
    first = SignalAlign(CLOSE, "2m")
    second = SignalAlign(CLOSE, "3m")

    assert first._structural_key() != second._structural_key()
    assert first.semantic_fingerprint() != second.semantic_fingerprint()
