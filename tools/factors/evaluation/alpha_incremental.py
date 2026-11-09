"""Bind TradeResearch inputs to Alpha's shared incremental factor plan."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from .incremental import UnsupportedStreamingFactor
from alpha.factor.operators.adjustment import ContinuousAdjustmentExpr
from alpha.factor.compiler.plan_spec import PlanSpecMergeError, merge_plan_specs


class UnsupportedByAlphaPlan(UnsupportedStreamingFactor):
    pass


def _realtime_input_blockers(expressions: Mapping[str, Any]) -> tuple[str, ...]:
    from tools.data.types import DataColumn, DataColumnRef
    from tools.factors.host.refs import ColumnRef

    adjusted_native = {
        DataColumn.OPEN_ADJUSTED, DataColumn.HIGH_ADJUSTED,
        DataColumn.LOW_ADJUSTED, DataColumn.CLOSE_ADJUSTED,
        DataColumn.ADJUSTMENT_MUL, DataColumn.ADJUSTMENT_ADD,
    }
    blockers = []
    seen = set()

    def visit(node):
        identity = id(node)
        if identity in seen:
            return
        seen.add(identity)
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
        for operand in getattr(node, "_operands", ()):
            visit(operand)

    for expression in expressions.values():
        visit(expression)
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
        from tools.factors.host.cross_sectional import CrossSectionalExprAdapter
        from tools.factors.host.refs import ConstExpr

        seen = set()

        def validate_supported_inputs(node):
            if id(node) in seen:
                return
            seen.add(id(node))
            if isinstance(node, ConstExpr) and isinstance(
                node.value, (list, tuple, dict, np.ndarray, pd.Series, pd.DataFrame),
            ):
                raise UnsupportedByAlphaPlan("streaming constants must be scalar")
            if isinstance(node, CrossSectionalExprAdapter) and node.op in {"cs_corr", "cs_spearman"}:
                raise UnsupportedByAlphaPlan(
                    "cross-sectional correlation requires product-level live signal values"
                )
            for child in getattr(node, "_operands", ()):
                validate_supported_inputs(child)

        validate_supported_inputs(expression)
        from tools.factors.evaluation.alpha_plan_spec import alpha_plan_spec

        # Alpha owns factor operators and plan serialization. This adapter
        # lowers host scope wrappers and binds the source context; this module
        # then merges Alpha's typed specs with shared Nautilus input streams.
        spec = alpha_plan_spec(
            expression, products=products, source_freq=source_freq,
            session_calendar=session_calendar, factor_mode=factor_mode,
        )
        if spec is None:
            if type(expression).__name__ == "SignalAlign" and str(expression.signal_freq).lower() in {"1d", "1day", "daily"}:
                raise UnsupportedByAlphaPlan("daily SignalAlign requires a session-calendar close compiler")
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
    return AlphaIncrementalExecutor(expressions, products, spec["columns"], state, specs,
                                   len(spec["nodes"]), spec["boundaries"], event_line,
                                   spec["term_columns"],
                                   _lookback_contract(
                                       expressions, source_freq=source_freq,
                                       products=products,
                                   ))


class _NodePlan:
    def __init__(self, keys):
        self.node_keys = tuple(keys)


class _PlanView:
    def __init__(self, specs, lookback_contract):
        self.plans = tuple(_NodePlan(spec.get("key_tuples", [])) for spec in specs)
        self.lookback_contract = lookback_contract


def _lookback_contract(expressions, *, source_freq, products):
    from tools.data.types import DataFreq
    from tools.factors.lookback import LookbackContract, infer_lookback_contract
    from tools.factors.host.rolling.windows import _resolve_windows

    frequency = None if source_freq is None else DataFreq(source_freq)

    def resolve_window(value):
        if hasattr(value, "value") and not isinstance(value, (str, pd.Timedelta)):
            value = value.value
        if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
            return int(value)
        if isinstance(value, (str, pd.Timedelta)) and frequency is not None:
            common, count, _ = _resolve_windows(value, frequency, products)
            return int(count) if common else None
        return None

    contracts = [
        infer_lookback_contract(
            expression,
            resolve_window=resolve_window,
            zero=0,
            add=lambda left, right: left + right,
        )
        for expression in expressions.values()
    ]
    known = [item for item in contracts if item.warmup is not None]
    windows = [item.max_window for item in contracts if item.max_window is not None]
    unknown = any(item.unknown for item in contracts)
    return LookbackContract(
        warmup=None if unknown else max((item.warmup for item in known), default=0),
        max_window=max(windows) if windows else None,
        serial_depth=max((item.serial_depth for item in contracts), default=0),
        node_count=sum(item.node_count for item in contracts),
        unknown=unknown,
    )


class AlphaIncrementalExecutor:
    """Streaming surface backed by Alpha's incremental Rust execution state."""

    uses_rust = True

    def __init__(self, expressions, products, columns, state, specs, node_count, boundaries=(), event_line=None, term_columns=(), lookback_contract=None) -> None:
        self._aliases = tuple(expressions)
        self._products = tuple(products)
        self._columns = tuple(columns)
        self._state = state
        self._plan = _PlanView(specs, lookback_contract)
        self.node_count = node_count
        self._latest: dict[str, dict[Any, float]] = {}
        self._boundaries = tuple(boundaries)
        self._event_line = event_line
        self._event_occurrences = {}
        self._flat = np.zeros(len(products) * max(1, len(columns)), dtype=float)
        self._flags = np.zeros(len(boundaries) * len(products), dtype=np.uint8)
        self._trading_day = None
        self._term_columns = tuple(term_columns)

    def _field(self, fields, name: str) -> float:
        if name in fields:
            return float(fields[name])
        for key, value in fields.items():
            if getattr(key, "name", key) == name:
                return float(value)
        raise ValueError(f"market slice is missing field {name!r}")

    def on_bar(self, timestamp, fields_by_product, term_curves_by_product=None,
               trading_day=None, boundary_flags=None) -> None:
        if set(self._products) - set(fields_by_product):
            raise ValueError("market slice is missing streaming products")
        for product_index, product in enumerate(self._products):
            for column_index, column in enumerate(self._columns):
                self._flat[product_index * len(self._columns) + column_index] = self._field(fields_by_product[product], column)
        for channel, event in enumerate(self._boundaries):
            if boundary_flags is not None and event in boundary_flags:
                flag = boundary_flags[event]
            elif self._event_line is not None:
                from tools.factors.events import EventId
                occurrence = self._event_line.latest(EventId(event))
                if occurrence is None:
                    raise ValueError(f"missing authoritative boundary event {event}")
                flag = occurrence != self._event_occurrences.get(event)
                self._event_occurrences[event] = occurrence
            elif event == "trading_day_start" and trading_day is not None:
                flag = trading_day != self._trading_day
            else:
                raise ValueError(f"missing authoritative boundary event {event}")
            offset = channel * len(self._products)
            if isinstance(flag, Mapping):
                self._flags[offset:offset + len(self._products)] = [bool(flag[product]) for product in self._products]
            else:
                self._flags[offset:offset + len(self._products)].fill(bool(flag))
        stamp = pd.Timestamp(timestamp).value
        curves = []
        if self._term_columns:
            from tools.factors.evaluation.term_curve import normalize_term_curve
            from tools.products.AdjustableTermStructure import TERM_DAYS_TO_MATURITY_COL
            if term_curves_by_product is None or any(product not in term_curves_by_product for product in self._products):
                raise KeyError("TERM_STRUCTURE snapshot is missing curve")
            frames = [normalize_term_curve(term_curves_by_product[product]) for product in self._products]
            for column in self._term_columns:
                for frame in frames:
                    if frame.empty:
                        curves.append([])
                    else:
                        days = frame[TERM_DAYS_TO_MATURITY_COL].to_numpy(dtype=float, copy=False)
                        prices = frame[column].to_numpy(dtype=float, copy=False)
                        curves.append(list(zip(days, prices)))
        raw = np.asarray(self._state.update_context(stamp, self._flat, self._flags, curves)
                         if self._boundaries or self._term_columns else self._state.update_at(stamp, self._flat), dtype=float)
        self._trading_day = trading_day
        matrix = raw.reshape(len(self._aliases), len(self._products))
        self._latest = {
            alias: dict(zip(self._products, matrix[index], strict=True))
            for index, alias in enumerate(self._aliases)
        }

    def on_signal(self, timestamp) -> dict[str, dict[Any, float]]:
        return {alias: dict(values) for alias, values in self._latest.items()}
