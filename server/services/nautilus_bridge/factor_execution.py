"""Canonical backtest factor execution mode.

This is deliberately separate from adjustment policy: a RunSpec selects when
the frozen factor graph runs, while adjustment direction and inputs stay on
the FactorExpr/FactorParam graph.
"""

from __future__ import annotations

from typing import Literal

FactorExecutionMode = Literal["precomputed", "incremental"]


def freeze_factor_execution_mode(value: object = None) -> FactorExecutionMode:
    """Freeze an explicit backtest calculation mode into the RunSpec."""
    mode = str(value or "precomputed").strip().lower()
    if mode not in {"precomputed", "incremental"}:
        raise ValueError(
            "factor_mode must be 'precomputed' or 'incremental'"
        )
    return mode  # type: ignore[return-value]
