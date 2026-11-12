from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.authoring import (
    ColumnRef,
    ConstExpr,
)
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.rolling.op import HostRollingOp
from alpha.factor.semantics import NanPolicy


@pytest.fixture(autouse=True)
def _require_alpha_plan(monkeypatch):
    def reject_legacy_builder(*args, **kwargs):
        pytest.fail("rolling boundary test used the legacy matrix planner")

    monkeypatch.setattr(
        "tools.factors.evaluation.alpha_batch_plan._PlanBuilder",
        reject_legacy_builder, raising=False)


def _evaluate_batch_and_incremental(
    expression: HostRollingOp,
    values: np.ndarray,
    extra_columns: dict[str, np.ndarray] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    index = pd.date_range("2026-01-05 09:00", periods=len(values), freq="min")
    products = ("P1",)
    columns = {DataColumn.CLOSE.name: values}
    columns.update(extra_columns or {})
    preloaded = {
        ("P1", DataFreq.MIN1.name): pd.DataFrame(
            columns,
            index=index,
        ),
    }
    batch = expression.evaluate(
        ctx=EvaluateContext(
            products=products,
            freq=DataFreq.MIN1,
            cache={},
            preloaded=preloaded,
        ),
    ).reindex(index=index, columns=products)
    executor = expression.compile_incremental(
        factor_alias="rolling_regression_probe",
        products=products,
        source_freq=DataFreq.MIN1,
    )
    live_rows = []
    for position, timestamp in enumerate(index):
        executor.on_bar(
            timestamp,
            {"P1": {name: column[position] for name, column in columns.items()}},
        )
        live_rows.append(pd.Series(executor.on_signal(timestamp), name=timestamp))
    live = pd.DataFrame(live_rows, index=index).reindex(columns=products)
    return batch, live


@pytest.mark.parametrize(
    "operation",
    ["rolling_argmax", "rolling_argmin", "rolling_argmax_raw", "rolling_argmin_raw"],
)
@pytest.mark.parametrize(
    "dynamic_start,dynamic_end",
    [(True, True), (True, False), (False, True)],
)
def test_dynamic_truncated_arg_extrema_use_alpha_history_when_end_lags_current(
    operation: str, dynamic_start: bool, dynamic_end: bool,
) -> None:
    values = np.asarray([1.0, 10.0, 3.0, 4.0, 2.0, 0.0])
    # Keep only the center bar from each three-bar window. The interval moves
    # forward while its end remains behind the current bar.
    offsets = np.ones(len(values))
    expression = HostRollingOp(
        operation,
        ConstExpr(3),
        ColumnRef(DataColumn.CLOSE),
        trunc_start=ColumnRef(DataColumn.OPEN) if dynamic_start else ConstExpr(1),
        trunc_end=ColumnRef(DataColumn.HIGH) if dynamic_end else ConstExpr(1),
        min_periods=1,
    )

    extra_columns = {}
    if dynamic_start:
        extra_columns[DataColumn.OPEN.name] = offsets
    if dynamic_end:
        extra_columns[DataColumn.HIGH.name] = offsets
    batch, live = _evaluate_batch_and_incremental(expression, values, extra_columns)

    expected = np.full(len(values), np.nan)
    expected[1] = 1.0 if operation.endswith("_raw") else 0.0
    expected[2:] = 1.0 if operation.endswith("_raw") else 0.5
    np.testing.assert_allclose(batch.iloc[:, 0], expected, equal_nan=True)
    np.testing.assert_allclose(live.iloc[:, 0], expected, equal_nan=True)


@pytest.mark.parametrize("window", [3, 17, 255])
@pytest.mark.parametrize("missing_run", [(np.nan, np.nan), (np.inf, -np.inf)])
def test_batch_rolling_skew_recovers_after_consecutive_missing_values(
    window: int,
    missing_run: tuple[float, float],
) -> None:
    values = np.concatenate(([1.0, 2.0], missing_run, np.arange(1.0, window + 6)))
    expression = ColumnRef(DataColumn.CLOSE).rolling(window).skew()

    batch, live = _evaluate_batch_and_incremental(expression, values)

    np.testing.assert_allclose(batch.to_numpy(), live.to_numpy(), atol=1e-12, equal_nan=True)
    np.testing.assert_allclose(batch.iloc[-3:, 0], np.zeros(3), atol=1e-12)


@pytest.mark.parametrize(
    "operation",
    ["rolling_argmax", "rolling_argmin", "rolling_argmax_raw", "rolling_argmin_raw"],
)
def test_batch_arg_extrema_return_nan_for_empty_full_window(operation: str) -> None:
    values = np.asarray([1.0, np.nan, np.nan, np.nan, np.nan])
    expression = HostRollingOp(
        operation,
        ConstExpr(3),
        ColumnRef(DataColumn.CLOSE),
    )

    batch, live = _evaluate_batch_and_incremental(expression, values)

    np.testing.assert_allclose(batch.to_numpy(), live.to_numpy(), equal_nan=True)
    assert np.isnan(batch.iloc[-2:, 0]).all()


@pytest.mark.parametrize(
    "operation",
    ["rolling_argmax", "rolling_argmin", "rolling_argmax_raw", "rolling_argmin_raw"],
)
def test_batch_arg_extrema_chunking_preserves_ties_and_missing_values(
    operation: str,
) -> None:
    rng = np.random.default_rng(423_11)
    values = rng.integers(-3, 4, size=73).astype(float)
    values[[5, 6, 22, 51, 52]] = np.nan
    values[31] = np.inf
    window = 7
    normalize = not operation.endswith("_raw")
    is_max = "max" in operation
    expression = HostRollingOp(
        operation, ConstExpr(window), ColumnRef(DataColumn.CLOSE),
        min_periods=1, nan_policy=NanPolicy.SKIP,
    )

    batch, live = _evaluate_batch_and_incremental(expression, values)
    expected = np.full(len(values), np.nan)
    for row in range(len(values)):
        start = max(0, row - window + 1)
        sample = values[start:row + 1]
        valid_positions = np.flatnonzero(~np.isnan(sample))
        if valid_positions.size == 0:
            continue
        extreme = np.max(sample[valid_positions]) if is_max else np.min(sample[valid_positions])
        position = valid_positions[np.flatnonzero(sample[valid_positions] == extreme)[-1]]
        expected[row] = (
            (len(sample) - 1 - position) / max(1, len(sample) - 1)
            if normalize else position
        )

    np.testing.assert_allclose(batch.iloc[:, 0].to_numpy(), expected, equal_nan=True)
    np.testing.assert_allclose(live.iloc[:, 0].to_numpy(), expected, equal_nan=True)


@pytest.mark.parametrize("operation", ["rolling_min", "rolling_max"])
def test_long_window_extrema_deque_matches_batch_after_expiry_and_gaps(operation: str) -> None:
    window = 4096
    rng = np.random.default_rng(423_12)
    values = rng.normal(size=window + 19)
    values[0] = 100.0 if operation == "rolling_max" else -100.0
    values[[13, 14, 4097]] = np.nan
    values[2050] = np.inf
    values[3072] = -np.inf
    expression = getattr(ColumnRef(DataColumn.CLOSE), operation)(window)

    batch, live = _evaluate_batch_and_incremental(expression, values)

    np.testing.assert_allclose(batch.to_numpy(), live.to_numpy(), equal_nan=True)


@pytest.mark.parametrize(
    "operation",
    ["rolling_argmax", "rolling_argmin", "rolling_argmax_raw", "rolling_argmin_raw"],
)
def test_dynamic_truncated_arg_extrema_apply_offsets_per_window(operation: str) -> None:
    rng = np.random.default_rng(423_13)
    window = 7
    values = rng.normal(size=79)
    values[[8, 9, 27, 51]] = np.nan
    values[31] = np.inf
    starts = rng.integers(0, 4, size=len(values)).astype(float)
    ends = rng.integers(3, window, size=len(values)).astype(float)
    expression = HostRollingOp(
        operation,
        ConstExpr(window),
        ColumnRef(DataColumn.CLOSE),
        trunc_start=ColumnRef(DataColumn.OPEN),
        trunc_end=ColumnRef(DataColumn.HIGH),
        min_periods=1,
        nan_policy=NanPolicy.SKIP,
    )
    batch, live = _evaluate_batch_and_incremental(
        expression, values,
        {DataColumn.OPEN.name: starts, DataColumn.HIGH.name: ends},
    )

    expected = np.full(len(values), np.nan)
    for row in range(len(values)):
        base = max(0, row - window + 1)
        low = max(base, base + int(starts[row]))
        high = min(row, base + int(ends[row]))
        if low > high:
            continue
        candidates = np.arange(low, high + 1)
        candidates = candidates[~np.isnan(values[candidates])]
        if not len(candidates):
            continue
        extreme = np.max(values[candidates]) if "max" in operation else np.min(values[candidates])
        winner = candidates[np.flatnonzero(values[candidates] == extreme)[-1]]
        width = min(row - base + 1, window)
        expected[row] = (
            (width - 1 - (winner - base)) / max(1, width - 1)
            if not operation.endswith("_raw") else winner - base
        )

    np.testing.assert_allclose(batch.iloc[:, 0], expected, equal_nan=True)
    np.testing.assert_allclose(live.iloc[:, 0], expected, equal_nan=True)
