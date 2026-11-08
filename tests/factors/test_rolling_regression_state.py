from __future__ import annotations

import numpy as np
import pytest
from alpha.factor import ColumnRef, IncrementalFactorPlan, NanPolicy

from tests.factors.alpha_rolling import ROLLING_LINEAR_METRICS, linear_metric


def _rust_plan(window: int, products: tuple[str, ...], metric: str):
    rolling = ColumnRef("VALUE").rolling(window).semantics(
        min_periods=max(3, window // 2), nan_policy=NanPolicy.SKIP,
    )
    return IncrementalFactorPlan(
        {"metric": getattr(rolling, metric.removeprefix("rolling_"))()}, products,
    )


@pytest.mark.parametrize("metric", sorted(ROLLING_LINEAR_METRICS))
@pytest.mark.parametrize("window", [3, 4, 17, 63])
def test_alpha_incremental_linear_plan_matches_independent_ols_per_bar(
    metric: str, window: int,
) -> None:
    rng = np.random.default_rng(912)
    values = rng.normal(loc=10_000.0, scale=3.0, size=(311, 4))
    values[::9, 0] = np.nan
    values[::13, 1] = np.inf
    values[::17, 2] = -np.inf
    values[:, 3] = 0.0
    products = tuple(f"P{i}" for i in range(values.shape[1]))
    plan = _rust_plan(window, products, metric)
    history: list[np.ndarray] = []

    for current in values:
        history.append(current.copy())
        output = plan.update(current)
        actual = np.array([output["metric"][product] for product in products])
        expected = np.array([
            linear_metric(np.asarray(history[-window:])[:, column], metric, max(3, window // 2))
            for column in range(values.shape[1])
        ])
        relative_tolerance = 1e-5 if metric == "rolling_linreg_tstat" else 2e-9
        np.testing.assert_allclose(
            actual, expected, rtol=relative_tolerance, atol=2e-9,
            equal_nan=True,
        )


def test_alpha_incremental_linear_plan_stays_stable_at_high_level() -> None:
    rng = np.random.default_rng(423_01)
    values = 1.0e12 + np.arange(4300, dtype=float) * 0.25
    values += rng.normal(scale=0.02, size=values.shape)
    plan = _rust_plan(127, ("P",), "rolling_linreg_slope")
    history: list[float] = []

    for position, value in enumerate(values):
        history.append(value)
        actual = plan.update(np.array([value]))["metric"]["P"]
        expected = linear_metric(
            np.asarray(history[-127:]), "rolling_linreg_slope", 63,
        )
        if np.isfinite(expected):
            assert actual == pytest.approx(expected, rel=2e-7, abs=2e-7), position
        else:
            assert np.isnan(actual), position


def test_alpha_incremental_linear_plan_rejects_changed_product_width() -> None:
    plan = _rust_plan(5, ("A", "B"), "rolling_linreg_slope")
    with pytest.raises(ValueError, match="one value per product"):
        plan.update(np.array([1.0]))
