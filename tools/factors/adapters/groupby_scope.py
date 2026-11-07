"""Host context adapter for Alpha-owned scope aggregation nodes."""
from __future__ import annotations

from typing import Any, Optional

from alpha.factor import DEFAULT_NAN_POLICY, NanPolicy
from alpha.factor.annotations import copy_annotation

from tools.factors.expr.core import FactorExpr
from tools.factors.expr.lookback_scope import LookbackScope
from tools.factors.expr.operands import OperandExpr

class GroupByScopeOp(OperandExpr):
    """One aggregation over a scope partition.

    ``operands`` mirrors the rolling adapter: ``(scope, *data, [trunc_start], [trunc_end])``
    so the structural key and the identity serialization stay consistent with the
    rest of the expression layer.
    """

    def __init__(self, op: str, scope: LookbackScope, *operands: FactorExpr,
                 min_periods: int | None = 1,
                 nan_policy: NanPolicy = DEFAULT_NAN_POLICY) -> None:
        self.op = op
        self.scope = scope
        self.min_periods = min_periods
        self.nan_policy = nan_policy
        super().__init__(op, *operands)

    def resolve(self, *args, **kwargs) -> "GroupByScopeOp":
        """重建时带上 scope。

        OperandExpr.resolve 只传 self.op 与 operands，但本算子把 scope 存成独立属性
        （不在 operands 里），不覆盖就会在深链 resolve 时抛
        ``GroupByScopeOp.__init__() missing 1 required positional argument: 'scope'``。
        """
        resolved_operands = [opnd.resolve(*args, **kwargs) for opnd in self.operands]
        return copy_annotation(self,type(self)(self.op, self.scope, *resolved_operands,
                          min_periods=self.min_periods,
                          nan_policy=self.nan_policy))

    @property
    def _has_truncate(self) -> bool:
        return len(self.operands) >= 3

    @property
    def trunc_start(self) -> Optional[FactorExpr]:
        return self.operands[-2] if self._has_truncate else None

    @property
    def trunc_end(self) -> Optional[FactorExpr]:
        return self.operands[-1] if self._has_truncate else None

    @property
    def _data_start(self) -> int:
        return 0

    @property
    def _n_data(self) -> int:
        """数据操作数的个数（本算子恒为 1）。

        尾部可能挂截断的 start/end（两个），quantile 还会在数据之后挂一个 q；
        这两类都不是数据操作数。
        """
        trailing = (2 if self._has_truncate else 0) + (1 if self.op == "quantile" else 0)
        return len(self.operands) - trailing

    @property
    def quantile_value(self) -> Any:
        if self.op != 'quantile':
            return None
        index = self._data_start + self._n_data
        return self.operands[index] if index < len(self.operands) else None

    def _get_alias(self) -> str:
        return 'groupby_scope'

    def _structural_extra(self) -> tuple:
        scope = self.scope
        return (
            type(self).__name__, self.op, type(scope).__name__,
            str(getattr(scope, "gap", "")),
            (
                scope.structural_key()
                if callable(getattr(scope, "structural_key", None)) else None
            ),
            self.min_periods, self.nan_policy.value,
        )


    def _allocate(self, *operands: FactorExpr) -> 'GroupByScopeOp':
        return type(self)(self.op, *operands)
