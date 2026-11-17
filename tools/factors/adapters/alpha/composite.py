# =============================================================================
# TradeResearch host-context adapter for Alpha-owned pointwise operators.
# =============================================================================
from __future__ import annotations

from alpha.factor import (
    CompositeExpr as AlphaCompositeExpr,
    FactorExpr,
    expr_max as alpha_expr_max,
    expr_min as alpha_expr_min,
)
from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr
from tools.factors.adapters.alpha.refs import _to_expr


class CompositeExprAdapter(TradeResearchFactorExpr, AlphaCompositeExpr):
    """Keep host annotations and evaluation context on an Alpha operator node."""

    _presentation_kind = "CompositeExpr"

    def __init__(self, op: str, *operands: FactorExpr):
        AlphaCompositeExpr.__init__(self, op, *operands)

    def _presentation_fields(self):
        return "CompositeExpr", {"op": self.op, "operands": self.operands}

def _host_extreme(constructor, expressions):
    operands = tuple(map(_to_expr, expressions))
    expression = constructor(*operands)
    if len(operands) == 1:
        return expression
    return CompositeExprAdapter(expression.op, *expression.operands)


def expr_max(*expressions: FactorExpr) -> FactorExpr:
    return _host_extreme(alpha_expr_max, expressions)


def expr_min(*expressions: FactorExpr) -> FactorExpr:
    return _host_extreme(alpha_expr_min, expressions)


__all__ = ["CompositeExprAdapter", "expr_max", "expr_min"]
