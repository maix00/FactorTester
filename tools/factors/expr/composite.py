# =============================================================================
# tools/factors/expr/composite.py
# Compatibility expression labels and structural simplifications.
# =============================================================================
from __future__ import annotations

from typing import Any, cast


from .core import FactorExpr
from .operands import OperandExpr
from .leaf import ConstExpr


class CompositeExpr(OperandExpr):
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


    def __new__(cls, op: str, *operands: FactorExpr, **kwargs) -> 'FactorExpr':
        """Normalize expression structure without evaluating factor data.

        等价化简：
          - neg(neg(a))         → a
          - neg(sub(a, b))      → sub(b, a)
          - add(a, Const(0))    → a
          - sub(a, Const(0))    → a
          - mul(a, Const(1))    → a
          - mul(a, Const(0))    → Const(0)
          - div(a, Const(1))    → a
          - pow(a, Const(1))    → a
          - pow(a, Const(0))    → Const(1)
          - sub(a, Const(c))    → add(a, Const(-c))
          - div(a, Const(c))    → mul(a, Const(1/c))
        """
        # ── 等价化简 ──
        if op == 'neg' and len(operands) == 1:
            inner = operands[0]
            if isinstance(inner, CompositeExpr):
                # neg(neg(a)) → a
                if inner.op == 'neg':
                    return inner.operands[0]
                # neg(sub(a, b)) → sub(b, a)
                if inner.op == 'sub':
                    return CompositeExpr('sub', inner.operands[1], inner.operands[0])

        # ── 身份消元 / 常量优化 ──
        if len(operands) == 2 and isinstance(operands[1], ConstExpr):
            c = cast(ConstExpr, operands[1]).value
            a = operands[0]
            if op == 'add' and c == 0:
                return a
            if op == 'sub' and c == 0:
                return a
            if op == 'mul':
                if c == 1:
                    return a
                if c == 0:
                    return ConstExpr(0)
            if op == 'div' and c == 1:
                return a
            if op == 'pow':
                if c == 1:
                    return a
                if c == 0:
                    return ConstExpr(1)

        # sub(a, Const(c)) → add(a, Const(-c))
        if op == 'sub' and len(operands) == 2:
            if isinstance(operands[1], ConstExpr):
                v = cast(ConstExpr, operands[1]).value
                try:
                    neg_v = -v
                    return cls.__new__(cls, 'add', operands[0], ConstExpr(neg_v))
                except (TypeError, ValueError):
                    pass

        # div(a, Const(c)) → mul(a, Const(1/c))
        if op == 'div' and len(operands) == 2:
            if isinstance(operands[1], ConstExpr):
                v = cast(ConstExpr, operands[1]).value
                try:
                    inv_v = 1.0 / v
                    return cls.__new__(cls, 'mul', operands[0], ConstExpr(inv_v))
                except (TypeError, ValueError, ZeroDivisionError):
                    pass

        return super().__new__(cls)

    def __init__(self, op: str, *operands: FactorExpr):
        super().__init__(op, *operands)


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
