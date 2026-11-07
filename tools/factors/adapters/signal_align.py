"""TradeResearch context adapter for Alpha signal-alignment nodes."""
from __future__ import annotations

from typing import Any, Callable, cast

import pandas as pd
from alpha.factor.annotations import copy_annotation

from tools.factors.adapters.composite import CompositeExprAdapter
from tools.factors.expr.core import FactorExpr

# ═════════════════════════════════════════════════════════════════════════════
# 信号对齐表达式节点
# ═════════════════════════════════════════════════════════════════════════════

class SignalAlign(CompositeExprAdapter):
    """

    _presentation_kind = "SignalAlign"
    信号对齐表达式节点 — 作为 CompositeExpr 的一元运算。

    将操作数表达式的求值结果对齐到等间隔信号时间点。
    op = 'SIGNAL_ALIGN'，operands = (func_expr,)

    参数：
        operand         : 被包裹的因子表达式
        signal_freq     : 目标信号频率（如 '1d', '1h'，可以是 $F 参数的值）
        basepoint       : 基准点选择策略 'last'/'first'/callable，默认 'last'
        daily_basepoint : 日倍频时的具体时间基准点，None 则用 basepoint
        end_session_skip: 是否跳过盘间间隔（仅子日频生效），默认 False
        end_session_gap : 盘间间隔阈值，默认 3hours
    """

    def __new__(cls, operand: FactorExpr, *args, **kwargs):
        return super().__new__(cls, 'SIGNAL_ALIGN', operand)

    def __init__(self, operand: FactorExpr, signal_freq: Any,
                 basepoint: 'str|Callable' = 'last',
                 daily_basepoint: 'str|None' = None,
                 end_session_skip: bool = False,
                 end_session_gap: pd.Timedelta = cast(pd.Timedelta, pd.Timedelta('3hours'))):
        CompositeExprAdapter.__init__(self, 'SIGNAL_ALIGN', operand)
        self.signal_freq = signal_freq
        self.basepoint = basepoint
        self.daily_basepoint = daily_basepoint
        self.end_session_skip = end_session_skip
        self.end_session_gap = end_session_gap
    def _structural_extra(self) -> tuple:
        return ('signal_freq', str(self.signal_freq),
                'basepoint', str(self.basepoint),
                'daily_basepoint', str(self.daily_basepoint),
                'end_session_skip', self.end_session_skip,
                'end_session_gap', str(self.end_session_gap))

    def _structural_key(self) -> tuple:
        # SignalAlign inherits CompositeExpr for graph traversal, but its
        # sampling contract is part of factor identity. Omitting these fields
        # aliases distinct frequencies and lets the Rust planner CSE them.
        return super()._structural_key() + self._structural_extra()

    def _presentation_fields(self):
        return "SignalAlign", {"operands": self.operands}

    def resolve(self, *args, **kwargs) -> FactorExpr:
        resolved: FactorExpr = SignalAlign(
            self.operands[0].resolve(*args, **kwargs),
            self.signal_freq,
            basepoint=self.basepoint,
            daily_basepoint=self.daily_basepoint,
            end_session_skip=self.end_session_skip,
            end_session_gap=self.end_session_gap,
        )
        return copy_annotation(self,resolved)



    # ── 展示 ──

    @property
    def op_name(self) -> str:
        return f'SIGNAL@{self.signal_freq}'

    def _get_alias(self) -> str:
        inner = self.operands[0]._get_alias()
        return f'SIGNAL_{inner}'
