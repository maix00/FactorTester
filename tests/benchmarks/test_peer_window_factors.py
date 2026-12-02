"""Existing Alpha composition: complete cohorts, linear quantiles and no future."""
import numpy as np
import pandas as pd
from alpha.factor import ColumnRef,EvalContext
from alpha.factor.compiler import compile_plan
from tests.benchmarks.peer_window_factors import peer_metrics

PRODUCTS=('A','B','C','D')
VALUES=np.array([[10.,10.,10.,10.],[11.,9.,10.,12.],[9.,8.,9.,11.],[12.,9.,10.,11.]])


def evaluate(values):
    index=pd.date_range('2026-01-01',periods=len(values))
    context=EvalContext(products=PRODUCTS,preloaded={p:pd.DataFrame({'CLOSE':values[:,i]},index=index)for i,p in enumerate(PRODUCTS)})
    expressions=peer_metrics(ColumnRef('CLOSE'),4,4)
    return dict(zip(expressions,compile_plan(list(expressions.values()),context),strict=True))


def test_existing_native_scope_cross_quantiles_and_descriptive_rule_agree():
    out=evaluate(VALUES);wealth=VALUES/VALUES[0];returns=wealth-1
    dd=np.minimum.accumulate(wealth/np.maximum.accumulate(wealth,axis=0)-1,axis=0)
    mean=returns.mean(axis=1);q=np.quantile(returns,.2,axis=1);median=np.median(dd,axis=1)
    np.testing.assert_allclose(out['wealth'],wealth)
    np.testing.assert_allclose(out['drawdown'],dd)
    for name,expected in [('peer_return',mean),('q20',q),('median_drawdown',median)]:
        np.testing.assert_allclose(out[name],np.repeat(expected[:,None],4,axis=1),atol=1e-15)
    expected=np.where((returns>mean[:,None])&(dd>=median[:,None]),1.,np.where((returns<q[:,None])&(returns<mean[:,None]),-1.,0.))
    np.testing.assert_equal(out['decision'],expected)


def test_prefixes_match_full_rust_plan_and_equal_thresholds_stay_watch():
    full=evaluate(VALUES)
    for length in range(1,5):
        prefix=evaluate(VALUES[:length])
        for metric in prefix:np.testing.assert_allclose(prefix[metric],full[metric].iloc[:length],equal_nan=True)
    flat=evaluate(np.ones((4,4))*10)
    np.testing.assert_equal(flat['decision'],np.zeros((4,4)))


def test_missing_peer_is_not_zero_filled_or_silently_reduced():
    values=VALUES.copy();values[2,1]=np.nan
    output=evaluate(values)
    for frame in output.values():
        assert frame.iloc[2:].isna().all().all()
        assert frame.iloc[:2].notna().all().all()
