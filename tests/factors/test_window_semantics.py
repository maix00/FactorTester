import pytest

from tools.factors.expr.window_semantics import (
    DEFAULT_MIN_PERIODS,
    DEFAULT_NAN_POLICY,
    NanPolicy,
    WindowSemantics,
)


def test_defaults_follow_upstream_full_window_nan_propagation():
    semantics = WindowSemantics(20)
    assert DEFAULT_MIN_PERIODS is None
    assert DEFAULT_NAN_POLICY is NanPolicy.PROPAGATE
    assert semantics.effective_min_periods() == 20
    assert semantics.propagate_nan is True


def test_partial_warmup_requires_an_explicit_minimum():
    import pandas as pd

    from tools.data.types import DataFreq
    from tools.factors.expr.core import EvaluateContext
    from tools.factors.expr.core import FactorExpr
    from tools.factors.expr.leaf import ConstExpr
    from tools.factors.expr.rolling import RollingExpr

    class FrameInput(FactorExpr):
        _rust_frame_input = True

        def __init__(self, value):
            self.frame = value

        def _structural_key(self):
            return ("FrameInput", id(self))

        def _evaluate(self, _ctx):
            return self.frame

    frame = pd.DataFrame({"A": [1.0, 2.0, 3.0]})
    context = EvaluateContext(products=["A"], freq=DataFreq.MIN1, cache={})
    default = RollingExpr(FrameInput(frame), ConstExpr(3)).mean().evaluate(ctx=context)
    partial = RollingExpr(FrameInput(frame), ConstExpr(3)).semantics(
        min_periods=1,
    ).mean().evaluate(ctx=context)

    assert default["A"].isna().tolist() == [True, True, False]
    assert partial["A"].tolist() == [1.0, 1.5, 2.0]


def test_explicit_partial_window_and_skip_nan():
    semantics = WindowSemantics(20, min_periods=10, nan_policy=NanPolicy.SKIP)
    assert semantics.effective_min_periods() == 10
    assert semantics.propagate_nan is False


def test_invalid_min_periods_rejected():
    with pytest.raises(ValueError):
        WindowSemantics(20, min_periods=0)
    with pytest.raises(ValueError):
        WindowSemantics(20, min_periods=21)


def test_rolling_operator_carries_semantics_in_its_structural_key():
    from tools.data.types import DataColumn
    from tools.factors.expr.leaf import ColumnRef
    from tools.factors.expr.window_semantics import NanPolicy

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
    from tools.factors.expr.groupby_scope import GroupByScopeExpr
    from tools.factors.expr.leaf import ColumnRef
    from tools.factors.expr.lookback_scope import scope_bars

    base = GroupByScopeExpr(scope_bars(5), ColumnRef(DataColumn.CLOSE)).mean()
    partial = (
        GroupByScopeExpr(scope_bars(5), ColumnRef(DataColumn.CLOSE))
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
    from tools.factors.expr.bar_search import bar_since
    from tools.factors.expr.leaf import ColumnRef
    from tools.factors.expr.lookback_scope import scope_trading_day
    from tools.factors.expr.window_semantics import NanPolicy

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
    from tools.factors.expr.leaf import ColumnRef
    from tools.factors.expr.window_semantics import NanPolicy

    base = ColumnRef(DataColumn.CLOSE).rolling(20).mean()
    skip = ColumnRef(DataColumn.CLOSE).rolling(20).semantics(
        min_periods=1, nan_policy=NanPolicy.SKIP,
    ).mean()
    assert base.semantic_fingerprint() != skip.semantic_fingerprint()


def test_min_periods_can_be_parameterized():
    from tools.data.types import DataColumn
    from tools.factors.expr.leaf import ColumnRef, ConstExpr
    from tools.factors.expr.window_semantics import NanPolicy
    from tools.parameters import TypeParam

    parameter = TypeParam("M", default_value=1, typ=int)
    expression = ColumnRef(DataColumn.CLOSE).rolling(3).semantics(
        min_periods=parameter, nan_policy=NanPolicy.SKIP,
    ).mean()
    resolved = expression.resolve()
    assert isinstance(resolved.min_periods, ConstExpr)
    assert resolved.min_periods.value == 1
