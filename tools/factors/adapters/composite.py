# =============================================================================
# tools/factors/expr/composite.py
# TradeResearch host-context adapter for Alpha-owned pointwise operators.
# =============================================================================
from __future__ import annotations

from alpha.factor import CompositeExpr as AlphaCompositeExpr

from tools.factors.expr.core import FactorExpr


class CompositeExprAdapter(FactorExpr, AlphaCompositeExpr):
    """Keep host annotations and evaluation context on an Alpha operator node."""

    _presentation_kind = "CompositeExpr"

    def __init__(self, op: str, *operands: FactorExpr):
        AlphaCompositeExpr.__init__(self, op, *operands)

    def resolve(self, *args, **kwargs) -> FactorExpr:
        return AlphaCompositeExpr.resolve(self, *args, **kwargs)

    def _structural_key(self) -> tuple:
        return AlphaCompositeExpr._structural_key(self)

    def _presentation_fields(self):
        return "CompositeExpr", {"op": self.op, "operands": self.operands}

    def _get_alias(self) -> str:
        aliases = [operand._get_alias() for operand in self.operands]
        return f"{self.op.upper()}_{'_'.join(aliases)}"


# Transitional import alias. Runtime construction uses CompositeExprAdapter;
# remove once persisted expression readers no longer import this old symbol.
CompositeExpr = CompositeExprAdapter


def expr_max(*exprs: FactorExpr) -> FactorExpr:
    """多元逐元素最大值。"""
    if len(exprs) == 0:
        raise ValueError("expr_max requires at least one argument")
    if len(exprs) == 1:
        return exprs[0]
    return CompositeExprAdapter('max', *exprs)


def expr_min(*exprs: FactorExpr) -> FactorExpr:
    """多元逐元素最小值。"""
    if len(exprs) == 0:
        raise ValueError("expr_min requires at least one argument")
    if len(exprs) == 1:
        return exprs[0]
    return CompositeExprAdapter('min', *exprs)
