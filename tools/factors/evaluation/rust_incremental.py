"""Compatibility facade from tools.factors expressions to the Rust plan kernel."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from tools.factors.alpha_plan import alpha_plan_spec
from .incremental import UnsupportedStreamingFactor
from alpha.factor.adjustment import ContinuousAdjustmentExpr


class UnsupportedByRustPlan(UnsupportedStreamingFactor):
    pass


def _contains_alpha_source_adapter(expression: Any) -> bool:
    seen: set[int] = set()
    pending = [expression]
    while pending:
        node = pending.pop()
        identity = id(node)
        if identity in seen:
            continue
        seen.add(identity)
        if getattr(node, "_alpha_source_adapter", False):
            return True
        pending.extend(getattr(node, "_operands", ()))
    return False


def _realtime_input_blockers(expressions: Mapping[str, Any]) -> tuple[str, ...]:
    from tools.data.types import DataColumn, DataColumnRef
    from tools.factors.expr.leaf import ColumnRef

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
        raise UnsupportedByRustPlan("empty factor set")
    specs = []
    for alias, expression in expressions.items():
        from tools.factors.adapters.cross_sectional import CrossSectionalExprAdapter
        from tools.factors.expr.leaf import ConstExpr

        seen = set()

        def validate_supported_inputs(node):
            if id(node) in seen:
                return
            seen.add(id(node))
            if isinstance(node, ConstExpr) and isinstance(
                node.value, (list, tuple, dict, np.ndarray, pd.Series, pd.DataFrame),
            ):
                raise UnsupportedByRustPlan("streaming constants must be scalar")
            if isinstance(node, CrossSectionalExprAdapter) and node.op in {"cs_corr", "cs_spearman"}:
                raise UnsupportedByRustPlan(
                    "cross-sectional correlation requires product-level live signal values"
                )
            for child in getattr(node, "_operands", ()):
                validate_supported_inputs(child)

        validate_supported_inputs(expression)
        from alpha.factor.core import FactorExpr as AlphaFactorExpr
        spec = None
        if (
            isinstance(expression, AlphaFactorExpr)
            and not _contains_alpha_source_adapter(expression)
        ):
            # Alpha owns factor operators and their Rust plan serialization.
            # This layer only combines their typed plans with TradeResearch's
            # source identities and the shared Nautilus input streams.
            from alpha.factor.spec import to_plan_spec
            spec = to_plan_spec(
                [expression], products=products, factor_mode=factor_mode,
                source_freq=source_freq,
            )
        if spec is None:
            # Some host adapters already inherit Alpha's node contract while
            # carrying source-owned windows or scopes that still need the
            # bridge's richer Rust serialization. Keep them executable until
            # their Alpha serializers cover the same semantics.
            spec = alpha_plan_spec(
                expression, source_freq=source_freq, products=products,
                session_calendar=session_calendar,
                factor_mode=factor_mode,
            )
        if spec is None:
            if type(expression).__name__ == "SignalAlign" and str(expression.signal_freq).lower() in {"1d", "1day", "daily"}:
                raise UnsupportedByRustPlan("daily SignalAlign requires a session-calendar close compiler")
            raise UnsupportedByRustPlan(f"{alias} is not representable by the Rust plan")
        specs.append(spec)

    columns: list[str] = []
    column_refs: list[dict[str, Any] | None] = []
    column_reuse_policies: list[dict[str, Any] | None] = []
    column_streams: list[int] = []
    column_indices: dict[tuple[str, int, str], int] = {}
    adjustment_operators: list[dict[str, Any]] = []
    adjustment_input_plans: dict[tuple[str, str], dict[str, Any]] = {}
    boundaries: list[str] = []
    term_columns: list[str] = []
    nodes: list[dict[str, Any]] = []
    keys: list[str] = []
    outputs: list[int] = []
    by_key: dict[str, int] = {}
    for spec in specs:
        for item in spec.get("adjustment_input_plans", ()):
            key = (
                json.dumps(
                    item.get("operator"), sort_keys=True, separators=(",", ":"),
                    ensure_ascii=False,
                ),
                str(item.get("role") or ""),
            )
            previous = adjustment_input_plans.get(key)
            if previous is not None and previous != item:
                raise UnsupportedByRustPlan(
                    "shared adjustment operator has conflicting ratio input plans"
                )
            adjustment_input_plans[key] = item
        local_stream_to_global: dict[int, int] = {}
        for policy in spec.get("adjustment_operators", ()):
            if policy not in adjustment_operators:
                adjustment_operators.append(policy)
            local_stream_to_global[len(local_stream_to_global)] = adjustment_operators.index(policy)
        local_columns = list(spec["columns"])
        local_column_refs = list(spec.get("column_refs", [None] * len(local_columns)))
        if len(local_column_refs) != len(local_columns):
            raise UnsupportedByRustPlan("factor input column reference map is malformed")
        local_reuse_policies = list(
            spec.get("column_reuse_policies", [None] * len(local_columns))
        )
        if len(local_reuse_policies) != len(local_columns):
            raise UnsupportedByRustPlan("factor input source reuse map is malformed")
        local_column_streams = list(spec.get("column_streams", [-1] * len(local_columns)))
        if len(local_column_streams) != len(local_columns):
            raise UnsupportedByRustPlan("factor input column stream map is malformed")
        local_keys = spec.get(
            "key_tuples", spec.get("keys", [""] * len(spec["nodes"]))
        )
        local_to_global: dict[int, int] = {}
        for local_index, node in enumerate(spec["nodes"]):
            key = local_keys[local_index]
            if key and key in by_key:
                local_to_global[local_index] = by_key[key]
                continue
            node = dict(node)
            for field in ("child", "left", "right", "condition", "when_true", "when_false", "boundary", "trunc_start_child", "trunc_end_child"):
                if field in node and node[field] is not None:
                    node[field] = local_to_global[node[field]]
            if "dependencies" in node:node["dependencies"]=[local_to_global[child] for child in node["dependencies"]]
            if node.get("kind") == "column":
                name = local_columns[node["index"]]
                reference = local_column_refs[node["index"]]
                reuse_policy = local_reuse_policies[node["index"]]
                local_stream = local_column_streams[node["index"]]
                stream = -1 if local_stream < 0 else local_stream_to_global[local_stream]
                source_identity = json.dumps(
                    reference, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=False,
                ) if reference is not None else ""
                input_key = (name, stream, source_identity)
                if input_key not in column_indices:
                    column_indices[input_key] = len(columns)
                    columns.append(name)
                    column_refs.append(reference)
                    column_reuse_policies.append(reuse_policy)
                    column_streams.append(stream)
                elif reuse_policy is not None:
                    existing = column_reuse_policies[column_indices[input_key]]
                    if existing is not None and existing != reuse_policy:
                        raise UnsupportedByRustPlan(
                            "one source column was frozen with conflicting reuse policies"
                        )
                    column_reuse_policies[column_indices[input_key]] = reuse_policy
                node["index"] = column_indices[input_key]
            elif node.get("kind") == "boundary":
                name = spec["boundaries"][node["index"]]
                if name not in boundaries:
                    boundaries.append(name)
                node["index"] = boundaries.index(name)
            elif node.get("kind") == "term":
                name = spec["term_columns"][node["column"]]
                if name not in term_columns:
                    term_columns.append(name)
                node["column"] = term_columns.index(name)
            local_to_global[local_index] = len(nodes)
            if key:
                by_key[key] = len(nodes)
            keys.append(repr(key) if not isinstance(key, str) else key)
            nodes.append(node)
        outputs.append(local_to_global[spec["outputs"][0]])
    return {"columns": columns, "column_refs": column_refs,
            "column_reuse_policies": column_reuse_policies,
            "column_streams": column_streams,
            "keys": keys, "nodes": nodes, "outputs": outputs,
            "boundaries": boundaries, "term_columns": term_columns,
            "adjustment_operators": adjustment_operators,
            "adjustment_input_plans": list(adjustment_input_plans.values())}, specs


def compile_rust_incremental(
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
            raise UnsupportedByRustPlan(
                f"{mode} factor plan cannot use historical adjustment inputs: "
                + "; ".join(blockers)
            )
    spec, specs = shared_factor_plan_spec(expressions, products, source_freq=source_freq,
                                           session_calendar=session_calendar)
    state = FactorPlanState(json.dumps(spec), len(products))
    return RustIncrementalExecutor(expressions, products, spec["columns"], state, specs,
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
    from tools.factors.adapters.rolling_windows import _resolve_windows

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


class RustIncrementalExecutor:
    """Same surface as MultiStreamingIncrementalExecutor, Rust arithmetic."""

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
