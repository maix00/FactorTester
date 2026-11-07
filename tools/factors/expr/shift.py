# =============================================================================
# tools/factors/expr/shift.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

import pandas as pd
from typing import (
    TYPE_CHECKING, Union
)

from alpha.factor import ShiftOp as AlphaShiftOp

if TYPE_CHECKING:
    from tools.parameters.Parameter import Parameter


from .core import FactorExpr
from .leaf import ConstExpr, _to_expr

class ShiftOp(FactorExpr, AlphaShiftOp):
    """
    位移算子：SHIFT(periods, x) 即前 N 期的 x 值。

    operands = (periods, operand)
    periods 是第一 operand（ConstExpr 或 ParamRef），operand 是第二 operand。
    """

    def __init__(self, *args):
        if len(args) == 3:
            op, periods, operand = args
        elif len(args) == 2:
            periods, operand = args
            op = "shift"
        else:
            raise TypeError("ShiftOp requires periods and data")
        if op != "shift":
            raise ValueError(f"unsupported shift operation: {op!r}")
        period_expr = _to_expr(periods)
        operand_expr = _to_expr(operand)
        AlphaShiftOp.__init__(self, period_expr, operand_expr)
        self.op = op
        self.operands = (period_expr, operand_expr)

    def resolve(self, *args, **kwargs) -> FactorExpr:
        return AlphaShiftOp.resolve(self, *args, **kwargs)

    def _structural_key(self) -> tuple:
        return (
            type(self).__name__, self.op,
            tuple(operand._structural_key() for operand in self.operands),
        )

    @property
    def periods(self) -> 'FactorExpr':
        return self.operands[0]

    @property
    def operand(self) -> 'FactorExpr':
        return self.operands[1]

    # ── evaluate：覆盖 OperandExpr 默认实现 ──


    # ── 展示方法 ──

    @property
    def op_name(self) -> str:
        p = self.periods
        label = str(p.value) if isinstance(p, ConstExpr) else str(p)
        return f"SHIFT_{label}"


    def _get_alias(self) -> str:
        p_expr = self.periods
        p = str(p_expr.value) if isinstance(p_expr, ConstExpr) else str(p_expr).replace(' ', '')
        return f"shift_{self.operand._get_alias()}_{p}"


def _is_zero_shift_period(periods: 'FactorExpr') -> bool:
    if not isinstance(periods, ConstExpr):
        return False
    value = periods.value
    if value == 0:
        return True
    try:
        return pd.Timedelta(value) == pd.Timedelta(0)
    except Exception:
        return False



# Compatibility re-export; formatting is owned by alpha.
from alpha.factor.latex_formatters import _strip_latex_time_subscript  # noqa: F401
