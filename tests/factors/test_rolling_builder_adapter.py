from __future__ import annotations

import pytest

from alpha.factor import ROLLING_AGGREGATIONS, RollingOp, RollingPairOp
from tools.data.types import DataColumn
from tools.factors.adapters.alpha.rolling.op import HostRollingOp
from tools.factors.adapters.alpha.rolling.builder import RollingBuilderAdapter
from tools.factors.adapters.alpha.authoring import (
    ColumnRef,
    ConstExpr,
)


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
    assert not hasattr(actual, "operand")
    assert actual.operands[1] is column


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
    assert resolved.operands[1]._structural_key() == close._structural_key()


def test_alpha_operator_inventory_rejects_invalid_quantile():
    with pytest.raises(ValueError, match="between 0 and 1"):
        ColumnRef(DataColumn.CLOSE).rolling(5).quantile(1.5)


def test_rolling_alias_methods_are_inherited_from_alpha():
    from alpha.factor import FactorExpr

    assert FactorExpr.__module__.startswith("alpha.factor")
    assert "rolling_mean" not in FactorExpr.__dict__
    assert ColumnRef.rolling_mean.__module__ == "alpha.factor.operators.rolling_aliases"
