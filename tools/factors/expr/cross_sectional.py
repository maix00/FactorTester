# =============================================================================
# tools/factors/expr/cross_sectional.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

from typing import Any

from alpha.factor.cross_sectional import CrossSectionalExpr as AlphaCrossSectionalExpr

from .core import FactorExpr


class CrossSectionalOp(FactorExpr, AlphaCrossSectionalExpr):
    """
    一元横截面算子：CS_ZSCORE, CS_RANK 等。

    在每个时间点对横截面（所有品种）进行聚合计算。
    """

    def __init__(self, op: str, *operands: FactorExpr, category: Any = None, exposure_count: int | None = None):
        if not operands:
            raise ValueError("cross-sectional operation requires an input expression")
        self.op = op
        self.operands = tuple(operands)
        self.mask = self.operands[1] if len(self.operands) == 2 else None
        self._operands = self.operands
        self.category = category
        self.exposure_count = exposure_count

    def resolve(self, *args, **kwargs) -> 'FactorExpr':
        return CrossSectionalOp(self.op, *(operand.resolve(*args, **kwargs) for operand in self.operands), category=self.category, exposure_count=self.exposure_count)

    def _structural_extra(self) -> tuple:
        extra = []
        if self.category is not None:
            extra.append((self.category.alias, getattr(self.category, '_definition_key', None)))
        if self.exposure_count is not None:
            extra.append(self.exposure_count)
        return tuple(extra)

    def _structural_key(self) -> tuple:
        keys = tuple(operand._structural_key() for operand in self._operands)
        if self.op in FactorExpr._SYMMETRIC_OPS:
            from .core import semantic_structural_key

            keys = tuple(sorted(keys, key=semantic_structural_key))
        return (type(self).__name__, self.op, keys) + self._structural_extra()

    @property
    def operand(self) -> FactorExpr:
        return self.operands[0]

    @property
    def left(self) -> FactorExpr:
        return self.operands[0]

    @property
    def right(self) -> FactorExpr:
        return self.operands[1]



    def _get_alias(self) -> str:
        if self.op in ('cs_spearman', 'cs_corr'):
            return f"{self.op}_{self.left._get_alias()}_{self.right._get_alias()}"
        if self.op in ('cs_ordinal_rank_asc', 'cs_ordinal_rank_desc'):
            return f"{self.op}_{self.operand._get_alias()}_mask_{self.right._get_alias()}"
        if self.op == 'cs_rank_masked':
            return f"{self.op}_{self.operand._get_alias()}_mask_{self.right._get_alias()}"
        return f"{self.op}_{self.operand._get_alias()}"


# ═════════════════════════════════════════════════════════════════════════════
# Layer 6: 复合表达式（二元运算树节点）
# ═════════════════════════════════════════════════════════════════════════════
