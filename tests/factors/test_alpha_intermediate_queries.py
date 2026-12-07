"""Host integration for explicit alpha output collection, without new evaluators."""
from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest
from alpha.factor.results import IntermediateIndex

from tools.data.types import DataFreq, DataColumn
from tools.factors import FactorFamily
from tools.factors.authoring import ColumnRef
from tools.factors.adapters.alpha.execution.batch import PreparedEvaluationBatch, evaluate_factors
from tools.factors.adapters.alpha.inputs.timeline import build_panel_timeline


class _QueryFamily(FactorFamily):
    source_freq=DataFreq.MIN1
    signal_freq=DataFreq.MIN1
    @staticmethod
    def factor_expr():
        inner=ColumnRef(DataColumn.CLOSE).rolling(2).semantics(min_periods=1).mean().as_intermediate('mean')
        return inner+inner


class _Product:
    name='test-query'
    def list_available_freqs(self):return [DataFreq.MIN1]


def test_batch_queries_share_one_plan_and_are_opt_in(monkeypatch):
    import tools.factors.adapters.alpha.planning.batch as compiler
    product=_Product()
    times=pd.date_range('2026-01-05 09:01',periods=4,freq='min')
    preloaded={(product,'MIN1'):pd.DataFrame({'CLOSE':[1.,3.,5.,7.]},index=times)}
    timeline=build_panel_timeline((product,),DataFreq.MIN1,preloaded)
    prepared=PreparedEvaluationBatch((product,),DataFreq.MIN1,times[0],times[-1],None,preloaded,timeline)
    factor=_QueryFamily().get_factor(**{'$F':'1m'})
    calls=[]
    original=compiler.evaluate_alpha_batch_plan
    def execute(expressions,context):
        calls.append(len(expressions))
        return original(expressions,context)
    monkeypatch.setattr(compiler,'evaluate_alpha_batch_plan',execute)
    context=evaluate_factors([factor],products=[product],freq=DataFreq.MIN1,
        start_dt=times[0],end_dt=times[-1],prepared=prepared,intermediates=('mean',))
    assert len(calls)==1
    value=factor.get_intermediate('mean')
    key = IntermediateIndex(factor._expr).aliases['mean']
    assert value is context.shared_cache[key]
    np.testing.assert_allclose(value[product],[1.,2.,4.,6.])
    np.testing.assert_allclose(factor.table[product],[2.,4.,8.,12.])
    for _ in range(10):assert factor.get_intermediate('mean') is value
    assert len(calls)==1
    evaluate_factors([factor],products=[product],freq=DataFreq.MIN1,
        start_dt=times[0],end_dt=times[-1],prepared=prepared)
    assert factor.get_intermediate('mean') is None
    factor.clear()


@pytest.mark.parametrize("native_failure", ["exception", "no_plan"])
def test_batch_does_not_retry_each_factor_on_alpha_plan_failure(monkeypatch, native_failure):
    from alpha.factor import compiler

    product = _Product()
    times = pd.date_range('2026-01-05 09:01', periods=4, freq='min')
    preloaded = {
        (product, 'MIN1'): pd.DataFrame({'CLOSE': [1., 3., 5., 7.]}, index=times),
    }
    timeline = build_panel_timeline((product,), DataFreq.MIN1, preloaded)
    prepared = PreparedEvaluationBatch(
        (product,), DataFreq.MIN1, times[0], times[-1], None, preloaded, timeline,
    )
    factor = _QueryFamily().get_factor(**{'$F': '1m'})
    calls = 0

    def fail_compile(_expressions, _context):
        nonlocal calls
        calls += 1
        if native_failure == "exception":
            raise RuntimeError("Alpha plan execution failed")
        return None

    monkeypatch.setattr(compiler, "compile_plan", fail_compile)
    with pytest.raises(RuntimeError, match="Alpha plan execution failed|no Alpha Rust execution plan"):
        evaluate_factors(
            [factor], products=[product], freq=DataFreq.MIN1,
            start_dt=times[0], end_dt=times[-1], prepared=prepared,
        )
    assert calls == 1
    factor.clear()


def test_nested_compat_signal_annotations_do_not_reinvoke_node_constructor():
    from alpha.factor.annotations import scoped_annotations
    from tools.factors.authoring import SignalAlign
    inner=SignalAlign(ColumnRef(DataColumn.CLOSE).rolling(2).mean().as_intermediate('mean'),'3m')
    expression=inner+inner
    annotated=scoped_annotations(expression,'nested')
    assert annotated.semantic_fingerprint()==expression.semantic_fingerprint()
    assert annotated.operands[0] is annotated.operands[1]
    assert annotated.operands[0] is not inner
