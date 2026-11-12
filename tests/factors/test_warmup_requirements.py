import pandas as pd
from tools.factors.warmup import auto_warmup_window
from tools.factors.adapters.alpha.authoring import ColumnRef
from tools.data.types import DataColumn


def test_auto_warmup_reads_resolved_factor_expression_shape():
    class _Factor:
        _expr = ColumnRef(DataColumn.CLOSE).rolling("2D").mean().shift("1D")

    assert auto_warmup_window(_Factor()) == pd.Timedelta("3D")


def test_auto_warmup_uses_longest_parallel_dependency_chain():
    class _Factor:
        _expr = ColumnRef(DataColumn.CLOSE).rolling("2D").mean() + ColumnRef(
            DataColumn.OPEN
        ).rolling("5D").mean()

    assert auto_warmup_window(_Factor()) == pd.Timedelta("5D")


def test_auto_warmup_adds_serial_nested_windows():
    class _Factor:
        _expr = ColumnRef(DataColumn.CLOSE).rolling("2D").mean().shift("1D")

    assert auto_warmup_window(_Factor()) == pd.Timedelta("3D")


def test_auto_warmup_adds_nested_rolling_windows_and_uses_parallel_maximum():
    class _Factor:
        _expr = ColumnRef(DataColumn.CLOSE).rolling("2D").mean().rolling("3D").mean() + ColumnRef(DataColumn.OPEN).rolling("4D").mean()

    # Serial windows add along one dependency path (2D + 3D); the parallel
    # 4D branch only competes by maximum support.
    assert auto_warmup_window(_Factor()) == pd.Timedelta("5D")
