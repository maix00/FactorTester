"""TradeResearch execution-context adapter for Alpha's ShiftOp."""

import numpy as np
import pandas as pd

from alpha.factor import CompositeExpr, ConstExpr as AlphaConstExpr, ShiftOp as AlphaShiftOp

from alpha.factor import FactorExpr
from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr
from tools.factors.adapters.alpha.refs import ConstExpr, _to_expr
from alpha.factor.presentation.latex.time_series import (
    _is_zero_shift_period,
    _strip_latex_time_subscript,
)


def resolve_static_shift_period(period):
    """Resolve signed calendar durations and bar counts in a bound shift."""
    if isinstance(period, AlphaConstExpr):
        value = period.value
        if isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_)):
            return int(value)
        return value
    if isinstance(period, CompositeExpr):
        if period.op == "neg":
            value = resolve_static_shift_period(period.operands[0])
            if isinstance(value, (int, pd.Timedelta)) and not isinstance(value, bool):
                return -value
        if period.op in {"add", "sub"}:
            left, right = map(resolve_static_shift_period, period.operands)
            if type(left) is type(right) and type(left) in {int, pd.Timedelta}:
                return left + right if period.op == "add" else left - right
    return period


class ShiftOp(TradeResearchFactorExpr, AlphaShiftOp):
    """Preserve the host constructor and presentation around Alpha semantics."""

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
        self.op = "shift"
        self.operands = (period_expr, operand_expr)

    @classmethod
    def from_alpha(cls, expression):
        if not isinstance(expression, AlphaShiftOp):
            raise TypeError("expected an Alpha ShiftOp")
        result = cls.__new__(cls)
        result.__dict__.update(vars(expression))
        result.op = "shift"
        result.operands = (expression.periods, expression.data)
        return result

    def resolve(self, *args, **kwargs) -> FactorExpr:
        return self.from_alpha(AlphaShiftOp.resolve(self, *args, **kwargs))

    def _structural_key(self) -> tuple:
        return AlphaShiftOp._structural_key(self)

    @property
    def operand(self) -> FactorExpr:
        return self.data

    @property
    def op_name(self) -> str:
        period = self.periods
        label = str(period.value) if isinstance(period, ConstExpr) else str(period)
        return f"SHIFT_{label}"

__all__ = ["ShiftOp"]
