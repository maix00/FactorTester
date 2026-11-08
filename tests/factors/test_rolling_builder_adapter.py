from __future__ import annotations

import pytest

from alpha.factor import ROLLING_AGGREGATIONS, RollingOp, RollingPairOp
from tools.data.types import DataColumn
from tools.factors.adapters.host_rolling_op import HostRollingOp
from tools.factors.adapters.rolling_builder import RollingBuilderAdapter
from tools.factors.expr import ColumnRef, ConstExpr


def test_host_rolling_builder_exposes_alpha_operator_inventory():
    expression = ColumnRef(DataColumn.CLOSE).rolling(5)
    assert isinstance(expression, RollingBuilderAdapter)
    assert issubclass(HostRollingOp, RollingOp)
    assert "_evaluate" not in HostRollingOp.__dict__
    assert {
        name for name in ROLLING_AGGREGATIONS if callable(getattr(expression, name, None))
    } == set(ROLLING_AGGREGATIONS)


@pytest.mark.parametrize(
    "name",
    sorted(ROLLING_AGGREGATIONS - {"corr", "cov", "quantile"}),
)
def test_unary_rolling_ops_are_alpha_nodes_in_the_rust_bridge(name: str):
    column = ColumnRef(DataColumn.CLOSE)
    # Compare against the public vendor builder as the owner of the API surface.
    from alpha.factor import RollingExpr as AlphaRollingExpr

    expected = getattr(AlphaRollingExpr(column, 5), name)()
    actual = getattr(column.rolling(5), name)()

    assert isinstance(expected, RollingOp)
    assert isinstance(actual, HostRollingOp)
    assert actual.op == f"rolling_{expected.op.partition(':')[0]}"
    assert actual.operand is column


@pytest.mark.parametrize("name", ["corr", "cov"])
def test_pair_rolling_ops_keep_both_alpha_operands(name: str):
    from alpha.factor import RollingExpr as AlphaRollingExpr

    left = ColumnRef(DataColumn.CLOSE)
    right = ColumnRef(DataColumn.VOLUME)
    expected = getattr(AlphaRollingExpr(left, 7), name)(right)
    actual = getattr(left.rolling(7), name)(right)

    assert isinstance(expected, RollingPairOp)
    assert isinstance(actual, HostRollingOp)
    assert actual.op == f"rolling_{name}"
    assert actual.operands[actual._data_start:actual._data_start + actual._n_data] == (left, right)


def test_quantile_and_symbolic_window_keep_host_parameters():
    close = ColumnRef(DataColumn.CLOSE)
    q = ConstExpr(0.75)
    actual = close.rolling("1d").quantile(q)

    assert isinstance(actual, HostRollingOp)
    assert actual.op == "rolling_quantile"
    assert actual.window.value == "1d"
    assert actual.quantile_expr is q


def test_resolving_rolling_expression_preserves_factor_boundaries():
    close = ColumnRef(DataColumn.CLOSE)
    opening = ColumnRef(DataColumn.OPEN)
    high = ColumnRef(DataColumn.HIGH)
    expression = close.rolling(5).truncate(opening, high).mean()

    resolved = expression.resolve()

    assert isinstance(resolved, HostRollingOp)
    assert resolved.trunc_start._structural_key() == opening._structural_key()
    assert resolved.trunc_end._structural_key() == high._structural_key()
    assert resolved.operand._structural_key() == close._structural_key()


def test_factor_expr_rolling_shortcuts_use_the_alpha_builder_graph():
    close = ColumnRef(DataColumn.CLOSE)
    opening = ColumnRef(DataColumn.OPEN)
    rolling = close.rolling(5)
    pairs = [
        (close.rolling_mean(5), rolling.mean()),
        (close.rolling_std(5), rolling.std()),
        (close.rolling_var(5), rolling.var()),
        (close.rolling_min(5), rolling.min()),
        (close.rolling_max(5), rolling.max()),
        (close.rolling_sum(5), rolling.sum()),
        (close.rolling_ema(5), rolling.ema()),
        (close.rolling_skew(5), rolling.skew()),
        (close.rolling_median(5), rolling.median()),
        (close.rolling_quantile(0.25, 5), rolling.quantile(0.25)),
        (close.rolling_mad(5), rolling.mad()),
        (close.rolling_corr(opening, 5), rolling.corr(opening)),
        (close.rolling_argmax(5), rolling.argmax()),
        (close.rolling_argmin(5), rolling.argmin()),
        (close.rolling_linreg_slope(5), rolling.linreg_slope()),
        (close.rolling_linreg_r2(5), rolling.linreg_r2()),
        (close.rolling_linreg_tstat(5), rolling.linreg_tstat()),
        (close.rolling_linreg_resid_std(5), rolling.linreg_resid_std()),
    ]
    assert all(left._structural_key() == right._structural_key() for left, right in pairs)


def test_alpha_operator_inventory_rejects_invalid_quantile():
    with pytest.raises(ValueError, match="between 0 and 1"):
        ColumnRef(DataColumn.CLOSE).rolling(5).quantile(1.5)
