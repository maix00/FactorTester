from __future__ import annotations

from tools.testers.backtest.engines.native.performance_profile import (
    build_backtest_profiler,
)
from tools.testers.backtest.engines.native.profiling import (
    CumulativeBacktestProfiler,
)
from tools.testers.backtest.modules.margin_budget_impl.observability import (
    CumulativeMarginExecutionObserver,
    build_margin_execution_observer,
)
from tools.testers.profile_options import (
    normalize_margin_execution_profile,
    normalize_performance_profile,
)


def test_performance_profile_is_opt_in() -> None:
    assert normalize_performance_profile(None) is None
    assert build_backtest_profiler(None) is None


def test_cumulative_flow_profile_builds_pluggable_profiler() -> None:
    value = normalize_performance_profile({
        "kind": "cumulative_flow",
        "min_total_ms": 125.5,
    })

    assert value == {
        "kind": "cumulative_flow",
        "min_total_ms": 125.5,
    }
    profiler = build_backtest_profiler(value)
    assert isinstance(profiler, CumulativeBacktestProfiler)
    assert profiler.min_duration_ms == 125.5


def test_margin_execution_profile_is_opt_in_and_pluggable() -> None:
    assert normalize_margin_execution_profile(None) is None
    value = normalize_margin_execution_profile({"min_total_ms": 15})
    assert value == {"kind": "cumulative", "min_total_ms": 15.0}
    observer = build_margin_execution_observer(value)
    assert isinstance(observer, CumulativeMarginExecutionObserver)
    assert observer.min_total_ms == 15.0
