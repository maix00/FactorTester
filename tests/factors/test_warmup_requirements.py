import pandas as pd
from tools.factors.warmup import auto_warmup_window
from tools.factors.FactorExpr import ColumnRef, DataColumn


def test_auto_warmup_reads_resolved_factor_expression_shape():
    class _Factor:
        _expr = ColumnRef(DataColumn.CLOSE).rolling_mean("2D").shift("1D")

    assert auto_warmup_window(_Factor()) == pd.Timedelta("3D")


def test_auto_warmup_uses_longest_parallel_dependency_chain():
    class _Factor:
        _expr = ColumnRef(DataColumn.CLOSE).rolling_mean("2D") + ColumnRef(
            DataColumn.OPEN
        ).rolling_mean("5D")

    assert auto_warmup_window(_Factor()) == pd.Timedelta("5D")


def test_auto_warmup_adds_serial_nested_windows():
    class _Factor:
        _expr = ColumnRef(DataColumn.CLOSE).rolling_mean("2D").shift("1D")

    assert auto_warmup_window(_Factor()) == pd.Timedelta("3D")


def test_auto_warmup_adds_nested_rolling_windows_and_uses_parallel_maximum():
    class _Factor:
        _expr = ColumnRef(DataColumn.CLOSE).rolling_mean("2D").rolling_mean(
            "3D"
        ) + ColumnRef(DataColumn.OPEN).rolling_mean("4D")

    # Serial windows add along one dependency path (2D + 3D); the parallel
    # 4D branch only competes by maximum support.
    assert auto_warmup_window(_Factor()) == pd.Timedelta("5D")
