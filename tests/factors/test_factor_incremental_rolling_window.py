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


@pytest.mark.parametrize(
    "operation",
    [
        "rolling_std",
        "rolling_var",
        "rolling_skew",
        "rolling_min",
        "rolling_max",
        "rolling_argmax",
        "rolling_argmin",
        "rolling_argmax_raw",
        "rolling_argmin_raw",
        "rolling_cov",
        "rolling_corr",
    ],
)
@pytest.mark.parametrize("window", [3, 17, 63, 128, 255])
def test_incremental_window_statistics_match_batch_with_missing_and_large_values(
    operation: str,
    window: int,
) -> None:
    rng = np.random.default_rng(423_10)
    products = ("P1", "P2", "P3")
    index = pd.date_range("2026-01-05 09:00", periods=600, freq="min")
    close = 1.0e4 + rng.normal(scale=3.0, size=(len(index), len(products)))
    opening = 5.0e3 + 0.8 * (close - 1.0e4) + rng.normal(
        scale=2.0,
        size=close.shape,
    )
    close[[0, 53, 317], 0] = np.nan
    close[[1, 101, 401], 1] = np.inf
    opening[[2, 107, 455], 2] = -np.inf
    # Repeated values exercise the established most-recent tie behavior.
    if operation.startswith("rolling_arg"):
        close[40:45, 0] = 1.0e4 + 0.25

    close_ref = ColumnRef(DataColumn.CLOSE)
    open_ref = ColumnRef(DataColumn.OPEN)
    if operation in {"rolling_cov", "rolling_corr"}:
        if operation == "rolling_cov":
            expression = HostRollingOp(
                operation,
                ConstExpr(window),
                close_ref,
                open_ref,
            )
        else:
            expression = close_ref.rolling(window).corr(open_ref)
    elif operation.endswith("_raw"):
        expression = HostRollingOp(operation, ConstExpr(window), close_ref)
    else:
        expression = getattr(close_ref, operation)(window)

    preloaded = {
        (product, DataFreq.MIN1.name): pd.DataFrame(
            {
                DataColumn.CLOSE.name: close[:, column],
                DataColumn.OPEN.name: opening[:, column],
            },
            index=index,
        )
        for column, product in enumerate(products)
    }
    batch = expression.evaluate(
        ctx=EvaluateContext(
            products=products,
            freq=DataFreq.MIN1,
            cache={},
            preloaded=preloaded,
        ),
    )
    executor = expression.compile_incremental(
        factor_alias=f"incremental_{operation}_{window}",
        products=products,
        source_freq=DataFreq.MIN1,
    )
    live_rows = []
    for position, timestamp in enumerate(index):
        executor.on_bar(
            timestamp,
            {
                product: {
                    DataColumn.CLOSE.name: close[position, column],
                    DataColumn.OPEN.name: opening[position, column],
                }
                for column, product in enumerate(products)
            },
        )
        live_rows.append(pd.Series(executor.on_signal(timestamp), name=timestamp))
    live = pd.DataFrame(live_rows, index=index).reindex(columns=products)

    pd.testing.assert_frame_equal(
        live,
        batch.reindex(index=index, columns=products),
        check_exact=False,
        rtol=1e-5,
        atol=3e-7,
    )


def test_alpha_incremental_moments_are_stable_at_large_offsets() -> None:
    window = 7
    base = 1.0e12
    quantum = np.spacing(base)
    positions = np.arange(4096, dtype=np.int64)
    regime_shift = np.where(positions >= 2048, 1.0e9, 0.0)
    values = base + regime_shift + (positions % 7) * quantum
    flat = np.full_like(values, base)
    products = ("P1", "P2")
    index = pd.date_range("2026-01-05 09:00", periods=len(values), freq="min")
    rows = {
        product: pd.DataFrame(
            {
                DataColumn.CLOSE.name: column_values,
                DataColumn.OPEN.name: 2.0 * column_values,
            },
            index=index,
        )
        for product, column_values in (("P1", values), ("P2", flat))
    }
    preloaded = {
        (product, DataFreq.MIN1.name): frame
        for product, frame in rows.items()
    }
    close = ColumnRef(DataColumn.CLOSE)
    opening = ColumnRef(DataColumn.OPEN)
    variance = close.rolling(window).var()
    correlation = close.rolling(window).corr(opening)
    context = EvaluateContext(
        products=products,
        freq=DataFreq.MIN1,
        cache={},
        preloaded=preloaded,
    )
    batch_variance = variance.evaluate(ctx=context)
    batch_correlation = correlation.evaluate(ctx=context)
    var_executor = variance.compile_incremental(
        factor_alias="stable_variance", products=products,
        source_freq=DataFreq.MIN1,
    )
    corr_executor = correlation.compile_incremental(
        factor_alias="stable_correlation", products=products,
        source_freq=DataFreq.MIN1,
    )

    live_variance = []
    live_correlation = []
    for position, timestamp in enumerate(index):
        fields = {
            product: {
                DataColumn.CLOSE.name: frame.iloc[position][DataColumn.CLOSE.name],
                DataColumn.OPEN.name: frame.iloc[position][DataColumn.OPEN.name],
            }
            for product, frame in rows.items()
        }
        var_executor.on_bar(timestamp, fields)
        corr_executor.on_bar(timestamp, fields)
        live_variance.append(var_executor.on_signal(timestamp))
        live_correlation.append(corr_executor.on_signal(timestamp))

    centered = (np.arange(len(values), dtype=np.int64)[-window:] % 7).astype(float)
    expected_variance = np.var(centered, ddof=1) * quantum**2
    assert batch_variance.iloc[-1]["P1"] == pytest.approx(
        expected_variance, rel=1e-10, abs=1e-20,
    )
    assert live_variance[-1]["P1"] == pytest.approx(
        expected_variance, rel=1e-10, abs=1e-20,
    )
    assert batch_variance.iloc[-1]["P2"] == 0.0
    assert live_variance[-1]["P2"] == 0.0
    assert batch_correlation.iloc[-1]["P1"] == pytest.approx(1.0)
    assert live_correlation[-1]["P1"] == pytest.approx(1.0)
    assert np.isnan(batch_correlation.iloc[-1]["P2"])
    assert np.isnan(live_correlation[-1]["P2"])
