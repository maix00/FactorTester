"""Thin host adapter for Alpha's cross-sectional factor node."""

from alpha.factor.operators.cross_sectional import CrossSectionalExpr as AlphaCrossSectionalExpr

from tools.factors.host.expression import FactorExpr, TradeResearchFactorExpr


class CrossSectionalExprAdapter(TradeResearchFactorExpr, AlphaCrossSectionalExpr):
    """Adapt Alpha operator nodes to TradeResearch's evaluation context."""

    def __init__(self, op, *operands, category=None, exposure_count=None):
        node = AlphaCrossSectionalExpr(
            op, *operands, category=category, exposure_count=exposure_count,
        )
        self.__dict__.update(vars(node))

    @classmethod
    def from_alpha(cls, node):
        if not isinstance(node, AlphaCrossSectionalExpr):
            raise TypeError("expected an Alpha CrossSectionalExpr")
        result = cls.__new__(cls)
        result.__dict__.update(vars(node))
        return result

    def resolve(self, *args, **kwargs):
        return self.from_alpha(AlphaCrossSectionalExpr.resolve(self, *args, **kwargs))

    def _structural_key(self):
        return AlphaCrossSectionalExpr._structural_key(self)

    def _get_alias(self):
        return AlphaCrossSectionalExpr._get_alias(self)

    def _presentation_fields(self):
        return 'CrossSectionalOp', {
            'op': self.op,
            'operand': self.operand,
            'left': self.left,
            'right': self.operands[1] if len(self.operands) > 1 else None,
        }

    @property
    def op_name(self):
        return AlphaCrossSectionalExpr.op_name.fget(self)


__all__ = ["CrossSectionalExprAdapter"]
