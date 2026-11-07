# =============================================================================
# tools/factors/expr/conditional.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

from typing import Any

from alpha.factor import WhereOp as AlphaWhereOp

from .core import FactorExpr
from .leaf import _to_expr







class WhereOp(FactorExpr, AlphaWhereOp):
    """
    where(cond, a, b)
    Used for research-style universe filtering:
      Final = CCS.where(Illiq <= Illiq.cs_quantile(0.5), np.nan)

    Broadcast rules:
      - Panel × TimeSeries inputs broadcast by time in Alpha's Rust plan.
    """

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
        keys = tuple(operand._structural_key() for operand in self.operands)
        return (type(self).__name__, self.op, keys)



def where(condition: Any, true_value: Any, false_value: Any = float("nan")) -> FactorExpr:
    """Build a typed conditional expression from values or FactorExpr nodes."""
    return WhereOp(
        "where",
        _to_expr(condition),
        _to_expr(true_value),
        _to_expr(false_value),
    )
