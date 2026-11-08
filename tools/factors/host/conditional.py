"""Host-context adapter for Alpha's conditional factor operator."""

from __future__ import annotations

from typing import Any

from alpha.factor import WhereOp as AlphaWhereOp

from tools.factors.host.expression import FactorExpr, TradeResearchFactorExpr
from tools.factors.host.refs import _to_expr


class WhereOp(TradeResearchFactorExpr, AlphaWhereOp):
    """Bind Alpha conditional semantics to the host evaluation context."""

    def __init__(self, *args):
        if len(args) == 4:
            op, *operands = args
        else:
            op, operands = "where", list(args)
        if op != "where" or len(operands) != 3:
            raise ValueError("WhereOp requires a condition and two branches")
        AlphaWhereOp.__init__(self, *(_to_expr(value) for value in operands))
        self.op = op

    def resolve(self, *args, **kwargs) -> FactorExpr:
        return AlphaWhereOp.resolve(self, *args, **kwargs)

    @property
    def op_name(self) -> str:
        return "WHERE"

    def _get_alias(self) -> str:
        parts = [operand._get_alias() for operand in self.operands]
        return f"WHERE_{'_'.join(parts)}"

    def _structural_key(self) -> tuple:
        return AlphaWhereOp._structural_key(self)


def where(condition: Any, true_value: Any, false_value: Any = float("nan")) -> WhereOp:
    """Build an Alpha-owned conditional operator for host factor expressions."""
    return WhereOp(
        "where",
        _to_expr(condition),
        _to_expr(true_value),
        _to_expr(false_value),
    )


__all__ = ["WhereOp", "where"]
