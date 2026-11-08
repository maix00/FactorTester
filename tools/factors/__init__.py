FACTOR_WORKSPACE = True

if FACTOR_WORKSPACE:
    from alpha.factor import (
        CANDIDATE,
        CURRENT,
        ContinuousAdjustmentExpr,
        FactorExpr,
    )
    from tools.factors.host.adjustment import adjust_column
    from tools.factors.host.bar_search import bar_distance, bar_since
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
    SMALL_VAL = ConstExpr(1e-10)
    from tools.factors.FactorFamily import FactorFamily
    from tools.factors.Factors import Factor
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
