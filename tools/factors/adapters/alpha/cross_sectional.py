"""Thin host adapter for Alpha's cross-sectional factor node."""

from alpha.factor.operators.cross_sectional import CrossSectionalExpr as AlphaCrossSectionalExpr

from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr


class CrossSectionalExprAdapter(AlphaCrossSectionalExpr, TradeResearchFactorExpr):
    """Adapt Alpha operator nodes to TradeResearch's evaluation context."""

    @classmethod
    def from_alpha(cls, node):
        if not isinstance(node, AlphaCrossSectionalExpr):
            raise TypeError("expected an Alpha CrossSectionalExpr")
        result = cls.__new__(cls)
        result.__dict__.update(vars(node))
        return result

    def resolve(self, *args, **kwargs):
        return self.from_alpha(super().resolve(*args, **kwargs))


__all__ = ["CrossSectionalExprAdapter"]
