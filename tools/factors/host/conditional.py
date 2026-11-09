"""TradeResearch context adapter for Alpha's conditional factor node."""
from __future__ import annotations

from typing import Any

from alpha.factor import WhereOp as AlphaWhereOp

from tools.factors.host.expression import FactorExpr, TradeResearchFactorExpr
from tools.factors.host.refs import _to_expr


class WhereOp(TradeResearchFactorExpr, AlphaWhereOp):
    """Attach host batch evaluation to Alpha's unchanged conditional node."""

    op = "where"

    def __init__(self, condition: Any, true_value: Any, false_value: Any):
        AlphaWhereOp.__init__(
            self, _to_expr(condition), _to_expr(true_value), _to_expr(false_value),
        )

    def resolve(self, *args: Any, **kwargs: Any) -> FactorExpr:
        return AlphaWhereOp.resolve(self, *args, **kwargs)

    def _structural_key(self) -> tuple[Any, ...]:
        return AlphaWhereOp._structural_key(self)

    @property
    def op_name(self) -> str:
        return "WHERE"

    def _get_alias(self) -> str:
        return "WHERE_" + "_".join(item._get_alias() for item in self.operands)

    def _presentation_fields(self):
        return "OperandExpr", {"op": "where", "operands": self.operands}


def where(condition: Any, true_value: Any, false_value: Any = float("nan")) -> WhereOp:
    return WhereOp(condition, true_value, false_value)


__all__ = ["WhereOp", "where"]
