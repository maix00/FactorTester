"""Independent causal/scope oracle; production must not use Python search math."""
import json
import pytest
import numpy as np
import pandas as pd
from alpha import FactorPlanState
from tools.data.types import DataColumn, DataFreq
from alpha.factor import (
    CURRENT,
    CANDIDATE,
)
from tools.factors.adapters.alpha.authoring import (
    scope_bars,
    scope_trading_day,
    SignalAlign,
)
from tools.factors.adapters.alpha.expression import EvaluateContext
from alpha.factor import where
from tools.factors.evaluation.timeline import PanelTimeline
from tools.factors.evaluation.alpha_plan_spec import alpha_plan_spec
from tools.factors.adapters.alpha.columns import CLOSE_RAW


def ctx(index,days=None,values=None):
    timeline=PanelTimeline(index=index,products=('A',),trading_days=pd.Index(index.normalize() if days is None else days),
        observed_mask=pd.DataFrame(True,index=index,columns=['A']),same_session=True)
    preloaded={} if values is None else {
        ('A',DataFreq.MIN1.name):pd.DataFrame(
            {DataColumn.CLOSE.name:values},index=index,
        ),
    }
    return EvaluateContext(
        products=('A',),freq=DataFreq.MIN1,cache={},
        preloaded=preloaded,panel_timeline=timeline,
    )


@pytest.fixture(autouse=True)
def _reject_legacy_batch_planner(monkeypatch):
    def reject(*_args, **_kwargs):
        raise AssertionError("bar distance entered the legacy planner")

    monkeypatch.setattr(
        "tools.factors.evaluation.alpha_batch_plan._PlanBuilder", reject, raising=False)


def test_partition_barrier_is_not_a_sliding_lookback():
    index=pd.date_range('2026-01-01',periods=6,freq='min',name='MIN1')
    values=np.arange(6,dtype=float)
    value=CLOSE_RAW
    partition=value.bar_distance(CANDIDATE<CURRENT,scope=scope_bars(3),default=9).evaluate(ctx=ctx(index,values=values))
    sliding=value.bar_distance(CANDIDATE<CURRENT,lookback=3,default=9).evaluate(ctx=ctx(index,values=values))
    np.testing.assert_equal(partition['A'].to_numpy(),[9,1,1,9,1,1])
    np.testing.assert_equal(sliding['A'].to_numpy(),[9,1,1,1,1,1])


def test_night_belongs_to_frozen_trading_day_and_lookback_stays_inside_scope():
    index=pd.to_datetime(['2026-01-01 14:59','2026-01-01 21:01','2026-01-02 09:01','2026-01-02 09:02'])
    days=pd.to_datetime(['2026-01-01','2026-01-02','2026-01-02','2026-01-02'])
    values=np.arange(4,dtype=float)
    value=CLOSE_RAW
    whole=value.bar_distance(CANDIDATE<CURRENT,scope=scope_trading_day(),select='farthest',default=9).evaluate(ctx=ctx(index,days,values))
    limited=value.bar_distance(CANDIDATE<CURRENT,scope=scope_trading_day(),lookback=1,select='farthest',default=9).evaluate(ctx=ctx(index,days,values))
    np.testing.assert_equal(whole['A'].to_numpy(),[9,9,1,2])
    np.testing.assert_equal(limited['A'].to_numpy(),[9,9,1,1])


@pytest.mark.parametrize("missing_bar", [(),(2,),(3,),(2,3,7)])
def test_where_with_nested_signal_matches_every_prefix_and_incremental_core(missing_bar):
    from tools.factors.adapters.alpha.refs import ColumnRef
    from tools.data.types import DataColumn
    index=pd.date_range('2026-01-01 09:01',periods=12,freq='min',name='MIN1')
    prices=np.array([1,2,5,3,8,7,9,2,4,12,1,15.],dtype=float)
    if missing_bar:
        index=index.delete(list(missing_bar))
        prices=np.delete(prices,list(missing_bar))
    # Keep a real shared source column so the same expression serializes to the native bridge.
    price=ColumnRef(DataColumn.CLOSE)
    formed=SignalAlign(price.rolling(2).mean(),'3m')
    predicate=where(CURRENT>CANDIDATE,(CURRENT-CANDIDATE)>formed/10,False)
    expression=price.bar_distance(predicate,scope=scope_bars(5),lookback=3,default=9)
    expected=[]
    for i,current in enumerate(prices):
        target=int(np.searchsorted(index.as_unit('ns').asi8,index[i].value//180000000000*180000000000,side='right')-1)
        threshold=np.mean(prices[max(0,target-1):target+1])/10 if target>=0 and index[i].value//180000000000*180000000000>=index[0].value else np.nan
        found=[i-j for j in range(max((i//5)*5,i-3),i) if current>prices[j] and current-prices[j]>threshold]
        expected.append(min(found) if found else 9)
    spec=alpha_plan_spec(expression,source_freq=DataFreq.MIN1,products=('A',))
    assert spec['nodes'][-1]['kind']=='search' and len(spec['nodes'][-1]['dependencies'])==1
    for end in range(1,len(prices)+1):
        context=ctx(index[:end])._replace(preloaded={('A',DataFreq.MIN1.name):pd.DataFrame({'CLOSE':prices[:end]},index=index[:end])})
        actual=expression.evaluate(ctx=context)['A'].to_numpy()
        np.testing.assert_allclose(actual,expected[:end])
        state=FactorPlanState(json.dumps({k:v for k,v in spec.items() if k!='key_tuples'}),1)
        for t,value,want in zip(index[:end],prices[:end],expected):
            np.testing.assert_equal(state.update_at(t.value,np.array([value]))[0],want)


def test_since_partition_resets_and_lookback_does_not_cross_barrier():
    from tools.factors.adapters.alpha.bar_search import bar_since
    index=pd.date_range('2026-01-01 09:01',periods=6,freq='min',name='MIN1')
    values=np.array([1.,0.,0.,0.,1.,0.])
    condition=CLOSE_RAW>0
    partition=bar_since(condition,scope=scope_bars(3),default=9).evaluate(ctx=ctx(index,values=values))
    sliding=bar_since(condition,lookback=3,default=9).evaluate(ctx=ctx(index,values=values))
    np.testing.assert_equal(partition['A'].to_numpy(),[0,1,2,9,0,1])
    np.testing.assert_equal(sliding['A'].to_numpy(),[0,1,2,3,0,1])
