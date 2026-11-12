"""TradeResearch presentation adapter for Alpha operator nodes."""

from __future__ import annotations

from alpha.factor import OperatorExpr as AlphaOperatorExpr

from alpha.factor import FactorExpr
from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr


class HostOperatorAdapter(TradeResearchFactorExpr, AlphaOperatorExpr):
    """Carry host identity into Alpha's operator node without owning math."""

    def resolve(self, *args, **kwargs) -> FactorExpr:
        return AlphaOperatorExpr.resolve(self, *args, **kwargs)

    @property
    def op_name(self) -> str:
        return self.op.upper()

    def _structural_key(self) -> tuple:
        return AlphaOperatorExpr._structural_key(self)
