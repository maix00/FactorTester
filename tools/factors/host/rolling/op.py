"""TradeResearch context adapter for Alpha's Rust-owned rolling node."""
from __future__ import annotations

from typing import List, Optional, Sequence

import numpy as np
from alpha.factor import DEFAULT_MIN_PERIODS, DEFAULT_NAN_POLICY, NanPolicy, default_min_periods
from alpha.factor.annotations import copy_annotation
from alpha.factor import RollingOp as AlphaRollingOp
from alpha.factor.semantics import WindowSemantics

from tools.factors.host.expression import FactorExpr, TradeResearchFactorExpr
from tools.factors.host.refs import ConstExpr

# ═════════════════════════════════════════════════════════════════════════════
# HostRollingOp — Alpha rolling node host-context adapter
# ═════════════════════════════════════════════════════════════════════════════

class HostRollingOp(TradeResearchFactorExpr, AlphaRollingOp):
    """
    Rust-plan adapter created from Alpha rolling operators plus host window context.

    operands = (window, data1, data2, ..., [trunc_start, trunc_end])
    window 是第一 operand，数据 operands 紧随其后，
    可选的 trunc_start / trunc_end 在最末尾。
    """

    def __init__(self, op: str, window: FactorExpr, *data_and_trunc: FactorExpr,
                 trunc_start: Optional[FactorExpr] = None,
                 trunc_end: Optional[FactorExpr] = None,
                 min_periods: int | None = DEFAULT_MIN_PERIODS,
                 nan_policy: NanPolicy = DEFAULT_NAN_POLICY):
        # 拼出 operands: (window, *data, [trunc_start], [trunc_end])
        operands: List[FactorExpr] = [window]
        if trunc_start is not None and trunc_end is not None:
            operands.extend(data_and_trunc[:-2] if len(data_and_trunc) >= 3 else data_and_trunc)
            operands.append(trunc_start)
            operands.append(trunc_end)
        elif trunc_start is not None or trunc_end is not None:
            # 单边截断：最后一个是 trunc
            operands.extend(data_and_trunc[:-1])
            operands.append(trunc_start or trunc_end)
        else:
            operands.extend(data_and_trunc)

        window_value = window.value if isinstance(window, ConstExpr) else window
        if isinstance(window_value, (int, np.integer)) and not isinstance(window_value, bool):
            semantics_window = int(window_value)
        else:
            semantics_window = 1
        min_periods_value = min_periods
        if isinstance(min_periods_value, ConstExpr):
            min_periods_value = min_periods_value.value
        elif hasattr(min_periods_value, "param"):
            min_periods_value = getattr(min_periods_value.param, "default_value", None)
        if (
            isinstance(min_periods_value, (int, np.integer))
            and not isinstance(min_periods_value, bool)
        ):
            semantics_min_periods = int(min_periods_value)
        else:
            semantics_min_periods = None
        if semantics_min_periods is not None and semantics_window < semantics_min_periods:
            semantics_window = semantics_min_periods
        alpha_op = op.removeprefix("rolling_")
        if alpha_op == "quantile":
            alpha_op = "quantile"
        alpha_data = data_and_trunc[0] if data_and_trunc else window
        AlphaRollingOp.__init__(
            self,
            alpha_op,
            alpha_data,
            semantics_window,
            WindowSemantics(semantics_window, semantics_min_periods, nan_policy),
        )
        self.op = op
        self.window = window
        self.operands = tuple(operands)
        self._trunc_start = trunc_start
        self._trunc_end = trunc_end
        self.min_periods = min_periods
        self.nan_policy = nan_policy

    @property
    def _operands(self) -> Sequence[FactorExpr]:
        return self.operands

    def _structural_key(self) -> tuple:
        operand_keys = tuple(operand._structural_key() for operand in self._operands)
        return ('RollingOp', self.op, operand_keys) + self._structural_extra()

    def _presentation_fields(self):
        return 'RollingOp', {
            'window': self.window,
            '_trunc_start': self._trunc_start,
            '_trunc_end': self._trunc_end,
            '_n_data': self._n_data,
            '_data_start': self._data_start,
            'operands': self.operands,
            'op': self.op,
        }

    @property
    def trunc_start(self) -> Optional[FactorExpr]:
        return self._trunc_start

    @property
    def trunc_end(self) -> Optional[FactorExpr]:
        return self._trunc_end

    @property
    def _data_start(self) -> int:
        """数据 operands 的起始索引（跳过 window）。"""
        return 1

    @property
    def _n_data(self) -> int:
        """数据 operands 的数量。"""
        n = len(self.operands) - 1  # 减去 window
        if self._trunc_start is not None:
            n -= 1
        if self._trunc_end is not None:
            n -= 1
        n = max(0, n)
        if self.op == 'rolling_quantile':
            return max(0, n - 1)
        return n

    @property
    def quantile(self) -> float | None:
        if self.op != 'rolling_quantile':
            return None
        q_expr = self.operands[self._data_start + self._n_data]
        if not isinstance(q_expr, ConstExpr):
            raise TypeError("rolling_quantile q must resolve to a scalar constant")
        q = float(q_expr.value)
        if not 0.0 <= q <= 1.0:
            raise ValueError("rolling quantile q must be between 0 and 1")
        return q

    @property
    def quantile_expr(self) -> FactorExpr | None:
        """Return unresolved q for metadata/formula rendering before parameters resolve."""
        if self.op != 'rolling_quantile':
            return None
        return self.operands[self._data_start + self._n_data]

    # ── 算子映射：op → lambda(*series_or_dfs, window) ──



    def _min_periods_value(self, window: int) -> int:
        value = self.min_periods
        if value is None:
            return default_min_periods(self.op, window)
        if isinstance(value, ConstExpr):
            return int(value.value)
        if hasattr(value, "param") and hasattr(value.param, "default_value"):
            return int(value.param.default_value)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError("min_periods must resolve to an integer constant")
        return int(value)




    # ── 展示方法 ──

    @property
    def operand(self) -> FactorExpr:
        """数据操作数（向后兼容，一元时使用）。"""
        return self.operands[self._data_start]

    @property
    def op_name(self) -> str:
        p = self.window
        label = str(p.value) if isinstance(p, ConstExpr) else str(p)
        return f"{self.op.upper()}_{label}"


    def _get_alias(self) -> str:
        parts = [self.op]
        for opnd in self.operands[self._data_start:]:
            parts.append(opnd._get_alias())
        p_expr = self.window
        p = str(p_expr.value) if isinstance(p_expr, ConstExpr) else str(p_expr).replace(' ', '')
        parts.append(p)
        return "_".join(parts)

    def _structural_extra(self) -> tuple:
        extra = ()
        if self._trunc_start is not None:
            extra += (self._trunc_start._structural_key(),)
        if self._trunc_end is not None:
            extra += (self._trunc_end._structural_key(),)
        mp = (self.min_periods._structural_key()
              if isinstance(self.min_periods, FactorExpr) else self.min_periods)
        return extra + (mp, self.nan_policy.value)

    def resolve(self, *args, **kwargs) -> 'FactorExpr':
        resolved = [opnd.resolve(*args, **kwargs) for opnd in self._operands]
        mp = (self.min_periods.resolve(*args, **kwargs)
              if isinstance(self.min_periods, FactorExpr) else self.min_periods)
        quantile_input = 1 if self.op == 'rolling_quantile' else 0
        data_end = self._data_start + self._n_data + quantile_input
        resolved_data = resolved[self._data_start:data_end]
        next_boundary = data_end
        trunc_start = None
        trunc_end = None
        if self._trunc_start is not None:
            trunc_start = resolved[next_boundary]
            next_boundary += 1
        if self._trunc_end is not None:
            trunc_end = resolved[next_boundary]
        return copy_annotation(self, type(self)(
            self.op, resolved[0], *resolved_data,
            trunc_start=trunc_start, trunc_end=trunc_end,
            min_periods=mp, nan_policy=self.nan_policy,
        ))
