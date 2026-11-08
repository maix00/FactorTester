"""TradeResearch execution-context adapter for Alpha's ShiftOp."""

from alpha.factor import ShiftOp as AlphaShiftOp

from tools.factors.host.expression import FactorExpr, TradeResearchFactorExpr
from tools.factors.host.refs import ConstExpr, _to_expr
from alpha.factor.presentation.latex.time_series import (
    _is_zero_shift_period,
    _strip_latex_time_subscript,
)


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

    def _get_alias(self) -> str:
        period = self.periods
        label = str(period.value) if isinstance(period, ConstExpr) else str(period).replace(" ", "")
        return f"shift_{self.operand._get_alias()}_{label}"


__all__ = ["ShiftOp"]
