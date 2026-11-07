# =============================================================================
# tools/factors/expr/rolling.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

import pandas as pd
import numpy as np
from typing import (
    TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Set, Tuple
)

from tools.data.types import DataFreq

if TYPE_CHECKING:
    from tools.products.Product import Product


from alpha.factor.annotations import copy_annotation
from alpha.factor import (
    DEFAULT_MIN_PERIODS, DEFAULT_NAN_POLICY, NanPolicy, default_min_periods,
)
from alpha.factor.core import RollingOp as AlphaRollingOp
from alpha.factor.semantics import WindowSemantics

from .core import FactorExpr
from .leaf import ConstExpr, _to_expr

class RollingExpr(FactorExpr):
    """
    惰性滚动窗口节点 — 持有 data + window + 可选截断参数。

    不直接求值，而是通过 .mean() / .std() / .argmax() 等方法产生 RollingOp。

    Expression tree 角色：FactorExpr 子类，参与依赖追踪和序列化。

    operands = (data, window, [trunc_start, trunc_end])
    """

    _AGG_OPS = frozenset({
        'mean', 'std', 'var', 'min', 'max', 'sum', 'ema', 'skew',
        'corr', 'cov', 'argmax', 'argmin', 'argmax_raw', 'argmin_raw',
        'median', 'quantile', 'mad',
        'linreg_slope', 'linreg_r2', 'linreg_tstat', 'linreg_resid_std',
    })

    def __init__(self, data: FactorExpr, window: FactorExpr,
                 trunc_start: Optional[FactorExpr] = None,
                 trunc_end: Optional[FactorExpr] = None,
                 min_periods: int | None = DEFAULT_MIN_PERIODS,
                 nan_policy: NanPolicy = DEFAULT_NAN_POLICY):
        self._data = data
        self._window = window
        self._trunc_start = trunc_start
        self._trunc_end = trunc_end
        self._min_periods = _to_expr(min_periods) if min_periods is not None else None
        self._nan_policy = nan_policy

    @property
    def _operands(self) -> Sequence[FactorExpr]:
        ops = [self._data, self._window]
        if self._trunc_start is not None:
            ops.append(self._trunc_start)
        if self._trunc_end is not None:
            ops.append(self._trunc_end)
        return tuple(ops)

    @property
    def is_leaf_ref(self) -> bool:
        return False

    @property
    def op_name(self) -> str:
        return 'rolling'

    @property
    def bars(self) -> 'WindowBarsExpr':
        """将窗口长度解析为可参与截断边界运算的 bar 数表达式。"""
        return WindowBarsExpr(self._window)

    def semantics(self, *, min_periods: int | None = DEFAULT_MIN_PERIODS,
                  nan_policy: NanPolicy = DEFAULT_NAN_POLICY) -> 'RollingExpr':
        """Return a rolling expression with explicit window semantics."""
        return RollingExpr(self._data, self._window, self._trunc_start,
                           self._trunc_end, min_periods, nan_policy)

    # ── 截断 ──

    def truncate(self, start: Any, end: Any) -> 'RollingExpr':
        """返回带截断的新 RollingExpr."""
        return RollingExpr(self._data, self._window,
                           _to_expr(start), _to_expr(end),
                           self._min_periods, self._nan_policy)

    # ── 聚合方法 → RollingOp ──

    def mean(self) -> 'RollingOp':
        return self._make_rolling_op('mean')

    def std(self) -> 'RollingOp':
        return self._make_rolling_op('std')

    def var(self) -> 'RollingOp':
        return self._make_rolling_op('var')

    def min(self) -> 'RollingOp':
        return self._make_rolling_op('min')

    def max(self) -> 'RollingOp':
        return self._make_rolling_op('max')

    def sum(self) -> 'RollingOp':
        return self._make_rolling_op('sum')

    def ema(self) -> 'RollingOp':
        return self._make_rolling_op('ema')

    def skew(self) -> 'RollingOp':
        return self._make_rolling_op('skew')

    def median(self) -> 'RollingOp':
        return self._make_rolling_op('median')

    def quantile(self, q: Any) -> 'RollingOp':
        if isinstance(q, (int, float)) and not 0.0 <= float(q) <= 1.0:
            raise ValueError("rolling quantile q must be between 0 and 1")
        return self._make_rolling_op('quantile', q)

    def mad(self) -> 'RollingOp':
        return self._make_rolling_op('mad')

    def linreg_slope(self) -> 'RollingOp':
        return self._make_rolling_op('linreg_slope')

    def linreg_r2(self) -> 'RollingOp':
        return self._make_rolling_op('linreg_r2')

    def linreg_tstat(self) -> 'RollingOp':
        return self._make_rolling_op('linreg_tstat')

    def linreg_resid_std(self) -> 'RollingOp':
        return self._make_rolling_op('linreg_resid_std')

    def argmax(self) -> 'RollingOp':
        return self._make_rolling_op('argmax')

    def argmin(self) -> 'RollingOp':
        return self._make_rolling_op('argmin')

    def argmax_raw(self) -> 'RollingOp':
        return self._make_rolling_op('argmax_raw')

    def argmin_raw(self) -> 'RollingOp':
        return self._make_rolling_op('argmin_raw')

    def corr(self, other: Any) -> 'RollingOp':
        return self._make_rolling_op('corr', other)

    def cov(self, other: Any) -> 'RollingOp':
        return self._make_rolling_op('cov', other)

    def _make_rolling_op(self, agg: str, extra: Any = None) -> 'RollingOp':
        # 向前兼容：保留 'rolling_mean' 等 op 名用于 serialization/key
        op_key = f'rolling_{agg}'
        if extra is not None:
            return RollingOp(op_key, self._window, self._data, _to_expr(extra),
                             trunc_start=self._trunc_start,
                             trunc_end=self._trunc_end,
                             min_periods=self._min_periods,
                             nan_policy=self._nan_policy)
        return RollingOp(op_key, self._window, self._data,
                         trunc_start=self._trunc_start,
                         trunc_end=self._trunc_end,
                         min_periods=self._min_periods,
                         nan_policy=self._nan_policy)

    # ── 结构等价 ──

    def _structural_key(self) -> tuple:
        base = ('RollingExpr', self._data._structural_key(), self._window._structural_key())
        if self._trunc_start is not None:
            base += (self._trunc_start._structural_key(),)
        if self._trunc_end is not None:
            base += (self._trunc_end._structural_key(),)
        mp = (self._min_periods._structural_key()
              if isinstance(self._min_periods, FactorExpr) else self._min_periods)
        return base + (mp, self._nan_policy.value)

    def resolve(self, *args, **kwargs) -> 'FactorExpr':
        resolved_data = self._data.resolve(*args, **kwargs)
        resolved_window = self._window.resolve(*args, **kwargs)
        resolved_ts = self._trunc_start.resolve(*args, **kwargs) if self._trunc_start is not None else None
        resolved_te = self._trunc_end.resolve(*args, **kwargs) if self._trunc_end is not None else None
        resolved_mp = (self._min_periods.resolve(*args, **kwargs)
                       if isinstance(self._min_periods, FactorExpr) else self._min_periods)
        return copy_annotation(self,RollingExpr(resolved_data, resolved_window, resolved_ts, resolved_te,
                           resolved_mp, self._nan_policy))


    @property
    def dependencies(self) -> Set[FactorExpr]:
        deps: Set[FactorExpr] = set()
        deps.update(self._data.dependencies)
        deps.update(self._window.dependencies)
        if self._trunc_start is not None:
            deps.update(self._trunc_start.dependencies)
        if self._trunc_end is not None:
            deps.update(self._trunc_end.dependencies)
        if isinstance(self._min_periods, FactorExpr):
            deps.update(self._min_periods.dependencies)
        return deps

    def get_ref_types(self, typ: type, leaf_only: bool = False) -> Set[Any]:
        result: Set[Any] = set()
        if isinstance(self._data, typ) and (not leaf_only or self._data.is_leaf_ref):
            result.add(self._data)
        result.update(self._data.get_ref_types(typ, leaf_only))
        result.update(self._window.get_ref_types(typ, leaf_only))
        if self._trunc_start is not None:
            result.update(self._trunc_start.get_ref_types(typ, leaf_only))
        if self._trunc_end is not None:
            result.update(self._trunc_end.get_ref_types(typ, leaf_only))
        if isinstance(self._min_periods, FactorExpr):
            result.update(self._min_periods.get_ref_types(typ, leaf_only))
        return result


    def _get_alias(self) -> str:
        return 'rolling'


class WindowBarsExpr(FactorExpr):
    """滚动窗口在当前数据频率下对应的 bar 数。"""

    def __init__(self, window: FactorExpr):
        self.window = window

    @property
    def _operands(self) -> Sequence[FactorExpr]:
        return (self.window,)

    @property
    def op_name(self) -> str:
        return 'window_bars'

    def resolve(self, *args, **kwargs) -> 'WindowBarsExpr':
        return copy_annotation(self,WindowBarsExpr(self.window.resolve(*args, **kwargs)))



    def _get_alias(self) -> str:
        return f'BARS_{self.window._get_alias()}'

    def _structural_key(self) -> tuple:
        return ('WindowBarsExpr', self.window._structural_key())


def window_bars(window: Any) -> WindowBarsExpr:
    """Return the observation count represented by ``window`` at run time.

    Keeping this conversion inside the expression graph makes formulas that
    depend on their rolling sample size structurally identifiable.  Factor
    sources must use this helper instead of opaque custom ``FactorExpr``
    subclasses whose evaluation logic is absent from the semantic key.
    """
    return WindowBarsExpr(_to_expr(window))


# ═════════════════════════════════════════════════════════════════════════════
# RollingOp — 滚动聚合结果节点
# ═════════════════════════════════════════════════════════════════════════════

class RollingOp(FactorExpr, AlphaRollingOp):
    """
    滚动窗口聚合节点 — 由 RollingExpr 的 .mean()/.std() 等方法产生。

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
        extra_start = 1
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
        return (type(self).__name__, self.op, operand_keys) + self._structural_extra()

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
        return copy_annotation(self,type(self)(
            self.op, *resolved,
            min_periods=mp, nan_policy=self.nan_policy,
        ))






def _resolve_windows(
    window: Any,
    freq: Any,
    products: Sequence[Product],
    *,
    allow_zero: bool = False,
    allow_negative: bool = False,
) -> Tuple[bool, int, Dict[Product, int]]:
    """将 DataFreq 类型的窗口参数转为 bar 数量（整数）。"""
    bar_count = _coerce_bar_count_window(window, allow_zero=allow_zero, allow_negative=allow_negative)
    if bar_count is not None:
        if freq is None:
            raise ValueError("裸数字滚动窗口需要先解析数据频率，无法在 freq=None 时解释 bar 数")
        return True, bar_count, {}
    window = DataFreq(window)
    freq = DataFreq(freq)
    days = window.days
    freq_subday_sec = freq.subday.total_seconds()
    if freq_subday_sec == 0:
        subday_periods = 0
    else:
        subday_periods = int(window.subday.total_seconds() / freq_subday_sec)
    if days == 0:
        return True, subday_periods, {}
    else:
        product_periods = {product: int(subday_periods + days * getattr(product, freq.name).day_periods) for product in products}
        if product_periods.values() and len(set(product_periods.values())) == 1:
            return True, next(iter(product_periods.values())), {}
        return False, 0, product_periods


def _coerce_bar_count_window(
    window: Any,
    *,
    allow_zero: bool = False,
    allow_negative: bool = False,
) -> int | None:
    if isinstance(window, bool):
        return None
    if isinstance(window, int):
        if (window < 0 and not allow_negative) or (window == 0 and not allow_zero):
            raise ValueError(f"滚动窗口 bar 数必须为正整数，收到 {window!r}")
        return int(window)
    if isinstance(window, str):
        text = window.strip()
        signed_text = text[1:] if text.startswith("-") else text
        if signed_text.isdigit():
            count = int(text)
            if (count < 0 and not allow_negative) or (count == 0 and not allow_zero):
                raise ValueError(f"滚动窗口 bar 数必须为正整数，收到 {window!r}")
            return count
    return None


class IntervalBarsExpr(FactorExpr):
    """Causal per-product count of observed bars in inclusive [start, end].

    Each output includes only bars formed by that output timestamp. Union
    padding does not count; an observed bar with a NaN value still counts.
    """

    def __init__(self, start_ns: int, end_ns: int):
        self.start_ns = int(start_ns)
        self.end_ns = int(end_ns)
        if self.start_ns > self.end_ns:
            raise ValueError('interval start must not exceed end')

    @property
    def _operands(self) -> Sequence[FactorExpr]:
        return ()

    @property
    def op_name(self) -> str:
        return f'interval_bars:{self.start_ns}:{self.end_ns}'

    def _structural_key(self):
        return ('interval_bars', self.start_ns, self.end_ns)




def interval_bars(start: Any, end: Any) -> IntervalBarsExpr:
    """Count bars between two explicit nanosecond timestamps."""
    def timestamp(value):
        if isinstance(value, pd.Timestamp):
            return value.value
        return int(value)
    return IntervalBarsExpr(timestamp(start), timestamp(end))
