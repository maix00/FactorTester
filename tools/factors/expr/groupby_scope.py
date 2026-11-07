"""Scope-partitioned aggregation expressions (``groupby_scope``).

``rolling(K)`` slides a fixed-length window: at every bar it looks back K bars,
so ``rolling('1d')`` reaches across the trading-day boundary (1-minute bars,
255/day: a mid-afternoon bar would cover the previous day's tail).  This module
adds the missing aggregate over the **current partition** — the trading day, the
session, or every K bars — using only the current bar and earlier observations.

Typical use (研报口径)：

    Dur.groupby_scope(scope_trading_day()).truncate(0, 119).mean()   # 当日午前均值
    Dur.groupby_scope(scope_trading_day()).truncate(120, None).mean()  # 当日午后均值
    Dur.groupby_scope(scope_trading_day()).argmax()                 # 当日最稳定节点

LaTeX keeps the rolling symbol ``\\mathrm{R}`` and moves the scope to the
**superscript**: ``\\mathrm{R}^{\\text{trading\\_day}}``, or
``\\mathrm{R}^{\\text{trading\\_day},\\mathrm{trunc}(a,b)}`` with a truncation.
"""

from __future__ import annotations

from typing import Any, ClassVar, Optional, Sequence

from alpha.factor import DEFAULT_NAN_POLICY, NanPolicy, PartitionSemantics

from .core import FactorExpr
from .leaf import _to_expr
from .lookback_scope import LookbackScope
from tools.factors.adapters.groupby_scope import GroupByScopeOp

GROUPED_AGGREGATIONS = frozenset({
    "mean", "std", "var", "min", "max", "sum", "median", "quantile", "argmax", "argmin",
})






class GroupByScopeExpr(FactorExpr):
    """Partition by a lookback scope; aggregate inside the current partition."""

    _AGG_OPS: ClassVar[frozenset[str]] = GROUPED_AGGREGATIONS

    def __init__(self, scope: LookbackScope, data: FactorExpr,
                 min_periods: int | None = 1,
                 nan_policy: NanPolicy = DEFAULT_NAN_POLICY) -> None:
        self.scope = scope
        self._data = data
        self._semantics = PartitionSemantics(min_periods, nan_policy)

    @property
    def _operands(self) -> Sequence[FactorExpr]:
        return (self._data,)

    def _structural_extra(self) -> tuple:
        scope = self.scope
        return (
            type(self).__name__,
            type(scope).__name__,
            getattr(scope, 'gap', None),
            self._semantics.min_periods,
            self._semantics.nan_policy.value,
        )

    def semantics(self, *, min_periods: int | None = 1,
                  nan_policy: NanPolicy = DEFAULT_NAN_POLICY) -> 'GroupByScopeExpr':
        result = GroupByScopeExpr(self.scope, self._data, min_periods, nan_policy)
        result.trunc_start = self.trunc_start
        result.trunc_end = self.trunc_end
        return result

    def _make_grouped_op(self, agg: str, extra: Any = None) -> 'GroupByScopeOp':
        operands: list[FactorExpr] = [self._data]
        if extra is not None:
            operands.append(_to_expr(extra))
        if self.trunc_start is not None or self.trunc_end is not None:
            operands.append(self.trunc_start if self.trunc_start is not None else _to_expr(0))
            # The Alpha plan uses -1 to mean an open upper bound. Zero is a
            # real partition position and incorrectly collapsed prefix
            # aggregates to their first observation.
            operands.append(self.trunc_end if self.trunc_end is not None else _to_expr(-1))
        return GroupByScopeOp(agg, self.scope, *operands,
                              min_periods=self._semantics.min_periods,
                              nan_policy=self._semantics.nan_policy)

    # ── 聚合方法（与 rolling 同名，便于统一分发）──

    def mean(self) -> 'GroupByScopeOp':
        return self._make_grouped_op('mean')

    def std(self) -> 'GroupByScopeOp':
        return self._make_grouped_op('std')

    def var(self) -> 'GroupByScopeOp':
        return self._make_grouped_op('var')

    def min(self) -> 'GroupByScopeOp':
        return self._make_grouped_op('min')

    def max(self) -> 'GroupByScopeOp':
        return self._make_grouped_op('max')

    def sum(self) -> 'GroupByScopeOp':
        return self._make_grouped_op('sum')

    def median(self) -> 'GroupByScopeOp':
        return self._make_grouped_op('median')

    def quantile(self, q: Any) -> 'GroupByScopeOp':
        return self._make_grouped_op('quantile', q)

    def argmax(self) -> 'GroupByScopeOp':
        return self._make_grouped_op('argmax')

    def argmin(self) -> 'GroupByScopeOp':
        return self._make_grouped_op('argmin')

    def truncate(self, start: Any, end: Any) -> 'GroupByScopeExpr':
        """Restrict the aggregation to positions ``[start, end]`` **of the partition**."""
        result = GroupByScopeExpr(self.scope, self._data,
                                  self._semantics.min_periods,
                                  self._semantics.nan_policy)
        result.trunc_start = _to_expr(start) if start is not None else None
        result.trunc_end = _to_expr(end) if end is not None else None
        return result

    trunc_start: Optional[FactorExpr] = None
    trunc_end: Optional[FactorExpr] = None

    def _get_alias(self) -> str:
        return 'groupby_scope'
