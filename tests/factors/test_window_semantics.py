import pytest

from alpha.factor.semantics import (
    DEFAULT_MIN_PERIODS,
    DEFAULT_NAN_POLICY,
    NanPolicy,
    WindowSemantics,
)


def test_defaults_follow_upstream_full_window_nan_propagation():
    semantics = WindowSemantics(20)
    assert DEFAULT_MIN_PERIODS is None
    assert DEFAULT_NAN_POLICY is NanPolicy.PROPAGATE
    assert semantics.min_periods_for("mean") == 20
    assert semantics.nan_policy is NanPolicy.PROPAGATE


def test_partial_warmup_requires_an_explicit_minimum(monkeypatch):
    import pandas as pd

    from tools.data.types import DataColumn, DataFreq
    from tools.factors.adapters.alpha.expression import EvaluateContext
    from tools.factors.adapters.alpha.refs import ConstExpr
    from tools.factors.adapters.alpha.refs import ColumnRef
    from tools.factors.adapters.alpha.rolling.builder import RollingBuilderAdapter

    def reject_legacy_builder(*args, **kwargs):
        pytest.fail("rolling semantics used the legacy matrix planner")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)
    frame = pd.DataFrame({DataColumn.CLOSE.name: [1.0, 2.0, 3.0]})
    context = EvaluateContext(
        products=["A"], freq=DataFreq.MIN1, cache={},
        preloaded={("A", DataFreq.MIN1.name): frame},
    )
    close = ColumnRef(DataColumn.CLOSE)
    default = RollingBuilderAdapter(close, ConstExpr(3)).mean().evaluate(ctx=context)
    partial = RollingBuilderAdapter(close, ConstExpr(3)).semantics(
        min_periods=1,
    ).mean().evaluate(ctx=context)

    assert default["A"].isna().tolist() == [True, True, False]
    assert partial["A"].tolist() == [1.0, 1.5, 2.0]


def test_explicit_partial_window_and_skip_nan():
    semantics = WindowSemantics(20, min_periods=10, nan_policy=NanPolicy.SKIP)
    assert semantics.min_periods_for("mean") == 10
    assert semantics.nan_policy is NanPolicy.SKIP


def test_invalid_min_periods_rejected():
    with pytest.raises(ValueError):
        WindowSemantics(20, min_periods=0)
    with pytest.raises(ValueError):
        WindowSemantics(20, min_periods=21)


def test_rolling_operator_carries_semantics_in_its_structural_key():
    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.refs import ColumnRef
    from alpha.factor.semantics import NanPolicy

    base = ColumnRef(DataColumn.CLOSE).rolling(20).mean()
    partial = (
        ColumnRef(DataColumn.CLOSE)
        .rolling(20)
        .semantics(min_periods=10, nan_policy=NanPolicy.SKIP)
        .mean()
    )
    assert base.min_periods is None
    assert base.nan_policy is NanPolicy.PROPAGATE
    assert partial.min_periods == 10
    assert partial.nan_policy is NanPolicy.SKIP
    assert base._structural_key() != partial._structural_key()


def test_groupby_scope_operator_carries_partition_semantics():
    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter
    from tools.factors.adapters.alpha.refs import ColumnRef
    from tools.factors.adapters.alpha.scopes.lookback import scope_bars

    base = GroupByScopeExprAdapter(scope_bars(5), ColumnRef(DataColumn.CLOSE)).mean()
    partial = (
        GroupByScopeExprAdapter(scope_bars(5), ColumnRef(DataColumn.CLOSE))
        .semantics(min_periods=3, nan_policy=NanPolicy.SKIP)
        .mean()
    )
    assert base.min_periods == 1
    assert base.nan_policy is NanPolicy.PROPAGATE
    assert partial.min_periods == 3
    assert partial.nan_policy is NanPolicy.SKIP
    assert base._structural_key() != partial._structural_key()


def test_bar_search_operator_carries_nan_policy():
    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.bar_search import bar_since
    from tools.factors.adapters.alpha.refs import ColumnRef
    from tools.factors.adapters.alpha.scopes.lookback import scope_trading_day
    from alpha.factor.semantics import NanPolicy

    condition = ColumnRef(DataColumn.CLOSE) > 0
    base = bar_since(condition, scope=scope_trading_day())
    skip = bar_since(
        condition, scope=scope_trading_day(), nan_policy=NanPolicy.SKIP,
    )
    assert base.nan_policy is NanPolicy.PROPAGATE
    assert skip.nan_policy is NanPolicy.SKIP
    assert base._structural_key() != skip._structural_key()


def test_semantics_change_the_factor_formula_fingerprint():
    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.refs import ColumnRef
    from alpha.factor.semantics import NanPolicy

    base = ColumnRef(DataColumn.CLOSE).rolling(20).mean()
    skip = ColumnRef(DataColumn.CLOSE).rolling(20).semantics(
        min_periods=1, nan_policy=NanPolicy.SKIP,
    ).mean()
    assert base.semantic_fingerprint() != skip.semantic_fingerprint()


def test_min_periods_can_be_parameterized():
    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.refs import ColumnRef, ConstExpr
    from alpha.factor.semantics import NanPolicy
    from tools.parameters import TypeParam

    parameter = TypeParam("M", default_value=1, typ=int)
    expression = ColumnRef(DataColumn.CLOSE).rolling(3).semantics(
        min_periods=parameter, nan_policy=NanPolicy.SKIP,
    ).mean()
    resolved = expression.resolve()
    assert isinstance(resolved.min_periods, ConstExpr)
    assert resolved.min_periods.value == 1
