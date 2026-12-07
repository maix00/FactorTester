from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import tools.factors as public_factors
from tools.data.types import DataColumn, DataFreq
from tools.factors import (
    CANDIDATE as PUBLIC_CANDIDATE,
)
from tools.factors import (
    CURRENT as PUBLIC_CURRENT,
)
from tools.factors import (
    FactorFamily,
)
from tools.factors import (
    scope_bars as public_scope_bars,
)
from alpha.factor import (
    CANDIDATE,
    CURRENT,
)
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.authoring import (
    SignalAlign,
    bar_since,
    scope_bars,
    scope_session,
    scope_trading_day,
)
from tools.factors.adapters.alpha.inputs.timeline import PanelTimeline
from tools.factors.adapters.alpha.columns import (
    CLOSE_RAW,
    VOLUME,
)
from tools.parameters import FactorParam, WindowParam


def _ctx(
    products=("A",), *, index=None, values: pd.DataFrame | None = None,
    panel_timeline: PanelTimeline | None = None,
) -> EvaluateContext:
    if values is not None:
        index = values.index
        products = tuple(values.columns)
    preloaded = {
        (product, DataFreq.MIN1.name): pd.DataFrame(
            {DataColumn.CLOSE.name: values[product]}, index=index,
        )
        for product in products
    } if values is not None else {}
    return EvaluateContext(
        products=products, freq=DataFreq.MIN1, cache={},
        preloaded=preloaded, panel_timeline=panel_timeline,
    )


def _timeline_ctx(
    index: pd.Index, products=("A",),
    values: pd.DataFrame | None = None,
) -> EvaluateContext:
    timeline = PanelTimeline(
        index=index,
        products=products,
        trading_days=pd.Index(pd.DatetimeIndex(index).normalize(), name="DAY1"),
        observed_mask=pd.DataFrame(True, index=index, columns=products),
        same_session=True,
    )
    return _ctx(products, index=index, values=values, panel_timeline=timeline)


def test_bar_since_defaults_to_nearest_match_in_fixed_bar_scope():
    index = pd.date_range("2026-01-01 09:01", periods=7, freq="min")
    values = pd.DataFrame({"A": [0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0]}, index=index)
    condition = CLOSE_RAW > 0

    result = bar_since(
        condition, scope=None, lookback=4, default=4,
    ).evaluate(ctx=_ctx(values=values))

    np.testing.assert_allclose(result["A"], [4, 0, 1, 2, 0, 1, 2])


def test_bar_since_can_select_farthest_match_in_fixed_bar_scope():
    index = pd.date_range("2026-01-01 09:01", periods=7, freq="min")
    values = pd.DataFrame({"A": [0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 0.0]}, index=index)
    condition = CLOSE_RAW > 0

    result = bar_since(
        condition,
        scope=None, lookback=4,
        select="farthest",
        default=4,
    ).evaluate(ctx=_ctx(values=values))

    np.testing.assert_allclose(result["A"], [4, 0, 1, 2, 3, 4, 3])


def test_bar_since_omitted_default_tracks_scope_and_explicit_nan_remains_missing():
    index = pd.date_range("2026-01-01 09:01", periods=4, freq="min")
    values = pd.DataFrame({"A": [0.0] * 4}, index=index)
    condition = CLOSE_RAW > 0

    dynamic = bar_since(condition, scope=None, lookback=2).evaluate(ctx=_ctx(values=values))
    missing = bar_since(
        condition, scope=None, lookback=2, default=np.nan,
    ).evaluate(ctx=_ctx(values=values))

    np.testing.assert_allclose(dynamic["A"], [0, 1, 2, 2])
    assert missing["A"].isna().all()


def test_bar_since_can_exclude_current_bar_without_losing_distance():
    index = pd.date_range("2026-01-01 09:01", periods=4, freq="min")
    values = pd.DataFrame({"A": [1.0, 0.0, 1.0, 0.0]}, index=index)
    condition = CLOSE_RAW > 0

    result = bar_since(
        condition,
        scope=None, lookback=2,
        default=8,
        include_current=False,
    ).evaluate(ctx=_ctx(values=values))

    np.testing.assert_allclose(result["A"], [8, 1, 2, 1])


def test_bar_distance_matches_nearest_dynamic_historical_candidate():
    index = pd.date_range("2026-01-01 09:01", periods=6, freq="min")
    values = pd.DataFrame(
        {"A": [100.0, 100.05, 100.2, 100.21, 100.5, 100.51]}, index=index,
    )
    value = CLOSE_RAW
    condition = (CURRENT - CANDIDATE).abs() / CURRENT.abs() >= 0.001

    result = value.bar_distance(
        condition,
        scope=None, lookback=3,
        default=3,
    ).evaluate(ctx=_ctx(values=values))

    np.testing.assert_allclose(result["A"], [3, 3, 1, 2, 1, 2])


def test_bar_distance_condition_embedding_signal_align_evaluates_whole_expression():
    # A nested-factor reference inside a bar-distance condition compiles to a
    # SignalAlign operand whose formed-signal grid is carried (ffill) onto the
    # outer bar timeline.  The match predicate must evaluate it as a whole
    # expression; treating every CompositeExpr as a pointwise op raised
    # "unsupported pointwise op: SIGNAL_ALIGN".
    index = pd.date_range("2026-01-01 09:01", periods=720, freq="min")
    values = pd.DataFrame({"A": np.full(720, 100.0)}, index=index)
    value = CLOSE_RAW
    # This test exercises expression embedding, so define a causal daily clock
    # instead of inferring a close from the finite synthetic input batch.
    formed = SignalAlign(CLOSE_RAW > 0, "1d", daily_basepoint="09:01")

    result = value.bar_distance(
        formed,
        scope=None, lookback=60,
        default=60.0,
    ).evaluate(ctx=_ctx(values=values))

    assert list(result.columns) == ["A"]
    assert result["A"].notna().all()


def test_bar_distance_default_tracks_available_scope_length():
    index = pd.to_datetime([
        "2026-01-01 09:01", "2026-01-01 09:02", "2026-01-01 09:03",
        "2026-01-01 21:01", "2026-01-01 21:02",
    ])
    frame = pd.DataFrame({"A": [1.0] * 5}, index=index)
    values = CLOSE_RAW

    result = values.bar_distance(
        CANDIDATE < CURRENT,
        scope=scope_session(),
    ).evaluate(ctx=_timeline_ctx(index, values=frame))

    np.testing.assert_allclose(result["A"], [0, 1, 2, 0, 1])


def test_bars_accepts_a_duration_window_without_window_bars_wrapper():
    index = pd.date_range("2026-01-01 09:01", periods=5, freq="min")
    frame = pd.DataFrame({"A": [1.0, 1.0, 2.0, 2.0, 3.0]}, index=index)
    value = CLOSE_RAW
    maximum = WindowParam("K", default_value="3m")
    expr = value.bar_distance(
        CANDIDATE < CURRENT,
        scope=None, lookback=maximum,
        default=9,
    ).resolve(param_values={"K": pd.Timedelta("3m")})

    result = expr.evaluate(ctx=_ctx(values=frame))

    np.testing.assert_allclose(result["A"], [9, 9, 1, 2, 1])


def test_bar_distance_can_select_farthest_dynamic_historical_candidate():
    index = pd.date_range("2026-01-01 09:01", periods=5, freq="min")
    values = pd.DataFrame({"A": [10.0, 11.0, 12.0, 13.0, 14.0]}, index=index)
    value = CLOSE_RAW

    result = value.bar_distance(
        CANDIDATE < CURRENT,
        scope=None, lookback=3,
        select="farthest",
        default=3,
    ).evaluate(ctx=_ctx(values=values))

    np.testing.assert_allclose(result["A"], [3, 1, 2, 3, 3])


def test_bar_since_session_scope_resets_after_session_gap():
    index = pd.to_datetime([
        "2026-01-01 09:01", "2026-01-01 09:02", "2026-01-01 09:03",
        "2026-01-01 21:01", "2026-01-01 21:02",
    ])
    values = pd.DataFrame({"A": [1.0, 0.0, 0.0, 0.0, 1.0]}, index=index)
    condition = CLOSE_RAW > 0

    result = bar_since(
        condition,
        scope=scope_session(),
        default=9,
    ).evaluate(ctx=_timeline_ctx(index, values=values))

    np.testing.assert_allclose(result["A"], [0, 1, 2, 9, 0])


def test_bar_since_session_scope_uses_finest_multiindex_time_level():
    timestamps = pd.to_datetime([
        "2026-01-01 09:01", "2026-01-01 09:02", "2026-01-01 21:01",
    ])
    index = pd.MultiIndex.from_arrays(
        [timestamps.normalize(), timestamps], names=["DAY1", "MIN1"],
    )
    values = pd.DataFrame({"A": [1.0, 0.0, 0.0]}, index=index)
    condition = CLOSE_RAW > 0
    timeline = PanelTimeline(
        index=index,
        products=("A",),
        trading_days=pd.Index(timestamps.normalize(), name="DAY1"),
        observed_mask=pd.DataFrame(True, index=index, columns=["A"]),
        same_session=True,
    )

    result = bar_since(condition, scope=scope_session(), default=7).evaluate(
        ctx=EvaluateContext(
            products=("A",), freq=DataFreq.MIN1, cache={},
            preloaded={("A", DataFreq.MIN1.name): pd.DataFrame(
                {DataColumn.CLOSE.name: values["A"]}, index=index,
            )},
            panel_timeline=timeline,
        ),
    )

    np.testing.assert_allclose(result["A"], [0, 1, 7])


def test_bar_since_counts_each_products_observed_bars_on_async_panel():
    index = pd.date_range("2026-01-01 09:01", periods=5, freq="min")
    values = pd.DataFrame({"A": [1.0, 0.0, 0.0, 0.0, 0.0]}, index=index)
    condition = CLOSE_RAW > 0
    observed = pd.DataFrame(
        {"A": [True, False, True, False, True]}, index=index,
    )
    timeline = PanelTimeline(
        index=index,
        products=("A",),
        trading_days=pd.Index(index.normalize(), name="DAY1"),
        observed_mask=observed,
        same_session=True,
    )

    result = bar_since(condition, scope=None, lookback=2, default=6).evaluate(
        ctx=EvaluateContext(
            products=("A",), freq=DataFreq.MIN1, cache={},
            preloaded={("A", DataFreq.MIN1.name): pd.DataFrame(
                {DataColumn.CLOSE.name: values["A"]}, index=index,
            )},
            panel_timeline=timeline,
        ),
    )

    np.testing.assert_allclose(result["A"], [0, np.nan, 1, np.nan, 2], equal_nan=True)


def test_bar_distance_trading_day_scope_cannot_match_previous_day():
    index = pd.to_datetime([
        "2026-01-01 14:59", "2026-01-01 15:00",
        "2026-01-02 09:01", "2026-01-02 09:02",
    ])
    values = pd.DataFrame({"A": [1.0, 2.0, 10.0, 11.0]}, index=index)
    value = CLOSE_RAW

    result = value.bar_distance(
        CANDIDATE < CURRENT,
        scope=scope_trading_day(),
        default=8,
    ).evaluate(ctx=_timeline_ctx(index, values=values))

    np.testing.assert_allclose(result["A"], [8, 1, 8, 1])


class _DurationFamily(FactorFamily):
    source_freq = "1m"

    @staticmethod
    def factor_expr():
        threshold = FactorParam("Th", default_value=0.001)
        maximum = FactorParam("K", default_value=3)
        condition = (
            (CURRENT - CANDIDATE).abs()
            / (CURRENT.abs() + 1e-10)
            >= threshold
        )
        price_duration = CLOSE_RAW.bar_distance(
            condition, scope=None, lookback=maximum, default=maximum,
        )
        volume_duration = VOLUME.bar_distance(
            condition, scope=None, lookback=maximum, default=maximum,
        )
        return (price_duration + volume_duration) / 2.0


def test_lookback_scope_public_api_has_only_explicit_scope_names():
    for module in (public_factors,):
        assert hasattr(module, "scope_bars")
        assert hasattr(module, "scope_session")
        assert hasattr(module, "scope_trading_day")
        assert not hasattr(module, "bars")
        assert not hasattr(module, "session")
        assert not hasattr(module, "trading_day")


def test_factor_family_can_resolve_and_evaluate_duration_bar_search_params():
    assert PUBLIC_CURRENT is CURRENT
    assert PUBLIC_CANDIDATE is CANDIDATE
    assert public_scope_bars(3).resolved_count() == 3
    family = _DurationFamily()
    factor = family.factor_from_alias(family.get_alias(Th=0.001, K=3, **{"$F": "1m"}))
    index = pd.date_range("2026-01-01 09:01", periods=4, freq="min")
    preloaded = {
        ("A", DataFreq.MIN1.name): pd.DataFrame(
            {
                "CLOSE": [100.0, 100.05, 100.2, 100.21],
                "VOLUME": [1000.0, 1000.5, 1002.0, 1002.1],
            },
            index=index,
        ),
    }

    result = factor._source_expr.evaluate(ctx=EvaluateContext(
        products=("A",),
        freq=DataFreq.MIN1,
        cache={},
        preloaded=preloaded,
    ))

    np.testing.assert_allclose(result["A"], [3.0, 3.0, 1.0, 2.0])


def test_bar_search_identity_and_latex_include_scope_and_selection():
    value = CLOSE_RAW
    nearest = value.bar_distance(
        CANDIDATE < CURRENT, scope=scope_bars(3), default=3,
    )
    farthest = value.bar_distance(
        CANDIDATE < CURRENT, scope=scope_bars(3), select="farthest", default=3,
    )

    assert nearest.semantic_fingerprint() != farthest.semantic_fingerprint()
    assert r"\min_{[t-k,t]\in" in nearest.to_latex()
    assert r"\max_{[t-k,t]\in" in farthest.to_latex()
    assert r"\operatorname{argm" not in nearest.to_latex()
    assert r"\operatorname{argm" not in farthest.to_latex()
    assert r"\underset" not in nearest.to_latex()


def test_bar_distance_current_bar_choice_has_distinct_identity_and_native_output():
    import json

    from alpha import FactorPlanState
    from alpha.factor.semantics import NanPolicy
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec
    from tools.factors.authoring import bar_distance

    condition = CANDIDATE <= CURRENT
    scope = scope_bars(4)
    past = CLOSE_RAW.bar_distance(condition, scope=scope, default=9)
    current = bar_distance(
        CLOSE_RAW, condition, scope=scope, default=9, include_current=True,
    )
    assert past._structural_key() == (
        "BarDistanceOp", "bar_distance",
        (CLOSE_RAW._structural_key(), condition._structural_key(), past.default._structural_key()),
        "partition-search:v2", scope.structural_key(), None, "nearest", "propagate",
    )
    assert past.semantic_fingerprint() != current.semantic_fingerprint()
    assert current._structural_key() == CLOSE_RAW.bar_distance(
        condition, scope=scope, default=9, include_current=True,
    )._structural_key()
    assert past.semantic_fingerprint() != CLOSE_RAW.bar_distance(
        condition, scope=scope, default=9, nan_policy=NanPolicy.SKIP,
    ).semantic_fingerprint()

    index = pd.date_range("2026-01-01 09:01", periods=4, freq="min")
    values = [1.0, 2.0, 3.0, 4.0]
    context = _ctx(values=pd.DataFrame({"A": values}, index=index))._replace(
        shared_cache_keys=frozenset((past._structural_key(), current._structural_key())),
    )
    for expression, expected in ((past, [9, 1, 1, 1]), (current, [0, 0, 0, 0])):
        np.testing.assert_array_equal(expression.evaluate(ctx=context)["A"], expected)
        spec = alpha_plan_spec(expression, source_freq=DataFreq.MIN1, products=("A",))
        state = FactorPlanState(json.dumps({k: v for k, v in spec.items() if k != "key_tuples"}), 1)
        result = [
            state.update_at(stamp.value, np.array([value]))[0]
            for stamp, value in zip(index, values, strict=True)
        ]
        np.testing.assert_array_equal(result, expected)


def test_bar_search_latex_formats_selection_parentheses_and_resolved_scope():
    maximum = FactorParam("K", default_value=3)
    expr = CLOSE_RAW.bar_distance(
        CANDIDATE < CURRENT,
        scope=scope_bars(maximum),
    ).resolve(param_values={"K": 3})

    latex = expr.to_latex()

    assert r"\left[t\mapsto" not in latex
    assert (
        r"\min_{[t-k,t]\in\operatorname{ScopeBars}\left(3\right)}"
        r"\left\{k\middle|" in latex
    )
    assert r"\underset" not in latex
    assert r"\operatorname{argm" not in latex
    assert r"\left\{k\middle|" in latex
    assert r"\end{aligned}\right\}" in latex
    # The search body is a single-column continuation.  Alignment markers
    # would move parts of the condition into separate columns in KaTeX.
    assert r"C_t &" not in latex
    assert r"X_t:=C_t,\\" in latex
    assert r"\right\}]" not in latex


def test_bar_since_latex_uses_argmin_or_argmax_over_named_scope():
    condition = CLOSE_RAW > 0

    nearest = bar_since(condition, scope=scope_trading_day())
    farthest = bar_since(
        condition, scope=scope_session(gap="2h"), select="farthest",
    )

    assert (
        r"\min_{[t-k,t]\in\operatorname{ScopeTradingDay}}"
        r"\left\{k\middle|" in nearest.to_latex()
    )
    assert (
        r"\max_{[t-k,t]\in\operatorname{ScopeSession}\left(\mathrm{2h}\right)}"
        r"\left\{k\middle|" in farthest.to_latex()
    )
    assert r"\operatorname{argm" not in nearest.to_latex()
    assert r"\underset" not in farthest.to_latex()


def test_match_placeholders_cannot_escape_bar_distance_condition():
    with pytest.raises(ValueError, match="only valid inside"):
        CURRENT.evaluate(ctx=_ctx())
