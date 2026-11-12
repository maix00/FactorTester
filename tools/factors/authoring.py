"""TradeResearch's public authoring surface over Alpha's factor DSL.

Alpha owns expression nodes, operator semantics, and factor aliases. This module
only binds the local data identities and execution-context adapters that
TradeResearch factor sources need.
"""
from __future__ import annotations

from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.adjustment import adjust_column
from tools.factors.adapters.alpha.bar_search import bar_distance, bar_since
from tools.factors.adapters.alpha.columns import (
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
from tools.factors.adapters.alpha.composite import expr_max, expr_min
from tools.factors.adapters.alpha.conditional import where
from tools.factors.adapters.alpha.refs import ConstExpr, ParamRef
from tools.factors.adapters.alpha.rolling.windows import interval_bars, window_bars
from tools.factors.adapters.alpha.scopes.lookback import (
    scope_bars,
    scope_session,
    scope_trading_day,
)
from tools.factors.adapters.alpha.signal_align import SignalAlign
from tools.factors.adapters.alpha.term_structure import (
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
