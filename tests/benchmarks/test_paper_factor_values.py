"""The independent paper oracle must use the selected outer window."""
import json

import numpy as np
from alpha import FactorPlanState

from tests.benchmarks.verify_paper_factor_values import oracle
from tools.data.types import DataColumn, DataFreq
from tools.factors.evaluation.alpha_plan_spec import alpha_plan_spec
from tools.factors.adapters.alpha.authoring import SignalAlign
from tools.factors.adapters.alpha.refs import ColumnRef


def test_outer_window_changes_the_historical_signal():
    rng = np.random.default_rng(17)
    days = np.repeat(np.arange(280), 4)
    ordinal = np.arange(len(days))
    times = days.astype('int64') * 86_400_000_000_000 + (ordinal % 4) * 1_800_000_000_000
    price = 100 + np.cumsum(rng.normal(0, 0.1, len(days)))
    short, short_threshold = oracle(times, days, price, price, 10)
    long, long_threshold = oracle(times, days, price, price, 20)
    # Both versions have the same inner 250-day threshold. Their outer
    # quantile history differs at these three fully warmed-up observations.
    np.testing.assert_array_equal(short_threshold, long_threshold)
    np.testing.assert_array_equal(short[[1055, 1090, 1107]], [0, 0, 0])
    np.testing.assert_array_equal(long[[1055, 1090, 1107]], [1, -1, -1])


def test_threshold_comparison_cannot_hide_missing_suffix_values():
    from tests.benchmarks.verify_paper_factor_values import threshold_comparison
    result = threshold_comparison([1., 2., 3.], [1., np.nan, 3.])
    assert result['candidate_nonfinite'] == 1
    assert result['finite_status_mismatches'] == 1
    assert result['max_abs_error'] == 0


def test_threshold_comparison_requires_actual_comparable_observations():
    import pytest

    from tests.benchmarks.verify_paper_factor_values import threshold_comparison
    assert threshold_comparison([np.nan], [np.nan])['max_abs_error'] is None
    with pytest.raises(ValueError, match='equal nonempty'):
        threshold_comparison([], [])
    with pytest.raises(ValueError, match='equal nonempty'):
        threshold_comparison([1, 2], [1])


def test_observed_sampling_does_not_treat_a_market_break_as_bars():
    from tests.benchmarks.verify_paper_factor_values import sample_signal
    minute = 60_000_000_000
    # A market break after 20 observations shifts the wall-clock grid while
    # the observed clock waits for the thirtieth actual Bar.
    times = np.r_[np.arange(20), np.arange(80, 100)].astype(np.int64) * minute
    values = np.arange(len(times), dtype=float)
    observed = sample_signal(times, values, 'observed_bars')
    assert np.isnan(observed[:29]).all()
    np.testing.assert_array_equal(observed[29:], np.full(11, 29.))
    wall = sample_signal(times, values, 'wall_clock')
    assert wall[20] == 19.
    assert np.isnan(observed[20])
    # No future observation can change a previously formed value.
    np.testing.assert_equal(observed[:35], sample_signal(times[:35], values[:35], 'observed_bars'))


def test_observed_clock_selection_matches_signal_align_without_gap_reset():
    import pandas as pd

    from tests.benchmarks.verify_paper_factor_values import sample_signal

    index = pd.DatetimeIndex(
        list(pd.date_range('2025-01-02 09:01', periods=20, freq='min'))
        + list(pd.date_range('2025-01-02 10:30', periods=50, freq='min')),
        name='MIN1',
    )
    values = np.arange(len(index), dtype=float)
    expression = SignalAlign(ColumnRef(DataColumn.CLOSE), '30m')
    spec = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=('T',),
    )
    assert spec is not None
    signal = spec['nodes'][spec['outputs'][0]]
    assert signal['observed_period'] == 30
    state = FactorPlanState(
        json.dumps({key: value for key, value in spec.items() if key != 'key_tuples'}),
        1,
    )
    runtime = np.asarray([
        state.update_at(timestamp.value, np.asarray([value], dtype=np.float64))[0]
        for timestamp, value in zip(index, values, strict=True)
    ])
    sampled = sample_signal(index.as_unit('ns').asi8, values, 'observed_bars')
    np.testing.assert_equal(runtime, sampled)


def test_gap_reset_changes_observed_signal_phase():
    import pandas as pd

    index = pd.DatetimeIndex(
        list(pd.date_range('2025-01-02 09:01', periods=20, freq='min'))
        + list(pd.date_range('2025-01-02 13:30', periods=50, freq='min')),
        name='MIN1',
    )
    values = np.arange(len(index), dtype=float)
    expression = SignalAlign(
        ColumnRef(DataColumn.CLOSE), '30m',
        end_session_skip=True, end_session_gap='3h',
    )
    spec = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=('T',),
    )
    assert spec is not None
    signal = spec['nodes'][spec['outputs'][0]]
    assert signal['observed_period'] == 30
    assert signal['gap_ns'] == pd.Timedelta('3h').value
    state = FactorPlanState(
        json.dumps({key: value for key, value in spec.items() if key != 'key_tuples'}),
        1,
    )
    runtime = np.asarray([
        state.update_at(timestamp.value, np.asarray([value], dtype=np.float64))[0]
        for timestamp, value in zip(index, values, strict=True)
    ])
    expected = np.full(len(index), np.nan)
    expected[49:] = values[49]
    np.testing.assert_equal(runtime, expected)


def test_intermediate_diagnostics_do_not_change_the_oracle_output():
    times = np.arange(90, dtype=np.int64) * 60_000_000_000
    days = np.repeat(np.arange(3), 30)
    price = 100. + np.arange(len(times), dtype=float) / 100.
    regular = oracle(times, days, price, price, 2, signal_clock='observed_bars')
    traced = oracle(times, days, price, price, 2, signal_clock='observed_bars', return_intermediates=True)
    np.testing.assert_equal(regular[0], traced[0])
    np.testing.assert_equal(regular[1], traced[1])
    assert set(traced[2]) == {'raw_duration', 'duration', 'duration_quantile', 'top', 'fair', 'deviation', 'high', 'low'}
