# =============================================================================
# TradeResearch host-context adapter for Alpha-owned pointwise operators.
# =============================================================================
from __future__ import annotations

from alpha.factor import CompositeExpr as AlphaCompositeExpr

from tools.factors.host.expression import FactorExpr, TradeResearchFactorExpr
from tools.factors.host.refs import _to_expr


class CompositeExprAdapter(TradeResearchFactorExpr, AlphaCompositeExpr):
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


def _extreme(op: str, *expressions: FactorExpr) -> FactorExpr:
    if not expressions:
        raise ValueError(f"expr_{op} requires at least one argument")
    result = _to_expr(expressions[0])
    for expression in expressions[1:]:
        result = CompositeExprAdapter(op, result, _to_expr(expression))
    return result


def expr_max(*expressions: FactorExpr) -> FactorExpr:
    return _extreme("max", *expressions)


def expr_min(*expressions: FactorExpr) -> FactorExpr:
    return _extreme("min", *expressions)


__all__ = ["CompositeExprAdapter", "expr_max", "expr_min"]
