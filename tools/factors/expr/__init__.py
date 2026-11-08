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

    from tools.factors.host.bar_search import bar_distance, bar_since
    from tools.factors.host.composite import expr_max, expr_min
    from tools.factors.host.conditional import where
    from alpha.factor import FactorExpr
    from tools.factors.host.expression import EvaluateContext
    from tools.factors.host.refs import (
        CategoryBoolRef, ColumnRef, ConstExpr, ParamRef, _to_expr,
    )
    from alpha.factor import ContinuousAdjustmentExpr
    from tools.factors.host.adjustment import adjust_column
    from tools.factors.host.scopes.lookback import (
        BarCountScope,
        LookbackScope,
        SessionScope,
        TradingDayScope,
        scope_bars,
        scope_session,
        scope_trading_day,
    )
    from alpha.factor import CANDIDATE, CURRENT, MatchValueRef
    from tools.factors.host.rolling.builder import RollingBuilderAdapter
    from tools.factors.host.rolling.windows import (
        WindowBarsExpr,
        _resolve_windows,
        window_bars,
        interval_bars,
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
