import numpy as np
import pandas as pd
import pytest

from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.expression import (
    EvaluateContext,
    TradeResearchFactorExpr as FactorExpr,
)
from tools.factors.adapters.alpha.refs import ColumnRef
from tools.factors.adapters.alpha.planning.batch import evaluate_alpha_batch_plan


@pytest.fixture(autouse=True)
def _require_alpha_plan():
    from tools.factors.adapters.alpha.planning import batch as alpha_batch_plan

    assert not hasattr(alpha_batch_plan, "_PlanBuilder")


def _ctx(values: np.ndarray) -> EvaluateContext:
    frame = pd.DataFrame({DataColumn.CLOSE.name: values})
    return EvaluateContext(
        products=['A'],
        freq=DataFreq.MIN1,
        preloaded={('A', DataFreq.MIN1.name): frame},
        cache={},
    )


def test_shared_plan_executes_multiple_factors_and_cse_once(monkeypatch):
    from alpha import BatchPlan

    original_execute_panel = BatchPlan.execute_panel
    calls = 0

    def track_native_execution(plan, *args, **kwargs):
        nonlocal calls
        calls += 1
        return original_execute_panel(plan, *args, **kwargs)

    monkeypatch.setattr(BatchPlan, "execute_panel", track_native_execution)
    values = np.linspace(1.0, 100.0, 400)
    close = ColumnRef(DataColumn.CLOSE)
    first = close.rolling(20).semantics(min_periods=1).mean()
    second = first.rolling(10).semantics(min_periods=2).std()
    combined = second + first

    outputs = evaluate_alpha_batch_plan([first, second, combined], _ctx(values))
    assert outputs is not None
    close_series = pd.Series(values)
    expected_first = close_series.rolling(20, min_periods=1).mean().to_numpy()
    expected_second = (
        pd.Series(expected_first).rolling(10, min_periods=2).std().to_numpy()
    )
    np.testing.assert_allclose(outputs[0]['A'].to_numpy(), expected_first)
    np.testing.assert_allclose(outputs[1]['A'].to_numpy(), expected_second)
    np.testing.assert_allclose(
        outputs[2]['A'].to_numpy(), expected_second + expected_first,
    )
    assert calls == 1


def test_host_factor_evaluation_executes_alpha_native_batch_plan(monkeypatch):
    from alpha import BatchPlan

    original_execute_panel = BatchPlan.execute_panel
    calls = 0

    def track_native_execution(plan, *args, **kwargs):
        nonlocal calls
        calls += 1
        return original_execute_panel(plan, *args, **kwargs)

    monkeypatch.setattr(BatchPlan, "execute_panel", track_native_execution)
    values = np.arange(1.0, 9.0)
    close = ColumnRef(DataColumn.CLOSE)

    result = (close.rolling(3).mean() + close.shift(1)).evaluate(
        ctx=_ctx(values),
    )

    assert calls == 1
    expected = pd.Series(values).rolling(3).mean() + pd.Series(values).shift(1)
    np.testing.assert_allclose(
        result["A"].to_numpy(), expected.to_numpy(), equal_nan=True,
    )


def test_shared_batch_entry_routes_alpha_graphs_away_from_host_plan(monkeypatch):
    values = np.arange(8, dtype=float)
    close = ColumnRef(DataColumn.CLOSE)
    rolling = close.rolling(3).mean()
    shifted = close.shift(2)

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("host batch plan builder was used")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([rolling, shifted], _ctx(values))

    assert outputs is not None
    np.testing.assert_allclose(
        outputs[0]["A"].to_numpy(), [np.nan, np.nan, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        equal_nan=True,
    )
    np.testing.assert_allclose(
        outputs[1]["A"].to_numpy(), [np.nan, np.nan, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0],
        equal_nan=True,
    )


def test_common_duration_rolling_routes_through_alpha_rust(monkeypatch):
    values = np.arange(1.0, 9.0)
    expression = ColumnRef(DataColumn.CLOSE).rolling("3min").mean()

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("duration rolling used the host batch plan")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([expression], _ctx(values))

    assert outputs is not None
    np.testing.assert_allclose(
        outputs[0]["A"].to_numpy(),
        pd.Series(values).rolling(3).mean().to_numpy(),
        equal_nan=True,
    )


def test_heterogeneous_duration_rolling_routes_through_alpha_rust(monkeypatch):
    from types import SimpleNamespace

    class Product:
        def __init__(self, day_periods):
            self.MIN1 = SimpleNamespace(day_periods=day_periods)

    products = (Product(10), Product(20))
    index = pd.date_range("2026-01-05 09:00", periods=75, freq="min")
    preloaded = {
        (product, DataFreq.MIN1.name): pd.DataFrame(
            {DataColumn.CLOSE.name: np.arange(1.0, 76.0)}, index=index,
        )
        for product in products
    }
    ctx = EvaluateContext(
        products=products, freq=DataFreq.MIN1, preloaded=preloaded, cache={},
    )
    expression = (
        ColumnRef(DataColumn.CLOSE)
        .rolling("2d30min")
        .semantics(min_periods=1)
        .mean()
    )

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("heterogeneous rolling used the host batch plan")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([expression], ctx)

    assert outputs is not None
    np.testing.assert_allclose(
        outputs[0].iloc[-1].to_numpy(), [50.5, 40.5],
    )


def test_cross_sectional_batch_routes_through_alpha_rust(monkeypatch):
    products = ("A", "B", "C")
    preloaded = {
        (product, DataFreq.MIN1.name): pd.DataFrame(
            {DataColumn.CLOSE.name: [value]}, index=pd.Index([0]),
        )
        for product, value in zip(products, (1.0, 2.0, 3.0), strict=True)
    }
    context = EvaluateContext(
        products=products, freq=DataFreq.MIN1, preloaded=preloaded, cache={},
    )
    expression = ColumnRef(DataColumn.CLOSE).cs_rank()

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("host cross-sectional plan builder was used")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([expression], context)

    assert outputs is not None
    np.testing.assert_allclose(
        outputs[0].iloc[0].to_numpy(), [-1.0 / 6.0, 1.0 / 6.0, 0.5],
    )


def test_plan_reuses_a_repeated_subexpression_in_the_same_dag():
    values = np.linspace(1.0, 100.0, 200)
    close = ColumnRef(DataColumn.CLOSE)
    first = close.rolling(20).semantics(min_periods=1).mean()
    repeated = first + first
    outputs = evaluate_alpha_batch_plan([first, repeated], _ctx(values))
    assert outputs is not None
    np.testing.assert_allclose(
        outputs[1]['A'].to_numpy(), 2.0 * outputs[0]['A'].to_numpy(),
    )


def test_plan_supports_where_and_comparison_nodes():
    from alpha.factor import where

    values = np.linspace(1.0, 100.0, 120)
    close = ColumnRef(DataColumn.CLOSE)
    mean = close.rolling(10).semantics(min_periods=1).mean()
    expression = where(close > 50, mean, 0.0)
    outputs = evaluate_alpha_batch_plan([expression], _ctx(values))
    assert outputs is not None
    expected = np.where(values > 50, pd.Series(values).rolling(10, min_periods=1).mean(), 0.0)
    np.testing.assert_allclose(outputs[0]['A'].to_numpy(), expected)


def test_plan_supports_extrema_and_ema_rolling_ops():
    values = np.linspace(1.0, 100.0, 300)
    close = ColumnRef(DataColumn.CLOSE)
    series = pd.Series(values)
    cases = {
        'min': (close.rolling(20).semantics(min_periods=1).min(), series.rolling(20, min_periods=1).min()),
        'max': (close.rolling(20).semantics(min_periods=1).max(), series.rolling(20, min_periods=1).max()),
    }
    outputs = evaluate_alpha_batch_plan([expr for expr, _ in cases.values()], _ctx(values))
    assert outputs is not None
    for output, (_, expected) in zip(outputs, cases.values(), strict=True):
        np.testing.assert_allclose(output['A'].to_numpy(), expected.to_numpy())


def test_plan_supports_ema_rolling_op():
    values = np.linspace(1.0, 100.0, 300)
    close = ColumnRef(DataColumn.CLOSE)
    outputs = evaluate_alpha_batch_plan([
        close.rolling(20).semantics(min_periods=1).ema(),
    ], _ctx(values))
    assert outputs is not None
    expected = pd.Series(values).ewm(span=20, min_periods=1, adjust=False).mean()
    np.testing.assert_allclose(outputs[0]['A'].to_numpy(), expected.to_numpy(), rtol=1e-10)


def test_fixed_rolling_quantile_routes_through_alpha_rust(monkeypatch):
    values = np.arange(1.0, 9.0)
    expression = (
        ColumnRef(DataColumn.CLOSE).rolling(4)
        .semantics(min_periods=2).quantile(0.25)
    )

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("host rolling-quantile plan was used")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([expression], _ctx(values))

    assert outputs is not None
    expected = pd.Series(values).rolling(4, min_periods=2).quantile(0.25)
    np.testing.assert_allclose(
        outputs[0]["A"].to_numpy(), expected.to_numpy(), equal_nan=True,
    )

    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    spec = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=("A",),
    )
    assert spec is not None
    assert spec["nodes"][-1] == {
        "kind": "rolling", "child": 0, "window": 4, "op": "quantile",
        "min_periods": 2, "propagate_nan": True, "quantile": 0.25,
    }


def test_fixed_rolling_pair_routes_through_alpha_rust(monkeypatch):
    from alpha.factor import NanPolicy

    close_values = np.asarray([1.0, 3.0, 2.0, 6.0, 5.0, 9.0])
    other_values = np.asarray([2.0, 1.0, 4.0, 3.0, 8.0, 7.0])
    index = pd.RangeIndex(len(close_values))
    context = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1,
        preloaded={
            ("A", DataFreq.MIN1.name): pd.DataFrame(
                {
                    DataColumn.CLOSE.name: close_values,
                    DataColumn.OPEN.name: other_values,
                }, index=index,
            ),
        },
        cache={},
    )
    close = ColumnRef(DataColumn.CLOSE)
    opening = ColumnRef(DataColumn.OPEN)
    window = close.rolling(3).semantics(min_periods=2, nan_policy=NanPolicy.SKIP)
    expressions = [window.corr(opening), window.cov(opening)]

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("host rolling-pair plan was used")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan(expressions, context)

    assert outputs is not None
    close_series = pd.Series(close_values)
    opening_series = pd.Series(other_values)
    expected = [
        close_series.rolling(3, min_periods=2).corr(opening_series),
        close_series.rolling(3, min_periods=2).cov(opening_series),
    ]
    for output, reference in zip(outputs, expected, strict=True):
        np.testing.assert_allclose(
            output["A"].to_numpy(), reference.to_numpy(), equal_nan=True,
        )


def test_batch_and_incremental_plans_share_node_identity():
    from tools.factors.adapters.alpha.planning.batch import alpha_plan_identity
    from tools.factors.adapters.alpha.execution.compiler import (
        compile_incremental_factors,
    )

    close = ColumnRef(DataColumn.CLOSE)
    first = close.rolling(20).mean()
    second = first.rolling(10).std()
    from tools.factors.adapters.alpha.expression import semantic_structural_key

    batch_keys = {
        semantic_structural_key(key)
        for key in alpha_plan_identity([first, second])
        if key[0] != 'ConstExpr'
    }
    streaming = compile_incremental_factors(
        {'first': first, 'second': second}, ('A',), source_freq=DataFreq.MIN1,
    )
    streaming_keys = {
        key[0] if len(key) == 2 and key[1] == "" else key
        for plan in streaming._plan.plans
        for key in plan.node_keys
    }
    streaming_keys = {key for key in streaming_keys if key[0] != "ConstExpr"}
    assert batch_keys == streaming_keys


def test_plan_supports_unary_and_shift_nodes(monkeypatch):
    values = np.linspace(1.0, 100.0, 200)
    close = ColumnRef(DataColumn.CLOSE)
    shifted = close.shift(3)
    negated = close.rolling(10).semantics(min_periods=1).mean().neg()

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError("shift entered the legacy batch builder")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([shifted, negated], _ctx(values))
    assert outputs is not None
    assert np.isnan(outputs[0]['A'].to_numpy()[:3]).all()
    np.testing.assert_allclose(outputs[0]['A'].to_numpy()[3:], values[:-3])
    expected = -pd.Series(values).rolling(10, min_periods=1).mean().to_numpy()
    np.testing.assert_allclose(outputs[1]['A'].to_numpy(), expected)


def test_plan_supports_bar_count_scope(monkeypatch):
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
    from tools.factors.adapters.alpha.scopes.lookback import scope_bars

    values = np.arange(20, dtype=float)
    close = ColumnRef(DataColumn.CLOSE)
    expression = GroupByScopeExprAdapter(scope_bars(3), close).mean()

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("host group-scope plan builder was used")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([expression], _ctx(values))
    assert outputs is not None
    expected = []
    for start in range(0, len(values), 3):
        group = values[start:start + 3]
        expected.extend(np.cumsum(group) / np.arange(1, len(group) + 1))
    np.testing.assert_allclose(outputs[0]['A'].to_numpy(), expected)


def test_calendar_group_scope_routes_through_alpha_rust(monkeypatch):
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
    from tools.factors.adapters.alpha.scopes.lookback import scope_trading_day
    from tools.factors.adapters.alpha.inputs.timeline import PanelTimeline

    product = "A"
    index = pd.to_datetime([
        "2025-01-02 09:01", "2025-01-02 09:02",
        "2025-01-03 09:01", "2025-01-03 09:02",
    ])
    frame = pd.DataFrame({DataColumn.CLOSE.name: [1.0, 3.0, 10.0, 14.0]}, index=index)
    timeline = PanelTimeline(
        index=index,
        products=(product,),
        trading_days=pd.Index(["2025-01-02", "2025-01-02", "2025-01-03", "2025-01-03"]),
        observed_mask=pd.DataFrame({product: True}, index=index),
        same_session=True,
    )
    context = EvaluateContext(
        products=(product,), freq=DataFreq.MIN1,
        preloaded={(product, DataFreq.MIN1.name): frame},
        panel_timeline=timeline, cache={},
    )
    expression = GroupByScopeExprAdapter(
        scope_trading_day(), ColumnRef(DataColumn.CLOSE),
    ).mean()

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("host trading-day group plan was used")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([expression], context)

    assert outputs is not None
    np.testing.assert_allclose(
        outputs[0][product].to_numpy(), [1.0, 2.0, 10.0, 12.0],
    )


def test_fixed_group_quantile_routes_through_alpha_rust(monkeypatch):
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
    from tools.factors.adapters.alpha.scopes.lookback import scope_bars

    values = np.arange(1.0, 9.0)
    expression = GroupByScopeExprAdapter(
        scope_bars(4), ColumnRef(DataColumn.CLOSE),
    ).quantile(0.5)

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("host group-quantile plan was used")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([expression], _ctx(values))

    assert outputs is not None
    np.testing.assert_allclose(
        outputs[0]["A"].to_numpy(), [1.0, 1.5, 2.0, 2.5, 5.0, 5.5, 6.0, 6.5],
    )


def test_nested_fixed_group_scope_stays_on_alpha_rust(monkeypatch):
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
    from tools.factors.adapters.alpha.scopes.lookback import scope_bars

    values = np.arange(1.0, 9.0)
    close = ColumnRef(DataColumn.CLOSE)
    grouped = GroupByScopeExprAdapter(scope_bars(4), close).mean()
    expression = grouped + close

    def reject_host_builder(*args, **kwargs):
        raise AssertionError("nested host group-scope plan was used")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_host_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([expression], _ctx(values))

    assert outputs is not None
    np.testing.assert_allclose(
        outputs[0]["A"].to_numpy(), [2.0, 3.5, 5.0, 6.5, 10.0, 11.5, 13.0, 14.5],
    )


def test_fixed_group_scope_bridge_serializes_through_alpha():
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
    from tools.factors.adapters.alpha.scopes.lookback import scope_bars
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    expression = GroupByScopeExprAdapter(
        scope_bars(3), ColumnRef(DataColumn.CLOSE),
    ).mean()
    spec = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=("A",),
    )

    assert spec is not None
    assert spec["nodes"][-1] == {
        "kind": "scope", "child": 0, "count": 3, "op": "mean",
        "min_periods": 1, "propagate_nan": True, "sessions": [],
    }


def test_fixed_group_quantile_bridge_serializes_through_alpha():
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
    from tools.factors.adapters.alpha.scopes.lookback import scope_bars
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    expression = GroupByScopeExprAdapter(
        scope_bars(3), ColumnRef(DataColumn.CLOSE),
    ).quantile(0.75)
    spec = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=("A",),
    )

    assert spec is not None
    assert spec["nodes"][-1] == {
        "kind": "scope", "child": 0, "count": 3, "op": "quantile",
        "min_periods": 1, "propagate_nan": True, "sessions": [],
        "quantile": 0.75,
    }


def test_trading_day_group_bridge_serializes_alpha_boundary_event():
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
    from tools.factors.adapters.alpha.scopes.lookback import scope_trading_day
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    expression = GroupByScopeExprAdapter(
        scope_trading_day(), ColumnRef(DataColumn.CLOSE),
    ).mean()
    spec = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=("A",),
    )

    assert spec is not None
    assert spec["boundaries"] == ["trading_day_start"]
    assert spec["nodes"][-1] == {
        "kind": "session_reset", "child": 0, "boundary": 1,
        "op": "mean", "min_periods": 1, "propagate_nan": True,
    }


def test_unsupported_nodes_are_explicit_blockers():
    from tools.factors.adapters.alpha.refs import ParamRef
    from tools.factors.adapters.alpha.planning.batch import unsupported_alpha_plan_nodes
    from tools.parameters import TypeParam

    blocker = ParamRef(TypeParam("M", default_value=1, typ=int))
    assert "ParamRef" in unsupported_alpha_plan_nodes(blocker)


def test_plan_diagnostics_use_alpha_capabilities_for_cross_sectional_nodes():
    from tools.factors.adapters.alpha.planning.batch import unsupported_alpha_plan_nodes

    expression = ColumnRef(DataColumn.CLOSE).cs_rank()

    assert unsupported_alpha_plan_nodes(expression) == ()


def test_public_evaluate_never_falls_back_to_python_factor_math():
    import pytest

    class UnsupportedFactor(FactorExpr):
        def _structural_key(self):
            return (type(self).__name__,)

        def _evaluate(self, ctx):
            raise AssertionError("legacy Python factor evaluation was invoked")

    with pytest.raises(RuntimeError, match="no Alpha Rust execution plan"):
        UnsupportedFactor().evaluate(ctx=_ctx(np.arange(4, dtype=float)))


def test_public_evaluate_requires_an_explicit_context():
    import pytest

    with pytest.raises(TypeError, match="unexpected keyword argument 'products'"):
        ColumnRef(DataColumn.CLOSE).evaluate(products=("A",), freq=DataFreq.MIN1)


def test_public_evaluate_compiles_supported_factor_math_to_rust():
    from tools.factors.adapters.alpha.rolling.op import HostRollingOp

    assert not hasattr(HostRollingOp, "_evaluate")
    expression = ColumnRef(DataColumn.CLOSE).rolling(3).mean()
    values = np.arange(8, dtype=float)
    result = expression.evaluate(ctx=_ctx(values))
    np.testing.assert_allclose(
        result["A"].to_numpy(),
        pd.Series(values).rolling(3).mean().to_numpy(),
        equal_nan=True,
    )


def test_all_rolling_operators_enter_the_plan_without_a_whitelist():
    values = np.random.default_rng(2).standard_normal(300)
    close = ColumnRef(DataColumn.CLOSE)
    expressions = [
        close.rolling(20).semantics(min_periods=20).linreg_slope(),
        close.rolling(20).semantics(min_periods=20).linreg_r2(),
        close.rolling(20).semantics(min_periods=20).linreg_tstat(),
        close.rolling(20).semantics(min_periods=20).linreg_resid_std(),
    ]
    outputs = evaluate_alpha_batch_plan(expressions, _ctx(values))
    assert outputs is not None
    from tests.factors.alpha_rolling import linear_metric
    frame = pd.DataFrame({DataColumn.CLOSE.name: values})
    for output, op in zip(outputs, [
        'rolling_linreg_slope', 'rolling_linreg_r2',
        'rolling_linreg_tstat', 'rolling_linreg_resid_std',
    ], strict=True):
        expected = np.array([linear_metric(values[max(0, row-19):row+1], op, 20)
                             for row in range(len(frame))])
        np.testing.assert_allclose(
            output['A'].to_numpy(), expected, equal_nan=True, rtol=1e-9, atol=1e-10,
        )


def test_bar_since_uses_alpha_plan_without_legacy_builder(monkeypatch):
    from tools.factors.adapters.alpha.bar_search import bar_since
    from tools.factors.adapters.alpha.scopes.lookback import scope_bars

    values = np.arange(30, dtype=float)
    close = ColumnRef(DataColumn.CLOSE)
    expression = bar_since(close > 12, scope=scope_bars(10))

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError("legacy batch planner handled Alpha bar search")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)
    outputs = evaluate_alpha_batch_plan([expression], _ctx(values))
    assert outputs is not None
    expected = []
    for start in range(0, len(values), 10):
        last = None
        for index in range(start, min(start + 10, len(values))):
            if values[index] > 12:
                last = index
            expected.append(index - last if last is not None else index - start)
    np.testing.assert_allclose(outputs[0]['A'].to_numpy(), expected)


def test_existing_tools_factor_can_emit_bridge_plan_json():
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    close = ColumnRef(DataColumn.CLOSE)
    spec = alpha_plan_spec((close.rolling(5).mean() + 1.0))
    assert spec is not None
    assert spec['columns'] == ['CLOSE']
    assert [node['kind'] for node in spec['nodes']] == ['column', 'rolling', 'const', 'binary']


def test_bridge_plan_preserves_both_inputs_of_rolling_pair_operators():
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec
    from tools.factors.adapters.alpha.refs import ConstExpr
    from tools.factors.adapters.alpha.rolling.op import HostRollingOp

    close = ColumnRef(DataColumn.CLOSE)
    opening = ColumnRef(DataColumn.OPEN)
    expressions = (
        close.rolling(5).corr(opening),
        HostRollingOp("rolling_cov", ConstExpr(5), close, opening),
    )

    for expression, operation in zip(expressions, ("corr", "cov"), strict=True):
        spec = alpha_plan_spec(expression, source_freq=DataFreq.MIN1, products=("A",))

        assert spec is not None
        pair = spec["nodes"][-1]
        assert pair["kind"] == "rolling_pair"
        assert pair["op"] == operation
        assert pair["left"] != pair["right"]


def test_bridge_plan_compiles_legacy_rolling_extrema_and_regression_to_alpha_nodes():
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    close = ColumnRef(DataColumn.CLOSE)
    expressions = {
        "argmax": close.rolling(5).argmax(),
        "argmin_raw": close.rolling(5).argmin_raw(),
        "linreg_slope": close.rolling(5).linreg_slope(),
        "linreg_r2": close.rolling(5).linreg_r2(),
        "linreg_tstat": close.rolling(5).linreg_tstat(),
        "linreg_resid_std": close.rolling(5).linreg_resid_std(),
    }

    for operation, expression in expressions.items():
        spec = alpha_plan_spec(
            expression, source_freq=DataFreq.MIN1, products=("A",),
        )

        assert spec is not None, operation
        assert spec["nodes"][-1]["op"] == operation


def test_bridge_plan_compiles_product_specific_duration_regression_windows():
    from types import SimpleNamespace

    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    class Product:
        def __init__(self, day_periods):
            self.MIN1 = SimpleNamespace(day_periods=day_periods)

    products = (Product(390), Product(480))
    expression = ColumnRef(DataColumn.CLOSE).rolling(pd.Timedelta(days=1)).linreg_slope()
    spec = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=products,
    )

    assert spec is not None
    assert spec["nodes"][-1] == {
        "kind": "rolling_dynamic", "child": 0, "windows": [390, 480],
        "op": "linreg_slope", "quantile": None,
        "min_periods": [390, 480], "propagate_nan": True,
    }


def test_warmup_only_plan_resolves_session_windows_without_runtime_calendar():
    from alpha.factor import warmup_requirements
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    expression = ColumnRef(DataColumn.CLOSE).rolling(
        pd.Timedelta(days=2),
    ).mean().rolling(5).std()
    spec = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=("T",),
        warmup_only=True,
    )

    assert spec is not None
    sessions = [node for node in spec["nodes"] if node["kind"] == "session_rolling"]
    assert len(sessions) == 1
    assert sessions[0]["lookback_sessions"] == 2
    assert sessions[0]["sessions"] == []
    requirement = warmup_requirements(spec)["combined"]
    assert requirement["trading_days"] == 2
    assert requirement["source_bars"] == 4


def test_compat_plan_rejects_truncated_but_compiles_match_distance():
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec
    from tools.factors import scope_bars

    close = ColumnRef(DataColumn.CLOSE)
    truncated = alpha_plan_spec(close.rolling(5).truncate(0, 2).mean())
    assert truncated['nodes'][-1]['trunc_start'] == 0
    assert truncated['nodes'][-1]['trunc_end'] == 2
    from tools.factors import CANDIDATE, CURRENT, bar_distance
    condition = CURRENT - CANDIDATE > 0
    spec = alpha_plan_spec(bar_distance(close, condition, scope=scope_bars(3)))
    assert spec['nodes'][-1]['kind'] == 'search' 


def test_compat_plan_emits_per_product_dynamic_windows():
    from types import SimpleNamespace
    from tools.factors import window_bars
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    class Product:
        def __init__(self, periods): self.MIN1 = SimpleNamespace(day_periods=periods)
        def __hash__(self): return id(self)
    products = (Product(10), Product(20))
    expression = ColumnRef(DataColumn.CLOSE).rolling(window_bars('2d')).mean()
    spec = alpha_plan_spec(expression, source_freq=DataFreq.MIN1, products=products)
    node = spec['nodes'][-1]
    assert node['kind'] == 'rolling_dynamic'
    assert node['windows'] == [20, 40]


def test_batch_250d_compiles_to_rust_session_rolling(monkeypatch):
    from tools.factors import window_bars
    from tools.factors.adapters.alpha.expression import EvaluateContext
    from tools.factors.adapters.alpha.refs import ColumnRef
    from tools.factors.adapters.alpha.inputs.timeline import build_panel_timeline

    index = pd.date_range('2026-01-05', periods=4, freq='min')
    frame = pd.DataFrame({'CLOSE': [1.0, 2.0, 3.0, 4.0]}, index=index)
    timeline = build_panel_timeline(('A',), DataFreq.MIN1, {('A', 'MIN1'): frame})
    ctx = EvaluateContext(
        products=('A',), freq=DataFreq.MIN1, cache={},
        preloaded={('A', 'MIN1'): frame}, panel_timeline=timeline,
    )

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError("session rolling used the legacy batch builder")

    monkeypatch.setattr(
        'tools.factors.adapters.alpha.planning.batch._PlanBuilder',
        reject_legacy_builder, raising=False)
    result = ColumnRef(DataColumn.CLOSE).rolling(window_bars('250d')).mean().evaluate(ctx=ctx)
    np.testing.assert_allclose(result['A'].to_numpy(), [1.0, 1.5, 2.0, 2.5])


def test_product_specific_duration_shift_routes_through_alpha_rust(monkeypatch):
    from types import SimpleNamespace

    class Product:
        def __init__(self, day_periods):
            self.MIN1 = SimpleNamespace(day_periods=day_periods)

    products = (Product(2), Product(3))
    index = pd.date_range('2026-01-05 09:00', periods=6, freq='min')
    preloaded = {
        (products[0], DataFreq.MIN1.name): pd.DataFrame(
            {DataColumn.CLOSE.name: np.arange(6, dtype=float)}, index=index,
        ),
        (products[1], DataFreq.MIN1.name): pd.DataFrame(
            {DataColumn.CLOSE.name: np.arange(10, 16, dtype=float)}, index=index,
        ),
    }
    ctx = EvaluateContext(
        products=products, freq=DataFreq.MIN1, preloaded=preloaded, cache={},
    )
    expression = ColumnRef(DataColumn.CLOSE).shift('1d')

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError('product-specific shift used the legacy batch builder')

    monkeypatch.setattr(
        'tools.factors.adapters.alpha.planning.batch._PlanBuilder',
        reject_legacy_builder, raising=False)
    result = expression.evaluate(ctx=ctx)

    np.testing.assert_allclose(
        result[products[0]].to_numpy(), [np.nan, np.nan, 0.0, 1.0, 2.0, 3.0],
        equal_nan=True,
    )
    np.testing.assert_allclose(
        result[products[1]].to_numpy(), [np.nan, np.nan, np.nan, 10.0, 11.0, 12.0],
        equal_nan=True,
    )


def test_scalar_truncated_rolling_routes_through_alpha_rust(monkeypatch):
    index = pd.date_range('2026-01-05 09:00', periods=8, freq='min')
    frame = pd.DataFrame(
        {DataColumn.CLOSE.name: np.arange(10.0, 18.0)}, index=index,
    )
    ctx = EvaluateContext(
        products=('A',), freq=DataFreq.MIN1,
        preloaded={('A', DataFreq.MIN1.name): frame}, cache={},
    )
    expression = (
        ColumnRef(DataColumn.CLOSE)
        .rolling(5).semantics(min_periods=1).truncate(0, 2).mean()
    )

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError('truncated rolling used the legacy batch builder')

    monkeypatch.setattr(
        'tools.factors.adapters.alpha.planning.batch._PlanBuilder',
        reject_legacy_builder, raising=False)
    result = expression.evaluate(ctx=ctx)

    np.testing.assert_allclose(
        result['A'].to_numpy(), [10.0, 10.5, 11.0, 11.0, 11.0, 12.0, 13.0, 14.0],
    )


def test_factor_bounded_truncated_rolling_routes_through_alpha_rust(monkeypatch):
    index = pd.date_range('2026-01-05 09:00', periods=8, freq='min')
    frame = pd.DataFrame(
        {
            DataColumn.CLOSE.name: np.arange(10.0, 18.0),
            DataColumn.OPEN.name: np.zeros(8),
        },
        index=index,
    )
    ctx = EvaluateContext(
        products=('A',), freq=DataFreq.MIN1,
        preloaded={('A', DataFreq.MIN1.name): frame}, cache={},
    )
    expression = (
        ColumnRef(DataColumn.CLOSE)
        .rolling(3).semantics(min_periods=1)
        .truncate(ColumnRef(DataColumn.OPEN), ColumnRef(DataColumn.OPEN))
        .mean()
    )

    def reject_legacy_builder(*args, **kwargs):
        raise AssertionError('factor-bounded rolling used the legacy batch builder')

    monkeypatch.setattr(
        'tools.factors.adapters.alpha.planning.batch._PlanBuilder',
        reject_legacy_builder, raising=False)
    result = expression.evaluate(ctx=ctx)

    np.testing.assert_allclose(
        result['A'].to_numpy(), [10.0, 10.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0],
    )


def test_compat_plan_emits_scalar_truncation():
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    expression = ColumnRef(DataColumn.CLOSE).rolling(5).truncate(1, 3).mean()
    spec = alpha_plan_spec(expression, source_freq=DataFreq.MIN1, products=('A',))
    node = spec['nodes'][-1]
    assert node['trunc_start'] == 1
    assert node['trunc_end'] == 3


def test_compat_plan_emits_dynamic_truncation_children():
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    expression = ColumnRef(DataColumn.CLOSE).rolling(5).truncate(ColumnRef(DataColumn.CLOSE), 2).mean()
    spec = alpha_plan_spec(expression, source_freq=DataFreq.MIN1, products=('A',))
    node = spec['nodes'][-1]
    assert node['trunc_start_child'] is not None
    assert node['trunc_end'] == 2


def test_interval_bars_compiles_to_bar_count_and_drives_truncation():
    from tools.factors import interval_bars
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    counts = interval_bars(1, 3)
    assert counts.op_name == 'interval_bars:1:3'
    expression = ColumnRef(DataColumn.CLOSE).rolling(5).truncate(counts, 2).mean()
    spec = alpha_plan_spec(expression, source_freq=DataFreq.MIN1, products=('A',))
    kinds = [node['kind'] for node in spec['nodes']]
    assert 'bar_count' in kinds
    assert spec['nodes'][-1]['trunc_start_child'] is not None


def test_calendar_groupby_scope_uses_alpha_boundary_reset():
    from types import SimpleNamespace
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
    from tools.factors.adapters.alpha.scopes.lookback import scope_trading_day

    calendar = SimpleNamespace(sessions=(
        SimpleNamespace(start_ns=0, end_ns=10, bar_count=3),
        SimpleNamespace(start_ns=11, end_ns=20, bar_count=4),
    ))
    expression = GroupByScopeExprAdapter(scope_trading_day(), ColumnRef(DataColumn.CLOSE)).mean()
    spec = alpha_plan_spec(expression, source_freq=DataFreq.MIN1, products=('A',), session_calendar=calendar)
    node = spec['nodes'][-1]
    assert node['kind'] == 'session_reset'
    assert spec['nodes'][node['boundary']]['kind'] == 'boundary'
