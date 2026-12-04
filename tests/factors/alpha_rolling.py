"""Independent OLS oracle and public Alpha execution helpers for regression tests."""

import numpy as np
import pandas as pd
from alpha.factor import ColumnRef, EvalContext, NanPolicy

ROLLING_LINEAR_METRICS = frozenset(
    {
        "rolling_linreg_slope",
        "rolling_linreg_r2",
        "rolling_linreg_tstat",
        "rolling_linreg_resid_std",
    }
)


def batch_metric(frame, window, metric, *, min_periods=None, propagate_nan=True):
    rolling = (
        ColumnRef("VALUE")
        .rolling(window)
        .semantics(
            min_periods=min_periods,
            nan_policy=NanPolicy.PROPAGATE if propagate_nan else NanPolicy.SKIP,
        )
    )
    expression = getattr(rolling, metric.removeprefix("rolling_"))()
    ctx = EvalContext(
        products=tuple(frame.columns),
        preloaded={
            product: pd.DataFrame({"VALUE": frame[product]}, index=frame.index)
            for product in frame.columns
        },
    )
    return expression.evaluate(ctx)


def linear_metric(values: np.ndarray, metric: str, minimum: int) -> float:
    """Calculate one OLS time-trend metric on a single rolling window."""
    valid = np.isfinite(values)
    if valid.sum() < minimum:
        return np.nan
    y = values[valid]
    centered_y = y - y.mean()
    x = np.flatnonzero(valid).astype(float)
    centered_x = x - x.mean()
    sxx = float(centered_x @ centered_x)
    if sxx <= 0:
        return np.nan
    design = np.column_stack([np.ones(len(x)), x])
    beta, *_ = np.linalg.lstsq(design, centered_y, rcond=None)
    residuals = centered_y - design @ beta
    sse = float(residuals @ residuals)
    sst = float(centered_y @ centered_y)

    if metric == "rolling_linreg_slope":
        return float(beta[1])
    if metric == "rolling_linreg_r2":
        return np.nan if sst <= 0 else 1.0 - sse / sst
    residual_variance = sse / (len(y) - 2)
    if metric == "rolling_linreg_resid_std":
        return float(np.sqrt(residual_variance))
    if metric == "rolling_linreg_tstat":
        standard_error = np.sqrt(residual_variance / sxx)
        if not np.isfinite(standard_error) or standard_error <= 0:
            return np.nan
        return float(beta[1] / standard_error)
    raise ValueError(f"Unknown rolling linear metric: {metric}")
