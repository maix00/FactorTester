# =============================================================================
# tools/factors/expr/operands.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

from typing import (
    Sequence, Tuple
)

from alpha.factor.annotations import copy_annotation

from .core import FactorExpr, semantic_structural_key

class OperandExpr(FactorExpr):
    """
    多元因子节点的声明基类。

    节点只保存算子与输入引用；数值运算由 Alpha 的 Rust plan 执行。

    dependencies / param_deps 均复用 FactorExpr 基类的树遍历实现。
    """

    def __init__(self, op: str, *operands: 'FactorExpr'):
        self.op = op
        self.operands: Tuple[FactorExpr, ...] = operands

    @property
    def _operands(self) -> Sequence['FactorExpr']:
        return self.operands

    def resolve(self, *args, **kwargs) -> 'FactorExpr':
        resolved_operands = [opnd.resolve(*args, **kwargs) for opnd in self._operands]
        resolved = type(self)(self.op, *resolved_operands)
        return copy_annotation(self,resolved)

    # ── 展示方法 ──

    @property
    def op_name(self) -> str:
        return self.op.upper()


    def _get_alias(self) -> str:
        parts = [opnd._get_alias() for opnd in self.operands]
        return f"{self.op.upper()}_{'_'.join(parts)}"

    # ── 结构等价（FactorData 去重 key） ──

    def _structural_key(self) -> tuple:
        """
        OperandExpr 的结构 key。

        子类可通过覆盖 _structural_extra() 添加 op 之外的结构信息
        （如 RollingOp 需要 window, ShiftOp 需要 periods）。

        对称运算（add, mul, max, min, and, or, eq, ne,
        cs_spearman, cs_corr, cs_cov）的 operands 排序后取 key，
        保证 a+b ≡ b+a, max(a,b,c) ≡ max(c,a,b) 等。
        """
        type_tag = type(self).__name__
        op_tag = self.op
        op_keys_raw = [opnd._structural_key() for opnd in self._operands]
        if op_tag in FactorExpr._SYMMETRIC_OPS:
            op_keys = tuple(sorted(op_keys_raw, key=semantic_structural_key))
        else:
            op_keys = tuple(op_keys_raw)
        extra = self._structural_extra()
        return (type_tag, op_tag, op_keys) + extra

    def _structural_extra(self) -> tuple:
        """子类覆盖：返回除 op + operands 外的额外结构信息。"""
        return ()


# ═════════════════════════════════════════════════════════════════════════════
# Layer 2: 叶子节点
# ═════════════════════════════════════════════════════════════════════════════
