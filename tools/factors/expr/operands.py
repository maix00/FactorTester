"""TradeResearch presentation adapter for Alpha operator nodes."""

from __future__ import annotations

from alpha.factor import OperatorExpr as AlphaOperatorExpr

from .core import FactorExpr


class OperandExpr(FactorExpr, AlphaOperatorExpr):
    """Preserve the local API while delegating operator semantics to Alpha."""

    def resolve(self, *args, **kwargs) -> FactorExpr:
        return AlphaOperatorExpr.resolve(self, *args, **kwargs)

    @property
    def op_name(self) -> str:
        return self.op.upper()

    def _get_alias(self) -> str:
        parts = [operand._get_alias() for operand in self.operands]
        return f"{self.op.upper()}_{'_'.join(parts)}"

    def _structural_key(self) -> tuple:
        return AlphaOperatorExpr._structural_key(self)
