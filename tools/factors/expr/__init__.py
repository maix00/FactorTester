# =============================================================================
# tools/factors/expr/__init__.py
# 因子表达式系统 — 统一导出
# =============================================================================

FACTOR_WORKSPACE = True

if FACTOR_WORKSPACE:
    # ═════════════════════════════════════════════════════════════════════════
    # 预定义常用列引用（在所有子模块加载后定义，避免循环导入）
    # ═════════════════════════════════════════════════════════════════════════
    from tools.data.types import DataColumn, DataFreq

    from tools.factors.adapters.bar_search import bar_distance, bar_since
    from tools.factors.adapters.composite import expr_max, expr_min
    from tools.factors.adapters.conditional import where
    from .core import EvaluateContext, FactorExpr
    from .leaf import (
        CategoryBoolRef, ColumnRef, ConstExpr, ParamRef, _to_expr,
    )
    from alpha.factor import ContinuousAdjustmentExpr
    from tools.factors.adapters.adjustment import adjust_column
    from tools.factors.adapters.lookback_scope import (
        BarCountScope,
        LookbackScope,
        SessionScope,
        TradingDayScope,
        scope_bars,
        scope_session,
        scope_trading_day,
    )
    from alpha.factor import CANDIDATE, CURRENT, MatchValueRef
    from .operands import OperandExpr
    from tools.factors.adapters.rolling_builder import RollingBuilderAdapter
    from tools.factors.adapters.rolling_windows import (
        WindowBarsExpr,
        _resolve_windows,
        window_bars,
        interval_bars,
    )
    from tools.factors.adapters.signal_align import SignalAlign
    from .signal_align import signal_align
    from tools.factors.adapters.term_structure import (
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
    from .timeline import (
        PanelTimeline,
        build_panel_timeline,
        compact_observed,
        scatter_observed,
    )
    OPEN = ColumnRef(DataColumn.OPEN_ADJUSTED)
    HIGH = ColumnRef(DataColumn.HIGH_ADJUSTED)
    LOW = ColumnRef(DataColumn.LOW_ADJUSTED)
    CLOSE = ColumnRef(DataColumn.CLOSE_ADJUSTED)
    VOLUME = ColumnRef(DataColumn.VOLUME)
    TURNOVER = ColumnRef(DataColumn.TURNOVER)
    OPEN_INTEREST = ColumnRef(DataColumn.OPEN_INTEREST)
    VWAP = ColumnRef(DataColumn.VWAP)
    SETTLE = ColumnRef(DataColumn.SETTLEMENT_PRICE)

    OPEN_RAW = ColumnRef(DataColumn.OPEN)
    HIGH_RAW = ColumnRef(DataColumn.HIGH)
    LOW_RAW = ColumnRef(DataColumn.LOW)
    CLOSE_RAW = ColumnRef(DataColumn.CLOSE)

    SMALL_VAL = ConstExpr(1e-10)

__factor_workspace__ = (
    "CURRENT",
    "CANDIDATE",
    "scope_bars",
    "scope_session",
    "scope_trading_day",
    "bar_since",
    "bar_distance",
    "window_bars",
    "interval_bars",
    "OPEN",
    "HIGH",
    "LOW",
    "CLOSE",
    "VOLUME",
    "TURNOVER",
    "OPEN_INTEREST",
    "VWAP",
    "SETTLE",
    "OPEN_RAW",
    "HIGH_RAW",
    "LOW_RAW",
    "CLOSE_RAW",
    "SMALL_VAL",
    "adjust_column",
)
