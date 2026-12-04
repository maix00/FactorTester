"""Bind an Alpha shift node to the TradeResearch evaluation context."""

from alpha.factor import ShiftOp as AlphaShiftOp

from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr


class ShiftOp(AlphaShiftOp, TradeResearchFactorExpr):
    """Use Alpha's node with host context and column bindings."""


__all__ = ["ShiftOp"]
