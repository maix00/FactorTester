import pandas as pd
from types import SimpleNamespace
from tools.data.types import DataFreq
from tools.factors import window_bars
from tools.factors.adapters.alpha.columns import CLOSE
from server.services.nautilus_bridge.session_calendar import TradingCalendarWindow, TradingSession
from tools.factors.adapters.alpha.execution.compiler import compile_incremental_factor


class _ProductRef(str):
    MIN1 = SimpleNamespace(day_periods=2)

    @property
    def name(self):
        return str(self)


def test_session_sum_expands_and_evicts_in_o1_state():
    calendar = TradingCalendarWindow((
        TradingSession("2025-02-03", 0, 100, 2),
        TradingSession("2025-02-04", 1000, 1100, 3),
        TradingSession("2025-02-05", 2000, 2100, 1),
    ))
    product = _ProductRef("A")
    executor = compile_incremental_factor("sum", CLOSE.rolling(window_bars("2d")).sum(),
        (product,), source_freq=DataFreq.MIN1, session_calendar=calendar)
    assert executor._multi.uses_rust
    actual = []
    for value, stamp in enumerate([10, 20, 1010, 1020, 1030, 2010], 1):
        timestamp = pd.Timestamp(stamp, unit="ns")
        executor.on_bar(timestamp, {product: {"CLOSE": value}})
        actual.append(executor.on_signal(timestamp)["A"])
    assert actual == [1, 3, 6, 10, 15, 18]  # day 1 evicted at day 3


def test_resolved_duration_quantile_preserves_q_and_day_scope():
    import numpy as np
    from tools.factors.authoring import scope_trading_day
    calendar=TradingCalendarWindow((TradingSession('2025-02-03',0,100,2),
        TradingSession('2025-02-04',1000,1100,3),TradingSession('2025-02-05',2000,2100,1)))
    expressions=[CLOSE.rolling(pd.Timedelta(days=2)).quantile(.8),
                 CLOSE.groupby_scope(scope_trading_day()).quantile(.25)]
    expected=[[1,1.8,2.6,3.4,4.2,5.4],[1,1.25,3,3.25,3.5,6]]
    product = _ProductRef("A")
    for expression,want in zip(expressions,expected):
        executor=compile_incremental_factor('quantile',expression,(product,),source_freq=DataFreq.MIN1,session_calendar=calendar)
        actual=[]
        trading_days = ('2025-02-03', '2025-02-03', '2025-02-04',
                        '2025-02-04', '2025-02-04', '2025-02-05')
        for index, (value, stamp) in enumerate(zip(
            range(1, 7), [10, 20, 1010, 1020, 1030, 2010], strict=True,
        )):
            time = pd.Timestamp(stamp, unit='ns')
            executor.on_bar(
                time, {product: {'CLOSE': value}}, trading_day=trading_days[index],
            )
            actual.append(executor.on_signal(time)['A'])
        np.testing.assert_allclose(actual,want,rtol=0,atol=1e-12)
