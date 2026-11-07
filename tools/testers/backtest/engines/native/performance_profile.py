"""Validated opt-in performance profiling for one native backtest run."""

from __future__ import annotations

from typing import Any

from .profiling import BacktestProfiler, CumulativeBacktestProfiler
from tools.testers.profile_options import normalize_performance_profile


def build_backtest_profiler(value: Any) -> BacktestProfiler | None:
    normalized = normalize_performance_profile(value)
    if normalized is None:
        return None
    return CumulativeBacktestProfiler(
        min_duration_ms=float(normalized["min_total_ms"]),
    )
