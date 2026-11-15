FACTOR_WORKSPACE = True

if FACTOR_WORKSPACE:
    from alpha.factor import (
        CANDIDATE,
        CURRENT,
        ContinuousAdjustmentExpr,
        FactorExpr,
    )
    from tools.factors.authoring import (
        CLOSE,
        CLOSE_RAW,
        ColumnRef,
        ConstExpr,
        DataColumn,
        DataFreq,
        expr_max,
        expr_min,
        HIGH,
        HIGH_RAW,
        LOW,
        LOW_RAW,
        OPEN,
        OPEN_RAW,
        OPEN_INTEREST,
        ParamRef,
        SETTLE,
        SMALL_VAL,
        TURNOVER,
        VOLUME,
        VWAP,
        where,
        adjust_column,
        bar_distance,
        bar_since,
        interval_bars,
        scope_bars,
        scope_session,
        scope_trading_day,
        SignalAlign,
        term_carry_annualized,
        term_contango,
        term_curvature,
        term_log_ratio,
        term_rank_value,
        term_ratio,
        term_slope,
        term_slope_segment,
        term_spread,
        window_bars,
    )
    from tools.factors.FactorFamily import FactorFamily
    from tools.factors.adapters.alpha.evaluation.factor import Factor
    from tools.factors.Parameters import (
        FactorFreqParam,
        FactorNextPeriodReturns,
        ReverseParam,
    )
    from tools.factors.PrecomputedFactorArtifact import PrecomputedFactorArtifact
    from tools.factors.temporal_support import (
        HACResolution,
        TemporalInference,
        TemporalSupport,
        infer_factor_input_support,
        resolve_hac_lag,
        temporal_support_for_factor,
        temporal_support_for_ic,
    )
