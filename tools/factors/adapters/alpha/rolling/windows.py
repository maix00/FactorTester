"""TradeResearch window descriptors required by the Alpha plan bridge."""
from __future__ import annotations

from typing import Any, Dict, Sequence, Tuple

import pandas as pd

from tools.data.types import DataFreq
from alpha.factor import FactorExpr
from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr
from tools.factors.adapters.alpha.refs import _to_expr
from alpha.factor import WindowBarsExpr as AlphaWindowBarsExpr
from alpha.factor.annotations import copy_annotation


class WindowBarsExpr(TradeResearchFactorExpr, AlphaWindowBarsExpr):
    """The observation count represented by a duration at runtime."""

    def __init__(self, window: FactorExpr):
        AlphaWindowBarsExpr.__init__(self, _to_expr(window))

    @property
    def _operands(self) -> tuple[FactorExpr, ...]:
        return (self.window,)

    @property
    def op_name(self) -> str:
        return 'window_bars'

    def resolve(self, *args, **kwargs) -> 'WindowBarsExpr':
        return copy_annotation(self, WindowBarsExpr(self.window.resolve(*args, **kwargs)))

    def _structural_key(self) -> tuple:
        return ('WindowBarsExpr', self.window._structural_key())


def window_bars(window: Any) -> WindowBarsExpr:
    """Return the frequency-dependent number of observations in ``window``."""
    return WindowBarsExpr(_to_expr(window))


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


def _resolve_windows(
    window: Any,
    freq: Any,
    products: Sequence[Any],
    *,
    allow_zero: bool = False,
    allow_negative: bool = False,
) -> Tuple[bool, int, Dict[Any, int]]:
    """Resolve a bar or duration window for the selected product calendars."""
    bar_count = _coerce_bar_count_window(
        window, allow_zero=allow_zero, allow_negative=allow_negative,
    )
    if bar_count is not None:
        if freq is None:
            raise ValueError("裸数字滚动窗口需要先解析数据频率，无法在 freq=None 时解释 bar 数")
        return True, bar_count, {}
    window = DataFreq(window)
    freq = DataFreq(freq)
    days = window.days
    freq_subday_sec = freq.subday.total_seconds()
    subday_periods = (
        0 if freq_subday_sec == 0
        else int(window.subday.total_seconds() / freq_subday_sec)
    )
    if days == 0:
        return True, subday_periods, {}
    product_periods = {
        product: int(subday_periods + days * getattr(product, freq.name).day_periods)
        for product in products
    }
    if product_periods and len(set(product_periods.values())) == 1:
        return True, next(iter(product_periods.values())), {}
    return False, 0, product_periods


class IntervalBarsExpr(TradeResearchFactorExpr):
    """Causal per-product count of observed bars in inclusive [start, end]."""

    def __init__(self, start_ns: int, end_ns: int):
        self.start_ns = int(start_ns)
        self.end_ns = int(end_ns)
        if self.start_ns > self.end_ns:
            raise ValueError('interval start must not exceed end')

    @property
    def _operands(self) -> tuple[FactorExpr, ...]:
        return ()

    @property
    def op_name(self) -> str:
        return f'interval_bars:{self.start_ns}:{self.end_ns}'

    def _structural_key(self) -> tuple:
        return ('interval_bars', self.start_ns, self.end_ns)


def interval_bars(start: Any, end: Any) -> IntervalBarsExpr:
    """Count bars between two explicit timestamps."""
    def timestamp(value: Any) -> int:
        if isinstance(value, pd.Timestamp):
            return value.value
        return int(value)

    return IntervalBarsExpr(timestamp(start), timestamp(end))


__all__ = [
    'IntervalBarsExpr', 'WindowBarsExpr', '_resolve_windows',
    'interval_bars', 'window_bars',
]
