"""Authored composite recipe using existing public Alpha Rust primitives only.

The window starts at the frozen research interval. Values are normalized positive
levels with no actions in that interval; this recipe does not construct dividends,
splits or index returns. No new operator, evaluator or fund-specific framework.
"""
from alpha.factor import CrossSectionalExpr,NanPolicy,scope_bars,where


def peer_metrics(x,window,count,q=0.2,require_median_drawdown=True):
    if window<2 or count<2 or not 0<=q<=1:raise ValueError('explicit complete window/cohort and linear quantile required')
    def scope(value):
        return value.groupby_scope(scope_bars(window)).semantics(min_periods=1,nan_policy=NanPolicy.PROPAGATE)
    def mean(value):
        return value-CrossSectionalExpr('cs_demean',value)
    def quantile(value,probability):
        position=(count-1)*probability;lower=int(position)+1;upper=min(lower+1,count);weight=position-int(position)
        ranks=value.cs_ordinal_rank(ascending=True)
        left=mean(where(ranks==lower,value,0.))*count
        right=mean(where(ranks==upper,value,0.))*count
        return left+(right-left)*weight
    wealth=x/scope(x).truncate(0,0).mean()
    returns=wealth-1
    drawdown=scope(wealth/scope(wealth).max()-1).min()
    peer=mean(returns);q20=quantile(returns,q);median_dd=quantile(drawdown,0.5)
    eligible=scope(mean(where(returns==returns,1.,0.))).min()==1.
    retain=(returns>peer)&(drawdown>=median_dd) if require_median_drawdown else returns>peer
    decision=where(retain,1.,where((returns<q20)&(returns<peer),-1.,0.))
    return {name:where(eligible,value) for name,value in {
        'wealth':wealth,'return_value':returns,'drawdown':drawdown,'peer_return':peer,
        'q20':q20,'median_drawdown':median_dd,'peer_relative_return_difference':returns-peer,'decision':decision}.items()}


def authored_source(selection,metric,*,window,count,q=0.2,require_median_drawdown=True):
    """Ship the complete normal factor source, with no test-module dependency."""
    import inspect
    family='DescriptivePeer'+''.join(word.title()for word in metric.split('_'))
    header='from tools.factors import FactorFamily\nfrom alpha.factor import ColumnRef,CrossSectionalExpr,NanPolicy,scope_bars,where\nfrom traderesearch_data.research.columns import ResearchColumn\n'
    recipe=inspect.getsource(peer_metrics)
    body=f'''\nclass {family}(FactorFamily):
    @staticmethod
    def factor_expr():
        return peer_metrics(ColumnRef(ResearchColumn.from_manifest({selection.manifest()!r})), {window!r}, {count!r}, {q!r}, {require_median_drawdown!r})[{metric!r}]
'''
    return family,header+recipe+body
