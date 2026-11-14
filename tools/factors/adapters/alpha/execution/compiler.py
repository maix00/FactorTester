"""TradeResearch adapter for Alpha's shared incremental factor plan."""
from __future__ import annotations
from typing import Any
import pandas as pd
from tools.data.types import DataFreq
from alpha.factor import FactorExpr
from tools.factors.adapters.alpha.errors import UnsupportedStreamingFactor


class SingleFactorIncrementalExecutor:
    """Single-factor view over the shared multi-factor executor."""

    def __init__(self, factor_alias: str, multi: Any) -> None:
        self.factor_alias = factor_alias
        self._multi = multi
        self._plan = multi._plan

    def on_bar(self, *args, **kwargs) -> None:
        self._multi.on_bar(*args, **kwargs)

    def on_signal(self, timestamp: pd.Timestamp) -> dict[Any, float]:
        return dict(self._multi.on_signal(timestamp)[self.factor_alias])


def compile_incremental_factor(
    factor_alias: str,
    expression: FactorExpr,
    products: tuple[Any, ...],
    *,
    source_freq: DataFreq | str | None = None,
    session_calendar: Any = None,
    event_line: Any = None,
    execution_mode: str = "backtest",
) -> SingleFactorIncrementalExecutor:
    """Compile one author-facing FactorExpr into a run-scoped executor."""

    multi = compile_incremental_factors(
        {factor_alias: expression}, products, source_freq=source_freq,
        session_calendar=session_calendar, event_line=event_line,
        execution_mode=execution_mode,
    )
    return SingleFactorIncrementalExecutor(factor_alias, multi)


def compile_incremental_factors(
    expressions: dict[str, FactorExpr],
    products: tuple[Any, ...],
    *,
    source_freq: DataFreq | str | None = None,
    session_calendar: Any = None,
    event_line: Any = None,
    execution_mode: str = "backtest",
):
    """Compile several factors into one shared Alpha incremental plan."""
    if not expressions:
        raise ValueError("incremental factor set must be non-empty")
    from tools.factors.adapters.alpha.planning.incremental import compile_alpha_incremental
    return compile_alpha_incremental(
        expressions, products, source_freq=source_freq,
        session_calendar=session_calendar, event_line=event_line,
        execution_mode=execution_mode,
    )
