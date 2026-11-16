"""Bind TradeResearch inputs to Alpha's shared incremental factor plan."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd
from alpha.factor import SignalAlign as AlphaSignalAlign
from alpha.factor import walk_expression

from tools.factors.adapters.alpha.errors import UnsupportedStreamingFactor
from tools.factors.adapters.alpha.execution.incremental import AlphaIncrementalExecutor
from alpha.factor.operators.adjustment import ContinuousAdjustmentExpr
from alpha.factor.compiler.plan_spec import PlanSpecMergeError, merge_plan_specs


class UnsupportedByAlphaPlan(UnsupportedStreamingFactor):
    pass


def _is_daily_signal(expression: Any) -> bool:
    """Identify Alpha's calendar-day signals for a useful fail-closed error."""
    if not isinstance(expression, AlphaSignalAlign):
        return False
    frequency = str(expression.signal_freq).strip().lower()
    if frequency in {"daily", "1day"}:
        return True
    try:
        interval_ns = int(pd.Timedelta(frequency).value)
    except (TypeError, ValueError, OverflowError):
        return False
    day_ns = int(pd.Timedelta(days=1).value)
    return interval_ns >= day_ns and interval_ns % day_ns == 0


def _realtime_input_blockers(expressions: Mapping[str, Any]) -> tuple[str, ...]:
    from tools.data.types import DataColumn, DataColumnRef
    from tools.factors.adapters.alpha.refs import ColumnRef

    adjusted_native = {
        DataColumn.OPEN_ADJUSTED, DataColumn.HIGH_ADJUSTED,
        DataColumn.LOW_ADJUSTED, DataColumn.CLOSE_ADJUSTED,
        DataColumn.ADJUSTMENT_MUL, DataColumn.ADJUSTMENT_ADD,
    }
    blockers = []
    for expression in expressions.values():
        for node in walk_expression(expression):
            if isinstance(node, ContinuousAdjustmentExpr):
                pass  # Alpha freezes the operator; Nautilus applies it on the native stream.
            elif isinstance(node, ColumnRef) and isinstance(node.column, DataColumnRef):
                if dict(node.column.adjustment).get("state") != "raw":
                    blockers.append(
                        "precomputed or unspecified Bundle adjustment columns are backtest-only"
                    )
            elif isinstance(node, ColumnRef) and node.column in adjusted_native:
                blockers.append(
                    f"precomputed adjustment input {node.column.name} is backtest-only"
                )
    return tuple(dict.fromkeys(blockers))


def shared_factor_plan_spec(
    expressions: Mapping[str, Any], products: tuple[Any, ...], *, source_freq=None,
    session_calendar=None, event_line=None, factor_mode: str | None = None,
):
    if not expressions or not products:
        raise UnsupportedByAlphaPlan("empty factor set")
    specs = []
    for alias, expression in expressions.items():
        # Bind host DataColumn identities before Alpha serializes the graph.
        # Native adjusted columns resolve to Alpha's adjustment operator here;
        # no host operator plan is needed for SignalAlign or its child.
        expression = expression.resolve()
        from tools.factors.adapters.alpha.cross_sectional import CrossSectionalExprAdapter
        from tools.factors.adapters.alpha.refs import ConstExpr

        for node in walk_expression(expression):
            if isinstance(node, ConstExpr) and isinstance(
                node.value, (list, tuple, dict, np.ndarray, pd.Series, pd.DataFrame),
            ):
                raise UnsupportedByAlphaPlan("streaming constants must be scalar")
            if isinstance(node, CrossSectionalExprAdapter) and node.op in {"cs_corr", "cs_spearman"}:
                raise UnsupportedByAlphaPlan(
                    "cross-sectional correlation requires product-level live signal values"
                )
        from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

        # Alpha owns factor operators and plan serialization. This adapter
        # lowers host scope wrappers and binds the source context; this module
        # then merges Alpha's typed specs with shared Nautilus input streams.
        spec = alpha_plan_spec(
            expression, products=products, source_freq=source_freq,
            session_calendar=session_calendar, factor_mode=factor_mode,
        )
        if spec is None:
            if _is_daily_signal(expression):
                raise UnsupportedByAlphaPlan(
                    "daily SignalAlign requires a frozen session calendar and close boundary"
                )
            raise UnsupportedByAlphaPlan(f"{alias} is not representable by the Alpha plan")
        specs.append(spec)

    try:
        merged = merge_plan_specs(specs)
    except PlanSpecMergeError as exc:
        raise UnsupportedByAlphaPlan(str(exc)) from exc
    return merged, specs


def compile_alpha_incremental(
    expressions: Mapping[str, Any],
    products: tuple[Any, ...],
    *,
    source_freq=None,
    session_calendar=None,
    event_line=None,
    execution_mode: str = "backtest",
):
    from alpha import FactorPlanState
    from alpha.factor import warmup_requirements
    mode = str(execution_mode).strip().lower()
    if mode not in {"backtest", "paper", "live"}:
        raise ValueError(f"unsupported factor execution mode: {execution_mode!r}")
    if mode in {"paper", "live"}:
        blockers = _realtime_input_blockers(expressions)
        if blockers:
            raise UnsupportedByAlphaPlan(
                f"{mode} factor plan cannot use historical adjustment inputs: "
                + "; ".join(blockers)
            )
    spec, specs = shared_factor_plan_spec(expressions, products, source_freq=source_freq,
                                           session_calendar=session_calendar)
    state = FactorPlanState(json.dumps(spec), len(products))
    history_requirement = warmup_requirements(spec)
    return AlphaIncrementalExecutor(
        expressions, products, spec["columns"], state, specs,
        len(spec["nodes"]), spec["boundaries"], event_line,
        spec["term_columns"], history_requirement,
    )
