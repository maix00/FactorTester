# =============================================================================
# tools/factors/expr/conditional.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

from typing import Any

from .core import FactorExpr
from .leaf import _to_expr
from .operands import OperandExpr







class WhereOp(OperandExpr):
    """
    where(cond, a, b)

    Used for research-style universe filtering:
      Final = CCS.where(Illiq <= Illiq.cs_quantile(0.5), np.nan)

    Broadcast rules:
      - Panel × TimeSeries inputs broadcast by time in Alpha's Rust plan.
    """



def where(condition: Any, true_value: Any, false_value: Any = float("nan")) -> FactorExpr:
    """Build a typed conditional expression from values or FactorExpr nodes."""
    return WhereOp(
        "where",
        _to_expr(condition),
        _to_expr(true_value),
        _to_expr(false_value),
    )
