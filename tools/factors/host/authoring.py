"""Stable TradeResearch bindings exposed to factor source code."""
from __future__ import annotations

from tools.data.types import DataColumn, DataFreq
from tools.factors.host.adjustment import adjust_column
from tools.factors.host.bar_search import bar_distance, bar_since
from tools.factors.host.columns import (
    CLOSE,
    CLOSE_RAW,
    HIGH,
    HIGH_RAW,
    LOW,
    LOW_RAW,
    OPEN,
    OPEN_RAW,
    OPEN_INTEREST,
    SETTLE,
    SMALL_VAL,
    TURNOVER,
    VOLUME,
    VWAP,
    ColumnRef,
)
from tools.factors.host.composite import expr_max, expr_min
from tools.factors.host.conditional import where
from tools.factors.host.refs import ConstExpr, ParamRef
from tools.factors.host.rolling.windows import interval_bars, window_bars
from tools.factors.host.scopes.lookback import (
    scope_bars,
    scope_session,
    scope_trading_day,
)
from tools.factors.host.signal_align import SignalAlign
from tools.factors.host.term_structure import (
    term_carry_annualized,
    term_contango,
    term_curvature,
    term_log_ratio,
    term_rank_value,
    term_ratio,
    term_slope,
    term_slope_segment,
    term_spread,
)

__all__ = [
    "DataColumn", "DataFreq", "ColumnRef", "ConstExpr", "ParamRef",
    "OPEN", "HIGH", "LOW", "CLOSE", "VOLUME", "TURNOVER", "OPEN_INTEREST",
    "VWAP", "SETTLE", "OPEN_RAW", "HIGH_RAW", "LOW_RAW", "CLOSE_RAW",
    "SMALL_VAL", "adjust_column", "bar_distance", "bar_since", "interval_bars",
    "window_bars", "scope_bars", "scope_session", "scope_trading_day",
    "SignalAlign", "term_carry_annualized", "term_contango", "term_curvature",
    "term_log_ratio", "term_rank_value", "term_ratio", "term_slope",
    "term_slope_segment", "term_spread", "expr_max", "expr_min", "where",
]
