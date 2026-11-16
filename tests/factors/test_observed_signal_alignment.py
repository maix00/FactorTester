"""The legacy DSL's observed-bar sampling must agree across Rust entrances."""
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from alpha import FactorPlanState
from alpha.factor import TradingSession
from tools.data.types import DataColumn, DataFreq, finest_index
from tools.factors.adapters.alpha.planning.incremental import (
    UnsupportedByAlphaPlan,
    shared_factor_plan_spec,
)
from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.authoring import SignalAlign
from tools.factors.adapters.alpha.refs import ColumnRef


def test_batch_and_incremental_use_same_bar_ordinal_across_missing_bars():
    index = pd.DatetimeIndex(['2026-01-01 09:01', '2026-01-01 09:02',
                              '2026-01-01 09:04', '2026-01-01 09:05'], name='MIN1')
    prices = np.array([1., 2., 3., 4.])
    price = ColumnRef(DataColumn.CLOSE)
    expr = SignalAlign(price, '2m')
    ctx = EvaluateContext(products=['A'], freq=DataFreq.MIN1, cache={},
        preloaded={('A', DataFreq.MIN1.name): pd.DataFrame({'CLOSE': prices}, index=index)})
    batch = expr.evaluate(ctx=ctx)
    np.testing.assert_equal(batch['A'].to_numpy(), [2., 4.])
    spec = alpha_plan_spec(expr, source_freq=DataFreq.MIN1, products=('A',))
    assert spec['nodes'][-1]['observed_period'] == 2
    state = FactorPlanState(json.dumps({key: value for key, value in spec.items() if key != 'key_tuples'}), 1)
    incremental = [state.update_at(time.value, np.array([value]))[0] for time, value in zip(index, prices)]
    np.testing.assert_equal(incremental, [np.nan, 2., 2., 4.])
    positions = index.get_indexer(finest_index(batch.index))
    np.testing.assert_equal(np.asarray(incremental)[positions], batch['A'].to_numpy())


def test_catalog_ordinal_keeps_suffix_replay_on_the_same_sampling_phase():
    from server.services.nautilus_bridge.warmup import bind_observed_source_clock

    expr = SignalAlign(ColumnRef(DataColumn.CLOSE), '2m')
    spec = alpha_plan_spec(expr, source_freq=DataFreq.MIN1, products=('A',))
    spec = {key: value for key, value in spec.items() if key != 'key_tuples'}
    receipt = {'source_ordinal_start': 3, 'selected_count': 5, 'selected_clock_sha256': 'a' * 64}
    bound = bind_observed_source_clock(spec, {'A': receipt})
    full, suffix = FactorPlanState(json.dumps(spec), 1), FactorPlanState(json.dumps(bound), 1)
    times = pd.date_range('2026-01-01 09:01', periods=8, freq='min').as_unit('ns').asi8
    expected = [full.update_at(int(stamp), np.array([float(i)]))[0] for i, stamp in enumerate(times)]
    actual = [suffix.update_at(int(stamp), np.array([float(i)]))[0] for i, stamp in enumerate(times) if i >= 3]
    np.testing.assert_equal(actual, expected[3:])


def test_trade_research_daily_signal_uses_alpha_bridge_calendar_close():
    times = pd.date_range("2026-01-05 09:30", periods=3, freq="min")
    session = TradingSession(
        int(times[0].value), int(times[-1].value), "2026-01-05",
    )
    expression = SignalAlign(ColumnRef(DataColumn.CLOSE), "1d")

    plan, _ = shared_factor_plan_spec(
        {"daily": expression},
        ("A",),
        source_freq=DataFreq.MIN1,
        session_calendar=SimpleNamespace(sessions=(session,), timezone=None),
    )

    output = plan["outputs"][0]
    assert plan["nodes"][output]["kind"] == "signal"
    assert plan["nodes"][output]["sessions"] == [[
        int(times[0].value), int(times[-1].value), int(times[-1].value),
    ]]


@pytest.mark.parametrize("frequency", ["1d", "1day", "24h", "2d", "daily"])
def test_daily_signal_without_frozen_calendar_fails_closed(frequency):
    expression = SignalAlign(ColumnRef(DataColumn.CLOSE), frequency)

    with pytest.raises(UnsupportedByAlphaPlan, match="frozen session calendar"):
        shared_factor_plan_spec(
            {"daily": expression},
            ("A",),
            source_freq=DataFreq.MIN1,
        )
