"""TradeResearch context adapter for Alpha's conditional factor node."""
from __future__ import annotations

from typing import Any

from alpha.factor import WhereOp as AlphaWhereOp

from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr
from tools.factors.adapters.alpha.refs import _to_expr


class WhereOp(AlphaWhereOp, TradeResearchFactorExpr):
    """Attach host batch evaluation to Alpha's unchanged conditional node."""

    def __init__(self, condition: Any, true_value: Any, false_value: Any):
        super().__init__(_to_expr(condition), _to_expr(true_value), _to_expr(false_value))


def where(condition: Any, true_value: Any, false_value: Any = float("nan")) -> WhereOp:
    return WhereOp(condition, true_value, false_value)


__all__ = ["WhereOp", "where"]
