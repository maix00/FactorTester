from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from alpha.factor import FactorExpr as AlphaFactorExpr
from alpha.factor.identity import semantic_structural_key as alpha_semantic_structural_key
from alpha.factor import (
    BarSinceExpr as AlphaBarSinceExpr,
    ColumnRef as AlphaColumnRef,
    CompositeExpr as AlphaCompositeExpr,
    ConstExpr as AlphaConstExpr,
    MatchBarDistanceExpr as AlphaMatchBarDistanceExpr,
    ParamRef as AlphaParamRef,
    SignalAlign as AlphaSignalAlign,
    SYMMETRIC_FACTOR_OPS,
    ShiftOp as AlphaShiftOp,
    WhereOp as AlphaWhereOp,
)
from tools.data.types import DataColumn
from tools.data.types import DataFreq
from tools.factors.adapters.alpha.composite import CompositeExprAdapter
from tools.factors.adapters.alpha.conditional import WhereOp as HostWhereOp
from tools.factors.adapters.alpha.shift import ShiftOp as HostShiftOp
from tools.factors.adapters.alpha.expression import (
    TradeResearchFactorExpr,
    semantic_structural_key,
)
from tools.factors.authoring import (
    ColumnRef,
    ConstExpr,
    ParamRef,
    SignalAlign,
    where,
)
from tools.factors.adapters.alpha.expression import EvaluateContext
from alpha.factor import (
    FactorExpr,
)
from tools.factors.adapters.alpha.cross_sectional import CrossSectionalExprAdapter
from tools.factors.adapters.alpha.rolling.op import HostRollingOp
from tools.parameters import FactorParam, WindowParam


def _source_context(products, columns, index=None):
    preloaded = {}
    for product in products:
        values = {
            column.name: product_values[product]
            for column, product_values in columns.items()
        }
        preloaded[(product, DataFreq.MIN1.name)] = pd.DataFrame(values, index=index)
    return EvaluateContext(
        products=products, freq=DataFreq.MIN1, cache={}, preloaded=preloaded,
    )


@pytest.fixture(autouse=True)
def _require_alpha_plan(monkeypatch):
    def reject_legacy_builder(*args, **kwargs):
        pytest.fail("factor expression contract used the legacy matrix planner")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)


def _expr(seed: int = 1):
    base = ColumnRef(DataColumn.CLOSE)
    shifted = HostShiftOp("shift", ConstExpr(1), base)
    rolled = HostRollingOp("rolling_mean", ConstExpr(5), shifted)
    assert rolled._structural_key()[0] == "RollingOp"
    return rolled if seed == 1 else CompositeExprAdapter("mul", rolled, ConstExpr(seed))


def test_structural_key_is_stable_for_equivalent_trees():
    assert _expr()._structural_key() == _expr()._structural_key()


def test_structural_key_changes_when_formula_changes():
    assert _expr()._structural_key() != _expr(seed=2)._structural_key()


def test_trade_research_uses_alpha_structural_identity_contract():
    assert semantic_structural_key is alpha_semantic_structural_key
    assert FactorExpr is AlphaFactorExpr
    assert issubclass(TradeResearchFactorExpr, AlphaFactorExpr)
    assert FactorExpr._SYMMETRIC_OPS is SYMMETRIC_FACTOR_OPS
    assert FactorExpr.semantic_fingerprint is AlphaFactorExpr.semantic_fingerprint


def test_trade_research_composite_is_an_alpha_node_with_local_identity():
    close = ColumnRef(DataColumn.CLOSE)
    open_ = ColumnRef(DataColumn.OPEN)
    expression = close + open_

    assert isinstance(close, AlphaColumnRef)
    assert isinstance(ConstExpr(1), AlphaConstExpr)
    assert isinstance(expression, AlphaCompositeExpr)
    assert isinstance(expression, CompositeExprAdapter)
    assert expression._presentation_fields()[0] == "CompositeExpr"
    assert (expression + ConstExpr(0)) is expression
    assert (expression - ConstExpr(2)).op == "add"
    assert isinstance((expression - ConstExpr(2)).operands[1], ConstExpr)
    assert expression._structural_key() == AlphaCompositeExpr(
        "add", close, open_,
    )._structural_key()
    assert expression._structural_key()[0] == "alpha.factor.CompositeExpr"


def test_trade_research_shift_is_an_alpha_node_and_resolves_period_input():
    period = FactorParam("ShiftPeriod", default_value=1)
    expression = HostShiftOp(
        "shift", ParamRef(period), ColumnRef(DataColumn.CLOSE),
    )

    assert isinstance(expression, AlphaShiftOp)
    assert isinstance(ParamRef(period), AlphaParamRef)
    assert expression._operands == expression.operands
    resolved = expression.resolve(param_values={"ShiftPeriod": 3})
    assert isinstance(resolved, AlphaShiftOp)
    assert resolved.periods.value == 3
    assert resolved.operand.column is DataColumn.CLOSE


def test_trade_research_shift_factory_delegates_node_creation_to_alpha(monkeypatch):
    calls = []
    alpha_shift = AlphaFactorExpr.shift

    def record_alpha_shift(self, periods):
        calls.append((self, periods))
        return alpha_shift(self, periods)

    monkeypatch.setattr(AlphaFactorExpr, "shift", record_alpha_shift)
    base = ColumnRef(DataColumn.CLOSE)
    expression = base.shift(ParamRef(FactorParam("ShiftPeriod", default_value=2)))

    assert len(calls) == 1
    assert calls[0][0] is base
    assert calls[0][1] is expression.periods
    assert isinstance(expression, HostShiftOp)
    assert isinstance(expression, AlphaShiftOp)


def test_factor_expr_batch_evaluation_uses_alpha_rust_plan_first(monkeypatch):
    from tools.factors.adapters.alpha.inputs.timeline import PanelTimeline

    product = "A"
    index = pd.date_range("2025-01-02 09:00", periods=3, freq="min")
    frame = pd.DataFrame({DataColumn.CLOSE.name: [10.0, 11.0, 12.0]}, index=index)
    timeline = PanelTimeline(
        index,
        (product,),
        index.normalize(),
        pd.DataFrame({product: True}, index=index),
        True,
    )
    context = EvaluateContext(
        products=(product,),
        freq=DataFreq.MIN1,
        cache={},
        preloaded={(product, DataFreq.MIN1.name): frame},
        panel_timeline=timeline,
    )
    expression = ColumnRef(DataColumn.CLOSE) + 1.0

    from alpha.factor.compiler import compile_plan as alpha_compile_plan
    compile_calls = []

    def compile_once(*args, **kwargs):
        compile_calls.append(None)
        return alpha_compile_plan(*args, **kwargs)

    monkeypatch.setattr("alpha.factor.compiler.compile_plan", compile_once)
    result = expression.evaluate(ctx=context)

    assert len(compile_calls) == 1
    pd.testing.assert_frame_equal(
        result,
        pd.DataFrame({product: [11.0, 12.0, 13.0]}, index=index),
    )


def test_fixed_window_operator_uses_alpha_rust_plan_without_host_fallback(monkeypatch):
    product = "A"
    index = pd.date_range("2025-01-02 09:00", periods=4, freq="min")
    frame = pd.DataFrame({DataColumn.CLOSE.name: [1.0, 2.0, 3.0, 4.0]}, index=index)
    context = EvaluateContext(
        products=(product,),
        freq=DataFreq.MIN1,
        cache={},
        preloaded={(product, DataFreq.MIN1.name): frame},
    )
    expression = ColumnRef(DataColumn.CLOSE).rolling(3).mean()

    from alpha.factor.compiler import compile_plan as alpha_compile_plan
    compile_calls = []

    def compile_once(*args, **kwargs):
        compile_calls.append(None)
        return alpha_compile_plan(*args, **kwargs)

    monkeypatch.setattr("alpha.factor.compiler.compile_plan", compile_once)
    result = expression.evaluate(ctx=context)

    assert len(compile_calls) == 1
    np.testing.assert_allclose(
        result[product].to_numpy(), [np.nan, np.nan, 2.0, 3.0],
        equal_nan=True,
    )


def test_bridge_serializer_delegates_alpha_owned_graphs_to_vendor(monkeypatch):
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    expression = ColumnRef(DataColumn.CLOSE) + 1.0
    vendor_result = {"nodes": [{"kind": "vendor-owned"}], "outputs": [0]}
    calls = []

    def serialize(expressions, **kwargs):
        calls.append((expressions, kwargs))
        return vendor_result

    monkeypatch.setattr("alpha.factor.compiler.spec.to_plan_spec", serialize)

    result = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=("A",),
    )

    assert result is vendor_result
    assert calls == [(
        [expression],
        {
            "products": ("A",), "factor_mode": None,
            "source_freq": DataFreq.MIN1, "session_calendar": None,
            "warmup_only": False,
        },
    )]


def test_trade_research_bar_search_nodes_are_alpha_owned():
    from alpha.factor import CANDIDATE, CURRENT
    from tools.factors.adapters.alpha.bar_search import bar_distance, bar_since
    from tools.factors.adapters.alpha.scopes.lookback import scope_bars

    close = ColumnRef(DataColumn.CLOSE)
    since = bar_since(close > 0, scope=scope_bars(3))
    distance = bar_distance(
        close, CANDIDATE < CURRENT, scope=scope_bars(3), default=9,
    )

    assert isinstance(since, AlphaBarSinceExpr)
    assert isinstance(distance, AlphaMatchBarDistanceExpr)
    # Host bar-distance historically excludes the current bar by default.
    assert distance.include_current is False
    assert since._structural_key()[0] == "BarSinceOp"
    assert distance._structural_key()[0] == "BarDistanceOp"
    nested = CompositeExprAdapter("add", distance, ConstExpr(1))
    assert isinstance(nested, AlphaFactorExpr)


def test_host_bar_search_scopes_compile_in_alpha_without_host_fallback():
    from alpha.factor import CANDIDATE, CURRENT
    from alpha.factor.compiler.spec import to_plan_spec
    from tools.factors.adapters.alpha.bar_search import bar_distance, bar_since
    from tools.factors.adapters.alpha.scopes.lookback import (
        scope_bars, scope_session, scope_trading_day,
    )
    from tools.factors.adapters.alpha.planning.incremental import shared_factor_plan_spec

    close = ColumnRef(DataColumn.CLOSE)
    cases = (
        (bar_since(close > 0, scope=scope_bars(3)), {"partition": 3}),
        (
            bar_distance(close, CANDIDATE < CURRENT, scope=scope_bars("1h")),
            {"lookback": 60},
        ),
        (bar_since(close > 0, scope=scope_session(gap="3h")), {"gap_ns": 10_800_000_000_000}),
        (bar_since(close > 0, scope=scope_trading_day()), {"boundary_kind": "boundary"}),
    )

    for expression, expected in cases:
        spec = to_plan_spec(
            [expression], products=("A",), source_freq=DataFreq.MIN1,
        )
        assert spec is not None
        search = spec["nodes"][spec["outputs"][0]]
        for field, value in expected.items():
            if field == "boundary_kind":
                assert spec["nodes"][search["boundary"]]["kind"] == value
            else:
                assert search[field] == value

    # The shared incremental spec contains Alpha-owned search nodes.
    combined, _ = shared_factor_plan_spec(
        {"since": cases[0][0]}, ("A",), source_freq=DataFreq.MIN1,
    )
    assert combined["nodes"][combined["outputs"][0]]["kind"] == "search"


def test_product_specific_shift_uses_alpha_rust_plan_without_host_fallback():
    from types import SimpleNamespace
    from tools.factors.adapters.alpha.planning.incremental import shared_factor_plan_spec

    class Product:
        def __init__(self, day_periods):
            self.MIN1 = SimpleNamespace(day_periods=day_periods)

    products = (Product(390), Product(480))
    expression = ColumnRef(DataColumn.CLOSE).shift("1d")
    plan, _ = shared_factor_plan_spec(
        {"shifted": expression}, products, source_freq=DataFreq.MIN1,
    )

    assert plan["nodes"][plan["outputs"][0]] == {
        "kind": "product_shift", "child": 0, "periods": [390, 480],
    }


def test_product_specific_shift_streams_through_alpha_rust_state():
    from types import SimpleNamespace
    from tools.factors.adapters.alpha.planning.incremental import compile_alpha_incremental

    class Product:
        def __init__(self, name, day_periods):
            self.name = name
            self.MIN1 = SimpleNamespace(day_periods=day_periods)

        def __str__(self):
            return self.name

    products = (Product("A", 1), Product("B", 2))
    expression = ColumnRef(DataColumn.CLOSE).shift("1d")
    executor = compile_alpha_incremental(
        {"shifted": expression}, products, source_freq=DataFreq.MIN1,
    )
    values = ((1.0, 10.0), (2.0, 20.0), (3.0, 30.0))

    for index, pair in enumerate(values):
        stamp = pd.Timestamp("2026-01-05 09:31") + pd.Timedelta(minutes=index)
        executor.on_bar(stamp, {
            product: {DataColumn.CLOSE.name: value}
            for product, value in zip(products, pair, strict=True)
        })

    assert executor.on_signal(stamp)["shifted"] == {
        products[0]: 2.0,
        products[1]: 10.0,
    }


def test_host_rolling_adapters_serialize_through_alpha_vendor():
    from types import SimpleNamespace
    from tools.factors.adapters.alpha.planning.incremental import shared_factor_plan_spec

    close = ColumnRef(DataColumn.CLOSE)
    open_ = ColumnRef(DataColumn.OPEN)
    expressions = {
        "truncated": close.rolling(5).semantics(min_periods=1)
        .truncate(1, open_).mean(),
        "session": close.rolling(pd.Timedelta(days=2)).mean(),
    }
    calendar = SimpleNamespace(sessions=(
        SimpleNamespace(start_ns=10, end_ns=19, bar_count=10),
        SimpleNamespace(start_ns=20, end_ns=29, bar_count=10),
        SimpleNamespace(start_ns=30, end_ns=39, bar_count=10),
    ))
    plan, _ = shared_factor_plan_spec(
        expressions, ("A",), source_freq=DataFreq.MIN1,
        session_calendar=calendar,
    )
    by_alias = {
        alias: plan["nodes"][output]
        for alias, output in zip(expressions, plan["outputs"], strict=True)
    }

    assert by_alias["truncated"]["kind"] == "rolling"
    assert by_alias["truncated"]["trunc_start"] == 1
    assert by_alias["truncated"]["trunc_end_child"] is not None
    assert by_alias["session"]["kind"] == "session_rolling"
    assert by_alias["session"]["sessions"] == [
        [10, 19, 10], [20, 29, 10], [30, 39, 10],
    ]


def test_product_specific_rolling_uses_per_product_full_window_warmup():
    from types import SimpleNamespace
    from tools.factors.adapters.alpha.planning.incremental import compile_alpha_incremental

    class Product:
        def __init__(self, name, day_periods):
            self.name = name
            self.MIN1 = SimpleNamespace(day_periods=day_periods)

        def __str__(self):
            return self.name

    products = (Product("A", 2), Product("B", 3))
    expression = ColumnRef(DataColumn.CLOSE).rolling(pd.Timedelta(days=1)).mean()
    executor = compile_alpha_incremental(
        {"mean": expression}, products, source_freq=DataFreq.MIN1,
    )

    for index, values in enumerate(((1.0, 10.0), (2.0, 20.0), (3.0, 30.0))):
        stamp = pd.Timestamp("2026-01-05 09:31") + pd.Timedelta(minutes=index)
        executor.on_bar(stamp, {
            product: {DataColumn.CLOSE.name: value}
            for product, value in zip(products, values, strict=True)
        })
        observed = executor.on_signal(stamp)["mean"]
        if index == 0:
            assert all(pd.isna(value) for value in observed.values())
        elif index == 1:
            assert observed[products[0]] == 1.5
            assert pd.isna(observed[products[1]])

    assert observed == {products[0]: 2.5, products[1]: 20.0}


def test_trade_research_signal_align_is_alpha_owned_and_compiles_gap_in_rust():
    from tools.factors.adapters.alpha.signal_align import SignalAlign
    from tools.factors.adapters.alpha.planning.incremental import (
        shared_factor_plan_spec,
    )

    expression = SignalAlign(
        ColumnRef(DataColumn.CLOSE_ADJUSTED), "2m",
        end_session_skip=True, end_session_gap=pd.Timedelta("3h"),
    )
    assert isinstance(expression, AlphaSignalAlign)
    assert expression.gap_ns == 10_800_000_000_000
    assert expression._structural_key()[0] == "alpha.factor.CompositeExpr"

    combined, _ = shared_factor_plan_spec(
        {"signal": expression}, ("A",), source_freq=DataFreq.MIN1,
    )
    signal = combined["nodes"][combined["outputs"][0]]
    assert signal["kind"] == "signal"
    assert signal["gap_ns"] == 10_800_000_000_000
    assert signal["observed_period"] == 2
    assert combined["columns"] == [DataColumn.CLOSE.name]
    assert combined["adjustment_operators"][0]["price_basis"] == "previous_trading_day_close"


def test_semantic_fingerprint_is_stable_and_normalizes_symmetric_operands():
    left = ColumnRef(DataColumn.CLOSE)
    right = ColumnRef(DataColumn.OPEN)

    assert (left + right).semantic_fingerprint() == (
        right + left
    ).semantic_fingerprint()
    assert (left - right).semantic_fingerprint() != (
        right - left
    ).semantic_fingerprint()


def test_semantic_fingerprint_distinguishes_array_shape_and_dtype():
    left = ConstExpr(np.array([1, 2], dtype=np.int16))
    reshaped = ConstExpr(np.array([[1, 2]], dtype=np.int16))
    recast = ConstExpr(np.array([1, 2], dtype=np.int32))

    assert left.semantic_fingerprint() != reshaped.semantic_fingerprint()
    assert left.semantic_fingerprint() != recast.semantic_fingerprint()


def test_tree_repr_shows_nested_branch_connectors():
    expr = CompositeExprAdapter(
        "mul",
        CompositeExprAdapter(
            "sub",
            ColumnRef(DataColumn.CLOSE),
            ColumnRef(DataColumn.OPEN),
        ),
        ColumnRef(DataColumn.VOLUME),
    )

    assert expr.tree_repr() == (
        "mul\n"
        "├─ sub\n"
        "│  ├─ ColumnRef[CLOSE]\n"
        "│  └─ ColumnRef[OPEN]\n"
        "└─ ColumnRef[VOLUME]"
    )


def test_to_latex_defines_shared_intermediate_before_dependents():
    shared = (ColumnRef(DataColumn.CLOSE) + ConstExpr(1)).as_intermediate("BASE")
    left = (shared + ConstExpr(2)).as_intermediate("LEFT")
    right = (shared + ConstExpr(3)).as_intermediate("RIGHT")

    latex = (left / right).to_latex()
    lines = latex.splitlines()

    base_line = next(index for index, line in enumerate(lines) if r"\mathrm{BASE}_t &:=" in line)
    left_line = next(index for index, line in enumerate(lines) if r"\mathrm{LEFT}_t &:=" in line)
    right_line = next(index for index, line in enumerate(lines) if r"\mathrm{RIGHT}_t &:=" in line)

    assert base_line < left_line
    assert base_line < right_line
    assert r"\mathrm{BASE}_t + 2" in lines[left_line]
    assert r"\mathrm{BASE}_t + 3" in lines[right_line]


def test_to_latex_does_not_repeat_a_named_root_intermediate():
    expr = (ColumnRef(DataColumn.CLOSE) + ConstExpr(1)).as_intermediate("结果")

    latex = expr.to_latex()

    assert latex.count(":=") == 1
    assert r"\text{结果}_t &:=" in latex
    assert "X_t" not in latex


def test_signal_latex_keeps_return_intermediate_and_colors_only_signal_reverse():
    raw = (ColumnRef(DataColumn.CLOSE) + ConstExpr(1)).as_intermediate()
    aligned = SignalAlign(raw, None)
    latex = aligned.to_latex()
    assert r"\mathrm{I1}_t &:=" in latex
    assert r"\operatorname{Resample}_{\textcolor{red}{\$F}}" in latex
    assert r"\left(\mathrm{I1}_t\right)" in latex
    assert latex.count(r"\operatorname{Resample}") == 1
    assert r"\operatorname{Resample}_{\textcolor{red}{\$F}}\left(\min_" not in latex
    assert r"\textcolor{red}{-}" in CompositeExprAdapter("neg", aligned).to_latex()
    assert r"\textcolor{red}{-}" not in CompositeExprAdapter("neg", raw).to_latex()


def test_tanh_public_api_preserves_dataframe_shape_and_metadata():
    products = ["A", "B"]
    values = {"A": [-2.0, 0.0, 1.5], "B": [float("nan"), 0.5, 3.0]}
    expr = ColumnRef(DataColumn.CLOSE).tanh()
    result = expr.evaluate(ctx=_source_context(
        products, {DataColumn.CLOSE: values},
    ))

    pd.testing.assert_frame_equal(
        result, pd.DataFrame(np.tanh(pd.DataFrame(values).to_numpy()), columns=products),
    )
    assert expr._structural_key()[1] == "tanh"
    assert r"\tanh" in expr.to_latex()


def test_where_public_api_matches_direct_node_contract_and_dataframe_semantics():
    products = ["A", "B"]
    values = {"A": [1.0, -2.0], "B": [3.0, -4.0]}
    condition = {"A": [True, False], "B": [False, True]}
    close = ColumnRef(DataColumn.CLOSE)
    expr = close.where(ColumnRef(DataColumn.OPEN) > 0, other=-1.0)
    result = expr.evaluate(ctx=_source_context(
        products,
        {DataColumn.CLOSE: values, DataColumn.OPEN: {
            product: [float(value) for value in product_values]
            for product, product_values in condition.items()
        }},
    ))

    expected = pd.DataFrame(values).where(pd.DataFrame(condition), other=-1.0)
    pd.testing.assert_frame_equal(result, expected)
    assert isinstance(expr, AlphaWhereOp)
    assert expr._operands == expr.operands

    close = ColumnRef(DataColumn.CLOSE)
    public = close.where(close > 0, other=-1.0)
    direct = HostWhereOp(close > 0, close, ConstExpr(-1.0))
    alpha_direct = AlphaWhereOp(close > 0, close, ConstExpr(-1.0))
    function_form = where(close > 0, close, -1.0)
    assert public._structural_key() == direct._structural_key()
    assert direct._structural_key() == alpha_direct._structural_key()
    assert function_form._structural_key() == direct._structural_key()
    assert public.to_latex() == direct.to_latex()


def test_factor_param_raw_expression_nests_through_tanh_and_where():
    nested = FactorParam("NestedExpression", default_value=None)
    child = ParamRef(nested)
    expr = child.tanh().where(child > 0, other=0.0)

    resolved = expr.resolve(
        param_values={"NestedExpression": ColumnRef(DataColumn.CLOSE)}
    )
    expected = ColumnRef(DataColumn.CLOSE).tanh().where(
        ColumnRef(DataColumn.CLOSE) > 0,
        other=0.0,
    )

    assert resolved._structural_key() == expected._structural_key()
    assert not resolved.param_deps
    assert resolved.supports_incremental()


def test_factor_param_wraps_numeric_constants_as_factor_expressions():
    threshold = FactorParam("NumericFactorConstant", default_value=0.001)

    assert isinstance(threshold.default_value, ConstExpr)
    assert threshold.default_value.value == 0.001

    resolved = ParamRef(threshold).resolve()
    assert isinstance(resolved, ConstExpr)
    assert resolved.value == 0.001

    replacement = threshold._value_space.rectify(2)
    assert isinstance(replacement, ConstExpr)
    assert replacement.value == 2


def test_factor_param_preserves_explicit_signal_alignment():
    aligned = SignalAlign(ColumnRef(DataColumn.CLOSE), "5m")
    nested = FactorParam("AlignedNestedExpression", default_value=aligned)

    assert nested.default_value is aligned
    assert ParamRef(nested).resolve()._structural_key() == aligned._structural_key()


def test_factor_param_alias_preserves_nested_signal_frequency():
    nested = FactorParam(
        "NestedFrequencyAlias",
        default_value="Child|N:2m|$F:5m|$Rev",
    )

    assert nested.get_value_alias(nested.default_value) == "Child|N:2m|$F:5m|$Rev"


def test_timedelta_window_can_drive_dynamic_truncation_offsets():
    window = WindowParam("DynamicTruncWindow", default_value="3m")
    index = pd.date_range("2026-01-05 09:00", periods=5, freq="min")
    volume = ColumnRef(DataColumn.VOLUME)
    close = ColumnRef(DataColumn.CLOSE)
    volume_window = volume.rolling(window)
    peak = volume_window.argmax_raw()
    rise = volume_window.truncate(0, peak - 1).argmin_raw()
    fall = volume_window.truncate(peak + 1, volume_window.bars - 1).argmin_raw()
    rise_close = close.rolling(window).truncate(rise, rise).min()
    fall_close = close.rolling(window).truncate(fall, fall).min()
    expr = (rise_close - fall_close) / (fall - rise + 1e-10)

    resolved = expr.resolve(param_values={"DynamicTruncWindow": pd.Timedelta("3m")})
    from tools.factors.adapters.alpha.planning.batch import evaluate_alpha_batch_plan

    result = evaluate_alpha_batch_plan(
        [resolved], EvaluateContext(
            ["P"], DataFreq.MIN1,
            preloaded={("P", DataFreq.MIN1.name): pd.DataFrame({
                DataColumn.VOLUME.name: [5.0, 4.0, 3.0, 2.0, 1.0],
                DataColumn.CLOSE.name: [10.0, 11.0, 12.0, 13.0, 14.0],
            }, index=index)},
            cache={},
        )
    )

    assert result is not None
    assert not result[0].empty


def test_window_param_numeric_string_is_bar_count_integer():
    window = WindowParam("NumericStringWindow", default_value="10")

    assert window.default_value == 10
    assert window.rectify_value("3") == 3


def test_window_bars_preserves_timedelta_dependency_for_frequency_inference():
    window = WindowParam("FrequencyWindow", default_value="9m")
    volume = ColumnRef(DataColumn.VOLUME)
    volume_window = volume.rolling(window)
    expr = volume_window.truncate(0, volume_window.bars - 1).argmin_raw()

    resolved = expr.resolve(param_values={"FrequencyWindow": pd.Timedelta("9m")})

    assert any(ref.value == pd.Timedelta("9m") for ref in resolved.const_refs)


def test_window_latex_keeps_template_parameter_and_formats_resolved_duration():
    window = WindowParam("LatexWindow", default_value="25d")
    volume = ColumnRef(DataColumn.VOLUME)
    volume_window = volume.rolling(window)

    template_latex = volume_window.argmax_raw().to_latex()
    template_bars_latex = volume_window.bars.to_latex()
    assert r"\textcolor{red}{LatexWindow}" in template_latex
    assert r"\mathrm{Bars}\left(\textcolor{red}{LatexWindow}\right)" == template_bars_latex

    resolved = volume_window.resolve(
        param_values={"LatexWindow": pd.Timedelta("25d")},
    )
    resolved_latex = resolved.argmax_raw().to_latex()
    resolved_bars_latex = resolved.bars.to_latex()
    assert r"25\,\mathrm{d}" in resolved_latex
    assert r"25\,\mathrm{d}" in resolved_bars_latex
    assert "days" not in resolved_latex
    assert "00:00:00" not in resolved_latex


def test_intermediate_name_collision_is_detectable():
    class MockFactor:
        _intermediate_factor_data = {}
        _intermediate_alias_index = {}

    e1 = _expr().as_intermediate("X")
    e2 = _expr(seed=2).as_intermediate("X")
    factor = MockFactor()
    factor._intermediate_factor_data = {
        e1._structural_key(): pd.DataFrame({"a": [1.0]}),
        e2._structural_key(): pd.DataFrame({"a": [2.0]}),
    }

    factor._intermediate_alias_index["X"] = e1._structural_key()
    existing = factor._intermediate_alias_index["X"]
    assert existing != e2._structural_key()


def test_cs_zscore_maps_constant_cross_section_to_neutral_values():
    products = ["A", "B", "C"]
    values = {
        "A": [1.0, 1.0, float("nan")],
        "B": [1.0, 2.0, float("nan")],
        "C": [float("nan"), 3.0, 4.0],
    }

    result = ColumnRef(DataColumn.CLOSE).cs_zscore().evaluate(
        ctx=_source_context(products, {DataColumn.CLOSE: values}),
    )

    assert result.loc[0, "A"] == 0.0
    assert result.loc[0, "B"] == 0.0
    assert pd.isna(result.loc[0, "C"])
    assert result.loc[1].notna().all()
    assert result.loc[2].isna().all()


def test_derived_expression_has_no_private_python_evaluator():
    expression = ColumnRef(DataColumn.CLOSE) + 1
    assert not hasattr(expression, "_apply_op")
    assert not hasattr(FactorExpr, "_evaluate")
    assert not hasattr(expression, "_evaluate")


def test_host_adapters_do_not_publish_a_local_factor_expr_alias():
    import tools.factors.adapters.alpha.expression as host_expression

    assert FactorExpr is AlphaFactorExpr
    assert not hasattr(host_expression, "FactorExpr")


def test_constant_leaf_does_not_use_python_expression_evaluator(monkeypatch):
    def reject_python_evaluation(*_args, **_kwargs):
        raise AssertionError("constant leaf must not enter Python expression evaluation")

    monkeypatch.setattr(ConstExpr, "_evaluate", reject_python_evaluation, raising=False)
    assert ConstExpr(7).evaluate(ctx=_source_context([], {})) == 7


def test_cs_ordinal_rank_masks_ineligible_products_and_breaks_ties_by_product_key():
    products = ["B", "A", "C", "D"]
    values = {"B": [10.0], "A": [10.0], "C": [5.0], "D": [8.0]}
    eligible = {"B": [True], "A": [True], "C": [False], "D": [True]}

    result = ColumnRef(DataColumn.CLOSE).cs_ordinal_rank(
        mask=ColumnRef(DataColumn.OPEN) > 0, ascending=False,
    ).evaluate(
        ctx=_source_context(products, {
            DataColumn.CLOSE: values,
            DataColumn.OPEN: {
                product: [float(allowed[0])]
                for product, allowed in eligible.items()
            },
        }),
    )

    expected = pd.DataFrame({"B": [2.0], "A": [1.0], "C": [float("nan")], "D": [3.0]})
    pd.testing.assert_frame_equal(result, expected)


def test_cs_rank_can_rank_only_within_the_eligible_cross_section():
    products = ["B", "A", "C", "D"]
    values = {"B": [10.0], "A": [10.0], "C": [5.0], "D": [8.0]}
    eligible = {"B": [True], "A": [True], "C": [False], "D": [True]}

    result = ColumnRef(DataColumn.CLOSE).cs_rank(
        mask=ColumnRef(DataColumn.OPEN) > 0,
    ).evaluate(
        ctx=_source_context(products, {
            DataColumn.CLOSE: values,
            DataColumn.OPEN: {
                product: [float(allowed[0])]
                for product, allowed in eligible.items()
            },
        }),
    )

    expected = pd.DataFrame({"B": [1.0 / 3.0], "A": [1.0 / 3.0], "C": [float("nan")], "D": [-1.0 / 6.0]})
    pd.testing.assert_frame_equal(result, expected)


def test_cs_ordinal_rank_ascending_orders_lowest_eligible_product_first():
    products = ["B", "A", "C", "D"]
    values = {"B": [10.0], "A": [10.0], "C": [5.0], "D": [8.0]}
    eligible = {"B": [True], "A": [True], "C": [False], "D": [True]}

    result = ColumnRef(DataColumn.CLOSE).cs_ordinal_rank(
        mask=ColumnRef(DataColumn.OPEN) > 0,
    ).evaluate(
        ctx=_source_context(products, {
            DataColumn.CLOSE: values,
            DataColumn.OPEN: {
                product: [float(allowed[0])]
                for product, allowed in eligible.items()
            },
        }),
    )

    expected = pd.DataFrame({"B": [3.0], "A": [2.0], "C": [float("nan")], "D": [1.0]})
    pd.testing.assert_frame_equal(result, expected)


def test_one_bar_normalized_time_center_is_neutral_on_observed_values():
    products = ["A", "B"]
    values = {"A": [4.0, float("nan")], "B": [2.0, 3.0]}

    result = HostRollingOp(
        "rolling_argmin", ConstExpr(1), ColumnRef(DataColumn.CLOSE),
    ).evaluate(
        ctx=_source_context(products, {DataColumn.CLOSE: values}),
    )

    expected = pd.DataFrame({"A": [0.0, float("nan")], "B": [0.0, 0.0]})
    pd.testing.assert_frame_equal(result, expected)


def test_undefined_constant_cross_section_ic_propagates_as_nan():
    products = ["A", "B"]
    signal = {"A": [0.0, 0.0], "B": [0.0, 0.0]}
    returns = {"A": [1.0, 2.0], "B": [3.0, 1.0]}

    result = CrossSectionalExprAdapter(
        "cs_spearman", ColumnRef(DataColumn.CLOSE), ColumnRef(DataColumn.OPEN),
    ).evaluate(ctx=_source_context(products, {
        DataColumn.CLOSE: signal, DataColumn.OPEN: returns,
    }))

    assert result["IC"].isna().all()


def test_cross_section_ic_empty_panel_preserves_multiindex_shape():
    index = pd.MultiIndex.from_arrays(
        [
            pd.to_datetime(["2024-01-02", "2024-01-03"]),
            pd.to_datetime(["2024-01-02 09:00", "2024-01-03 09:00"]),
        ],
        names=["交易日", "数据源时间"],
    )
    empty = pd.DataFrame(index=index[:0])
    products = ["A", "B"]
    context = EvaluateContext(
        products=products, freq=DataFreq.MIN1, cache={},
        preloaded={
            (product, DataFreq.MIN1.name): pd.DataFrame(
                {DataColumn.CLOSE.name: [], DataColumn.OPEN.name: []},
                index=empty.index,
            )
            for product in products
        },
    )

    result = CrossSectionalExprAdapter(
        "cs_spearman", ColumnRef(DataColumn.CLOSE), ColumnRef(DataColumn.OPEN),
    ).evaluate(ctx=context)

    assert result.empty
    assert isinstance(result.index, pd.MultiIndex)
    assert result.index.names == index.names


def test_cross_section_ic_restores_tuple_intersection_to_multiindex():
    index = pd.MultiIndex.from_arrays(
        [
            pd.to_datetime(["2024-01-02", "2024-01-03"]),
            pd.to_datetime(["2024-01-02 09:00", "2024-01-03 09:00"]),
        ],
        names=["交易日", "数据源时间"],
    )
    products = ["A", "B"]
    left = {"A": [1.0, 2.0], "B": [2.0, 1.0]}
    right = {"A": [2.0, 1.0], "B": [1.0, 2.0]}

    result = CrossSectionalExprAdapter(
        "cs_spearman", ColumnRef(DataColumn.CLOSE), ColumnRef(DataColumn.OPEN),
    ).evaluate(ctx=_source_context(products, {
        DataColumn.CLOSE: left, DataColumn.OPEN: right,
    }, index=index))

    assert isinstance(result.index, pd.MultiIndex)
    assert result.index.names == index.names
