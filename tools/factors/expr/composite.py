# =============================================================================
# tools/factors/expr/composite.py
# Compatibility expression labels and structural simplifications.
# =============================================================================
from __future__ import annotations

from typing import Any

from alpha.factor import CompositeExpr as AlphaCompositeExpr

from .core import FactorExpr, semantic_structural_key


class CompositeExpr(FactorExpr, AlphaCompositeExpr):
    """
    复合表达式 — 元素级多元运算。

    支持：
      - add, sub, mul, div（算术）
      - gt, lt, ge, le, eq, ne（比较）
      - and, or（逻辑）
      - max, min, pow（多元聚合）
    - neg, abs, not, log, sign, sqrt（一元）
    """




    _biOps = {
        'bimax': {'symb': 'max', 'nop': 2},
        'bimin': {'symb': 'min', 'nop': 2},
    }

    _Ops = {
        'add': {'symb': '+', 'nop': 2},
        'sub': {'symb': '-', 'nop': 2},
        'mul': {'symb': '*', 'nop': 2},
        'div': {'symb': '/', 'nop': 2},
        'gt': {'symb': '>', 'nop': 2},
        'lt': {'symb': '<', 'nop': 2},
        'ge': {'symb': '>=', 'nop': 2},
        'le': {'symb': '<=', 'nop': 2},
        'eq': {'symb': '==', 'nop': 2},
        'ne': {'symb': '!=', 'nop': 2},
        'and': {'symb': '&', 'nop': 2},
        'or': {'symb': '|', 'nop': 2},
        'neg': {'symb': '-', 'nop': 1},
        'abs': {'symb': 'abs', 'nop': 1},
        'not': {'symb': '~', 'nop': 1},
        'log': {'symb': 'log', 'nop': 1},
        'sign': {'symb': 'sign', 'nop': 1},
        'sqrt': {'symb': 'sqrt', 'nop': 1},
        'tanh': {'symb': 'tanh', 'nop': 1},
        'pow': {'symb': '**', 'nop': 2},
        'max': {'symb': 'max', 'nop': -1},
        'min': {'symb': 'min', 'nop': -1},
    }


    @property
    def op_name(self) -> str:
        if self.op in self._biOps:
            return self._biOps[self.op]['symb']
        if self.op in self._Ops:
            return self._Ops[self.op]['symb']
        return self.op





    def _get_alias(self) -> str:
        op_aliases = {
            'add': 'ADD', 'sub': 'SUB', 'mul': 'MUL', 'div': 'DIV',
            'gt': 'GT', 'lt': 'LT', 'ge': 'GE', 'le': 'LE',
            'eq': 'EQ', 'ne': 'NE',
            'and': 'AND', 'or': 'OR',
            'neg': 'NEG', 'abs': 'ABS', 'not': 'NOT',
            'log': 'LOG', 'sign': 'SIGN', 'sqrt': 'SQRT', 'tanh': 'TANH',
            'bimax': 'MAX', 'bimin': 'MIN',
        }
        op_alias = op_aliases.get(self.op, self.op.upper())
        parts = [opnd._get_alias() for opnd in self.operands]
        return f"{op_alias}_{'_'.join(parts)}"

    def resolve(self, *args, **kwargs) -> FactorExpr:
        # Local FactorExpr keeps the existing TradeResearch evaluation API;
        # node binding and recursive reconstruction are owned by Alpha.
        return AlphaCompositeExpr.resolve(self, *args, **kwargs)

    def _structural_key(self) -> tuple:
        """Keep TradeResearch's published factor identity while Alpha owns the node."""
        keys = tuple(operand._structural_key() for operand in self.operands)
        if self.op in FactorExpr._SYMMETRIC_OPS:
            keys = tuple(sorted(keys, key=semantic_structural_key))
        return (type(self).__name__, self.op, keys)


# ═════════════════════════════════════════════════════════════════════════════
# 顶层便利函数：max / min 多元聚合
# ═════════════════════════════════════════════════════════════════════════════

def expr_max(*exprs: FactorExpr) -> FactorExpr:
    """多元逐元素最大值。"""
    if len(exprs) == 0:
        raise ValueError("expr_max requires at least one argument")
    if len(exprs) == 1:
        return exprs[0]
    return CompositeExpr('max', *exprs)


def expr_min(*exprs: FactorExpr) -> FactorExpr:
    """多元逐元素最小值。"""
    if len(exprs) == 0:
        raise ValueError("expr_min requires at least one argument")
    if len(exprs) == 1:
        return exprs[0]
    return CompositeExpr('min', *exprs)
