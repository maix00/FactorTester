# =============================================================================
# tools/factors/expr/shift.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

import pandas as pd
from typing import (
    TYPE_CHECKING, Union
)


if TYPE_CHECKING:
    from tools.parameters.Parameter import Parameter


from .core import FactorExpr
from .operands import OperandExpr
from .leaf import ConstExpr, _to_expr

class ShiftOp(OperandExpr):
    """
    位移算子：SHIFT(periods, x) 即前 N 期的 x 值。

    operands = (periods, operand)
    periods 是第一 operand（ConstExpr 或 ParamRef），operand 是第二 operand。
    """

    def __init__(self, op: str, periods: Union[int, str, pd.Timedelta, 'Parameter', 'FactorExpr'],
                 operand: 'FactorExpr'):
        super().__init__(op, _to_expr(periods), operand)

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
