"""TradeResearch host-context adapters for Alpha scope aggregation nodes."""
from __future__ import annotations

from typing import Any, ClassVar

from alpha.factor import DEFAULT_NAN_POLICY, NanPolicy, PartitionSemantics
from alpha.factor.annotations import copy_annotation
from alpha.factor.scope import (
    GroupByScopeExpr as AlphaGroupByScopeExpr,
    GroupByScopeOp as AlphaGroupByScopeOp,
)

from tools.factors.expr.core import FactorExpr
from tools.factors.expr.leaf import _to_expr
from tools.factors.expr.lookback_scope import LookbackScope
from tools.factors.expr.operands import OperandExpr


class GroupByScopeExprAdapter(FactorExpr):
    """Bind TradeResearch scopes and evaluation context to Alpha's builder.

    Aggregation names, semantics, and graph identity are owned by Alpha. This
    wrapper only supplies the host's scope/data types and the historical plan's
    operand shape.
    """

    _AGGREGATIONS: ClassVar[frozenset[str]] = frozenset({
        "mean", "std", "var", "min", "max", "sum", "median", "mad", "quantile",
        "argmax", "argmin",
    })

    def __init__(
        self,
        scope: LookbackScope,
        data: FactorExpr,
        min_periods: int | None = 1,
        nan_policy: NanPolicy = DEFAULT_NAN_POLICY,
        *,
        _alpha_expr: AlphaGroupByScopeExpr | None = None,
    ) -> None:
        self._alpha_expr = _alpha_expr or AlphaGroupByScopeExpr(
            scope, data,
            PartitionSemantics(min_periods=min_periods, nan_policy=nan_policy),
        )
        self.scope = self._alpha_expr.scope
        self._data = self._alpha_expr.data
        self.trunc_start = self._alpha_expr.trunc_start
        self.trunc_end = self._alpha_expr.trunc_end

    @property
    def _operands(self) -> tuple[FactorExpr, ...]:
        return tuple(self._alpha_expr._operands)

    def _structural_key(self) -> tuple:
        return self._alpha_expr._structural_key()

    def resolve(self, *args: Any, **kwargs: Any) -> "GroupByScopeExprAdapter":
        return copy_annotation(self, type(self)(
            self.scope, self._data, _alpha_expr=self._alpha_expr.resolve(*args, **kwargs),
        ))

    def semantics(
        self,
        *,
        min_periods: int | None = 1,
        nan_policy: NanPolicy = DEFAULT_NAN_POLICY,
    ) -> "GroupByScopeExprAdapter":
        return type(self)(
            self.scope, self._data,
            _alpha_expr=self._alpha_expr.semantics(
                min_periods=min_periods, nan_policy=nan_policy,
            ),
        )

    def truncate(self, start: Any, end: Any) -> "GroupByScopeExprAdapter":
        return type(self)(
            self.scope, self._data,
            _alpha_expr=self._alpha_expr.truncate(
                _to_expr(start) if start is not None else None,
                _to_expr(end) if end is not None else None,
            ),
        )

    def __getattr__(self, name: str):
        if name not in self._AGGREGATIONS:
            raise AttributeError(name)
        alpha_method = getattr(self._alpha_expr, name)

        def aggregate(*args, **kwargs):
            return GroupByScopeOp(alpha_method(*args, **kwargs))

        return aggregate


class GroupByScopeOp(OperandExpr):
    """Thin adapter that gives an Alpha node the host's Rust-plan contract."""

    def __init__(self, alpha_op: AlphaGroupByScopeOp) -> None:
        if not isinstance(alpha_op, AlphaGroupByScopeOp):
            raise TypeError("GroupByScopeOp requires an Alpha scope operator")
        self._alpha_op = alpha_op
        self.scope = alpha_op.owner.scope
        self.min_periods = alpha_op.owner.partition_semantics.min_periods
        self.nan_policy = alpha_op.owner.partition_semantics.nan_policy
        op, _, embedded_quantile = alpha_op.op.partition(":")
        self.op = op
        operands: list[FactorExpr] = [alpha_op.owner.data]
        if op == "quantile":
            quantile = alpha_op.quantile
            if embedded_quantile:
                quantile = _to_expr(float(embedded_quantile))
            elif quantile is not None:
                quantile = _to_expr(quantile)
            if quantile is None:
                raise ValueError("scope quantile requires a value")
            operands.append(quantile)
        if alpha_op.owner.trunc_start is not None or alpha_op.owner.trunc_end is not None:
            operands.extend((
                _to_expr(alpha_op.owner.trunc_start)
                if alpha_op.owner.trunc_start is not None else _to_expr(0),
                _to_expr(alpha_op.owner.trunc_end)
                if alpha_op.owner.trunc_end is not None else _to_expr(-1),
            ))
        self.operands = tuple(operands)
        super().__init__(self.op, *self.operands)

    @property
    def _operands(self) -> tuple[FactorExpr, ...]:
        return self.operands

    @property
    def _has_truncate(self) -> bool:
        return len(self.operands) >= 3 + (1 if self.op == "quantile" else 0)

    @property
    def trunc_start(self) -> FactorExpr | None:
        return self.operands[-2] if self._has_truncate else None

    @property
    def trunc_end(self) -> FactorExpr | None:
        return self.operands[-1] if self._has_truncate else None

    @property
    def _data_start(self) -> int:
        return 0

    @property
    def _n_data(self) -> int:
        trailing = (2 if self._has_truncate else 0) + (1 if self.op == "quantile" else 0)
        return len(self.operands) - trailing

    @property
    def quantile_value(self) -> FactorExpr | None:
        if self.op != "quantile":
            return None
        return self.operands[1]

    def _get_alias(self) -> str:
        return "groupby_scope"

    def _structural_extra(self) -> tuple:
        return (self._alpha_op._structural_key(),)

    def resolve(self, *args: Any, **kwargs: Any) -> "GroupByScopeOp":
        return copy_annotation(self, type(self)(self._alpha_op.resolve(*args, **kwargs)))
