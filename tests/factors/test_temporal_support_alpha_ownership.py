from types import SimpleNamespace

from tools.data.types import DataColumn, DataFreq
from tools.factors.authoring import ColumnRef
from tools.factors.temporal_support import infer_factor_input_support


def _factor(expression, *, source_freq=DataFreq.MIN1):
    return SimpleNamespace(
        _source_expr=expression,
        _source_freq=source_freq,
        _freq=DataFreq.MIN1,
        freq=DataFreq.MIN1,
    )


def test_alpha_history_composes_nested_shift_and_rolling_windows_in_host_units():
    expression = ColumnRef(DataColumn.CLOSE).rolling("2m").mean().shift(1)

    result = infer_factor_input_support(_factor(expression))

    assert result.known
    assert result.seconds == 180
    assert result.source == "alpha.factor.infer_expression_lookback"


def test_alpha_history_takes_the_longest_parallel_dependency():
    expression = (
        ColumnRef(DataColumn.CLOSE).rolling("2m").mean().shift(1)
        + ColumnRef(DataColumn.OPEN).rolling("5m").mean()
    )

    result = infer_factor_input_support(_factor(expression))

    assert result.known
    assert result.seconds == 300


def test_future_shift_and_unresolved_window_are_not_reported_as_zero_history():
    from tools.parameters import WindowParam

    future = infer_factor_input_support(
        _factor(ColumnRef(DataColumn.CLOSE).shift(-1)),
    )
    unresolved = infer_factor_input_support(_factor(
        ColumnRef(DataColumn.CLOSE)
        .rolling(WindowParam("Window", default_value="3m"))
        .mean(),
    ))

    assert not future.known and future.seconds is None
    assert not unresolved.known and unresolved.seconds is None


def test_alpha_leaf_expression_has_explicit_zero_history():
    result = infer_factor_input_support(_factor(ColumnRef(DataColumn.CLOSE)))

    assert result.known
    assert result.seconds == 0
