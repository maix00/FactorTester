from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from alpha.factor import ColumnRef, EvalContext, NanPolicy


def _evaluate(values: list[float], metric: str) -> pd.DataFrame:
    index = pd.RangeIndex(len(values))
    frame = pd.DataFrame({"VALUE": values}, index=index)
    rolling = ColumnRef("VALUE").rolling(4).semantics(
        min_periods=3, nan_policy=NanPolicy.SKIP,
    )
    expression = getattr(rolling, metric)()
    context = EvalContext(
        products=("A",), freq="MIN1", preloaded={("A", "MIN1"): frame},
    )
    return expression.evaluate(context)


@pytest.mark.parametrize(
    ("metric", "expected"),
    [
        ("linreg_slope", 1.4),
        ("linreg_r2", 0.98),
        ("linreg_tstat", 9.899494936611665),
        ("linreg_resid_std", 0.31622776601683794),
    ],
)
def test_alpha_rust_batch_linear_regression_metrics(metric: str, expected: float) -> None:
    result = _evaluate([1.0, 2.0, 4.0, 5.0], metric)
    assert result.iloc[-1, 0] == pytest.approx(expected)


@pytest.mark.parametrize(
    "metric",
    ["linreg_slope", "linreg_r2", "linreg_tstat", "linreg_resid_std"],
)
def test_alpha_rust_batch_linear_regression_requires_three_finite_values(metric: str) -> None:
    result = _evaluate([1.0, np.nan, 3.0, np.nan], metric)
    assert pd.isna(result.iloc[-1, 0])


@pytest.mark.parametrize(
    ("metric", "expected"),
    [
        ("linreg_slope", 9 / 7),
        ("linreg_resid_std", 0.5345224838248488),
    ],
)
def test_alpha_rust_batch_linear_regression_preserves_missing_bar_positions(
    metric: str, expected: float,
) -> None:
    result = _evaluate([1.0, np.nan, 3.0, 5.0], metric)
    assert result.iloc[-1, 0] == pytest.approx(expected)
