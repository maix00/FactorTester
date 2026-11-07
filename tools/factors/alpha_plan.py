"""Emit the bridge plan JSON from the existing tools.factors expression API.

This is the compatibility path: factor-family code keeps using
``tools.factors`` while the same graph can be handed to the Rust bridge.
"""

from __future__ import annotations

import json
import pandas as pd
from alpha.factor import (
    POINTWISE_OPS, CompositeExpr as AlphaCompositeExpr,
    BarSinceExpr as AlphaBarSinceExpr,
    ConstExpr as AlphaConstExpr, ContinuousAdjustmentExpr,
    MatchBarDistanceExpr as AlphaMatchBarDistanceExpr, MatchValueRef,
    ShiftOp as AlphaShiftOp,
    WhereOp as AlphaWhereOp,
)

from typing import Any
from tools.data.types import DataColumn, DataColumnRef
from tools.factors.expr.core import semantic_structural_key

from tools.factors.adapters.bar_search import ScopeLengthDefault
from tools.factors.adapters.conditional import WhereOp as HostWhereOp
from tools.factors.adapters.composite import CompositeExprAdapter
from tools.factors.adapters.cross_sectional import CrossSectionalExprAdapter
from tools.factors.adapters.groupby_scope import GroupByScopeOp
from tools.factors.expr.leaf import (
    CategoryBoolRef, ColumnRef, ConstExpr,
)
from tools.factors.adapters.lookback_scope import BarCountScope, SessionScope, TradingDayScope
from tools.factors.adapters.rolling_windows import IntervalBarsExpr, WindowBarsExpr, _resolve_windows
from tools.factors.adapters.host_rolling_op import HostRollingOp
from tools.factors.adapters.shift import ShiftOp as HostShiftOp
from alpha.factor.term import (
    TermStructureExpr as AlphaTermStructureExpr,
    term_plan_fields,
)
from alpha.factor.core import RollingOp as AlphaRollingOp, RollingPairOp as AlphaRollingPairOp
from tools.factors.adapters.signal_align import SignalAlign

_BINARY = {"add", "sub", "mul", "div", "gt", "lt", "ge", "le", "eq", "ne"}
_UNARY = {"abs", "sign", "sqrt", "log", "tanh"}


def _match_predicate(expr, external=None) -> dict:
    if isinstance(expr, MatchValueRef):return {"op":expr.kind}
    if isinstance(expr, (ConstExpr, AlphaConstExpr)):
        import math
        value=float(expr.value)
        return {"op":"const","value":None if math.isnan(value) else value}
    if isinstance(expr, (HostWhereOp, AlphaWhereOp)):
        c,a,b=[_match_predicate(x,external) for x in expr.operands]
        return dict(op='where',condition=c,when_true=a,when_false=b)
    if isinstance(expr, (CompositeExprAdapter, AlphaCompositeExpr)) and expr.op in POINTWISE_OPS:
        args=[_match_predicate(x,external) for x in expr.operands]
        op={'bimax':'max','bimin':'min'}.get(expr.op,expr.op)
        if len(args)==1:return dict(op='unary',kind=op,a=args[0])
        result=args[0]
        for child in args[1:]:result=dict(op='binary',kind=op,a=result,b=child)
        return result
    if external is not None:return dict(op='input',index=external(expr))
    raise TypeError(f"unsupported match node {type(expr).__name__}")


def _bundle_adjustment_policy_matches(
    expected: dict[str, Any], source_ref: DataColumnRef,
) -> bool:
    actual = dict(source_ref.adjustment)
    expected = {
        str(key): None if value is None else str(value)
        for key, value in expected.items() if key != "reuse_source_data"
    }
    required = {
        "state", "method", "direction", "price_basis", "anchor",
        "ratio_numerator", "ratio_denominator", "provenance",
    }
    source_input_keys = {
        "ratio_numerator_source_ref", "ratio_denominator_source_ref",
    }
    return bool(
        actual.get("state") == "adjusted"
        and required.issubset(actual)
        and all(actual.get(key) == expected.get(key) for key in required - {"state"})
        and all(
            actual.get(key) == expected.get(key)
            for key in source_input_keys if expected.get(key) is not None
        )
    )


def _strip_runtime_plan_keys(value):
    """Remove Python-only cache keys from plans embedded in Rust metadata."""
    if isinstance(value, dict):
        return {
            key: _strip_runtime_plan_keys(item)
            for key, item in value.items()
            if key != "key_tuples"
        }
    if isinstance(value, list):
        return [_strip_runtime_plan_keys(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_strip_runtime_plan_keys(item) for item in value)
    return value


def alpha_plan_spec(
    expression: Any, *, source_freq=None, products=(), session_calendar=None,
    factor_mode: str | None = None, warmup_only: bool = False,
) -> dict[str, Any] | None:
    # Alpha owns operators and their canonical bridge serialization. Keep the
    # host serializer below only for source-calendar/window adapters that the
    # vendor plan does not yet represent.
    if not warmup_only and session_calendar is None:
        from alpha.factor.core import FactorExpr as AlphaFactorExpr
        from alpha.factor.spec import to_plan_spec
        from tools.factors.expr.core import _alpha_batch_plan_expression

        vendor_expression = _alpha_batch_plan_expression(expression)
        if isinstance(vendor_expression, AlphaFactorExpr):
            vendor_spec = to_plan_spec(
                [vendor_expression], products=products, factor_mode=factor_mode,
                source_freq=source_freq,
            )
            if vendor_spec is not None:
                return vendor_spec

    columns: list[str] = []
    column_refs: list[dict[str, Any] | None] = []
    column_reuse_policies: list[dict[str, Any] | None] = []
    column_streams: list[int] = []
    column_indices: dict[tuple[str, str, str], int] = {}
    adjustment_operators: list[dict[str, Any]] = []
    adjustment_streams: dict[str, int] = {}
    adjustment_input_plans: dict[tuple[str, str], dict[str, Any]] = {}
    boundaries: list[str] = []
    term_columns: list[str] = []
    nodes: list[dict[str, Any]] = []
    keys: list[str] = []
    key_tuples: list[tuple] = []
    memo: dict[tuple, int] = {}
    adjusted_columns = {
        DataColumn.OPEN_ADJUSTED, DataColumn.HIGH_ADJUSTED,
        DataColumn.LOW_ADJUSTED, DataColumn.CLOSE_ADJUSTED,
    }

    def stream_for_policy(policy: dict[str, Any]) -> tuple[str, int]:
        normalized = {
            str(name): None if value is None else str(value)
            for name, value in policy.items()
        }
        stream_key = json.dumps(
            normalized, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False,
        )
        existing_index = adjustment_streams.get(stream_key)
        if existing_index is not None:
            return stream_key, existing_index
        adjustment_operators.append(dict(policy))
        index = len(adjustment_operators) - 1
        adjustment_streams[stream_key] = index
        return stream_key, index

    def build(expr, stream_key: str = "") -> int | None:
        structural_key = semantic_structural_key(expr._structural_key())
        key = (structural_key, stream_key)
        if key in memo:
            return memo[key]
        if isinstance(expr, CategoryBoolRef) and products:
            node = {"kind": "product", "values": [
                1.0 if expr.category.is_in_category(expr.category_name, product) else 0.0
                for product in products
            ]}
        elif isinstance(expr, ContinuousAdjustmentExpr):
            if not isinstance(expr.operand, ColumnRef):
                return None
            policy = expr.operator.manifest()
            bundle_source = expr.bundle_adjusted_data
            bundle_ref = (
                bundle_source.column
                if isinstance(bundle_source, ColumnRef)
                and isinstance(bundle_source.column, DataColumnRef)
                else None
            )
            if (
                policy.get("reuse_source_data") is True
                and bundle_ref is not None
                and factor_mode == "precomputed"
                and _bundle_adjustment_policy_matches(policy, bundle_ref)
            ):
                result = build(bundle_source)
                if result is None or nodes[result].get("kind") != "column":
                    return None
                column_reuse_policies[nodes[result]["index"]] = policy
                memo[key] = result
                return result
            raw_ref = expr.operand.column
            if isinstance(raw_ref, DataColumnRef) and (
                dict(raw_ref.adjustment).get("state") == "adjusted"
            ):
                return None
            # Reuse is an operator permission.  It does not change Nautilus'
            # native mode when the operand is a raw Bar column.
            policy["reuse_source_data"] = False
            operator_stream_key, _operator_index = stream_for_policy(policy)
            for role in ("ratio_numerator", "ratio_denominator"):
                ratio_expression = getattr(expr, role)
                if ratio_expression is None or isinstance(ratio_expression, ColumnRef):
                    continue
                ratio_plan = alpha_plan_spec(
                    ratio_expression, source_freq=source_freq, products=products,
                    session_calendar=session_calendar, factor_mode=factor_mode,
                    warmup_only=warmup_only,
                )
                if ratio_plan is None:
                    return None
                definition = {
                    "operator": dict(policy), "role": role,
                    "selector": policy.get(role),
                    "plan": _strip_runtime_plan_keys(ratio_plan),
                }
                input_key = (operator_stream_key, role)
                previous = adjustment_input_plans.get(input_key)
                if previous is not None and previous != definition:
                    raise ValueError(
                        "continuous adjustment operator has conflicting ratio input plans"
                    )
                adjustment_input_plans[input_key] = definition
            result = build(expr.operand, operator_stream_key)
            if result is None:
                return None
            memo[key] = result
            return result
        elif isinstance(expr, ColumnRef) and expr.column in adjusted_columns:
            resolved = expr.resolve()
            if resolved is expr:
                return None
            result = build(resolved, stream_key)
            if result is None:
                return None
            memo[key] = result
            return result
        elif isinstance(expr, ColumnRef):
            if isinstance(expr.column, DataColumnRef):
                source_ref = expr.column
                name = source_ref.native_column or source_ref.source_column or source_ref.column_key
                source_identity = json.dumps(
                    source_ref.manifest(), sort_keys=True,
                    separators=(",", ":"), ensure_ascii=False,
                )
                reference = source_ref.manifest()
            else:
                name = expr.column.name
                source_identity = ""
                reference = None
            input_key = (name, stream_key, source_identity)
            if input_key not in column_indices:
                column_indices[input_key] = len(columns)
                columns.append(name)
                column_refs.append(reference)
                column_reuse_policies.append(None)
                column_streams.append(
                    adjustment_streams[stream_key] if stream_key else -1
                )
            node = {"kind": "column", "index": column_indices[input_key]}
        elif isinstance(expr, ConstExpr):
            import math
            value = float(expr.value)
            if math.isinf(value):
                return None
            node = {"kind": "const", "value": None if math.isnan(value) else value}
        elif isinstance(expr, AlphaTermStructureExpr):
            fields = term_plan_fields(expr)
            if fields is None:
                return None
            near, far, depth, column = fields
            if column not in term_columns:
                term_columns.append(column)
            node = {"kind": "term", "op": expr.op, "near_rank": near,
                    "far_rank": far, "depth": depth, "column": term_columns.index(column)}
        elif isinstance(expr, IntervalBarsExpr):
            node = {"kind": "bar_count", "start_ns": expr.start_ns, "end_ns": expr.end_ns}
        elif isinstance(expr, WindowBarsExpr):
            if source_freq is None or not isinstance(expr.window, ConstExpr):
                return None
            common, count, _ = _resolve_windows(expr.window.value, source_freq, products)
            if not common:
                return None
            node = {"kind": "const", "value": float(count)}
        elif isinstance(expr, AlphaRollingPairOp):
            window = expr.window.value if isinstance(expr.window, ConstExpr) else expr.window
            if isinstance(window, bool) or not isinstance(window, int) or window < 1:
                return None
            left = build(expr.left)
            right = build(expr.right)
            if left is None or right is None:
                return None
            node = {
                "kind": "rolling_pair", "left": left, "right": right,
                "window": int(window), "op": expr.op,
                "min_periods": expr.semantics.min_periods_for(expr.op),
                "propagate_nan": expr.semantics.nan_policy.value == "propagate",
            }
        elif isinstance(expr, AlphaRollingOp) and not isinstance(expr, HostRollingOp):
            window = expr.window.value if isinstance(expr.window, ConstExpr) else expr.window
            if isinstance(window, bool) or not isinstance(window, int) or window < 1:
                return None
            child = build(expr.data)
            if child is None:
                return None
            op, _, embedded_quantile = expr.op.removeprefix("rolling_").partition(":")
            node = {
                "kind": "rolling", "child": child, "window": int(window),
                "op": op,
                "min_periods": expr.semantics.min_periods_for(op),
                "propagate_nan": expr.semantics.nan_policy.value == "propagate",
            }
            if op == "quantile":
                try:
                    node["quantile"] = float(embedded_quantile)
                except (TypeError, ValueError):
                    return None
        elif isinstance(expr, HostRollingOp):
            if expr._n_data == 2:
                if expr.op not in {"rolling_corr", "rolling_cov"}:
                    return None
                if expr.trunc_start is not None or expr.trunc_end is not None:
                    return None
                left = build(expr.operands[expr._data_start])
                right = build(expr.operands[expr._data_start + 1])
                if left is None or right is None:
                    return None
                pair_op = expr.op.removeprefix("rolling_")
                window = expr.window
                window_value = window.value if isinstance(window, ConstExpr) else None
                if isinstance(window_value, int) and not isinstance(window_value, bool):
                    node = {
                        "kind": "rolling_pair", "left": left, "right": right,
                        "window": int(window_value), "op": pair_op,
                        "min_periods": expr._min_periods_value(int(window_value)),
                        "propagate_nan": expr.nan_policy.value == "propagate",
                    }
                elif source_freq is not None and (products or warmup_only) and (
                    isinstance(window, WindowBarsExpr)
                    or isinstance(window, ConstExpr)
                    and isinstance(window_value, (str, pd.Timedelta))
                ):
                    value = window.window.value if isinstance(window, WindowBarsExpr) else window_value
                    if ((warmup_only or session_calendar is not None)
                            and isinstance(value, (str, pd.Timedelta))
                            and pd.Timedelta(value) >= pd.Timedelta(days=1)):
                        duration = pd.Timedelta(value)
                        if duration % pd.Timedelta(days=1):
                            raise ValueError("session window must contain whole trading days")
                        lookback = int(duration / pd.Timedelta(days=1))
                        sessions = [
                            [int(item.start_ns), int(item.end_ns), int(item.bar_count)]
                            for item in session_calendar.sessions
                        ] if session_calendar is not None else []
                        if session_calendar is not None and (
                            not sessions or any(item[2] <= 0 for item in sessions)
                        ):
                            return None
                        node = {
                            "kind": "session_rolling_pair", "left": left, "right": right,
                            "lookback_sessions": lookback, "sessions": sessions,
                            "op": pair_op, "min_periods": expr._min_periods_value(1),
                            "propagate_nan": expr.nan_policy.value == "propagate",
                        }
                    else:
                        common, count, per_product = _resolve_windows(value, source_freq, products)
                        if common:
                            node = {
                                "kind": "rolling_pair", "left": left, "right": right,
                                "window": int(count), "op": pair_op,
                                "min_periods": expr._min_periods_value(int(count)),
                                "propagate_nan": expr.nan_policy.value == "propagate",
                            }
                        elif per_product:
                            node = {
                                "kind": "rolling_pair_dynamic", "left": left, "right": right,
                                "windows": [int(per_product[product]) for product in products],
                                "op": pair_op, "min_periods": expr._min_periods_value(2),
                                "propagate_nan": expr.nan_policy.value == "propagate",
                            }
                        else:
                            return None
                else:
                    return None
                memo[key] = len(nodes)
                keys.append(repr(key)); key_tuples.append(key); nodes.append(node)
                return memo[key]
            if expr._n_data != 1:
                return None
            child = build(expr.operands[expr._data_start])
            if child is None:
                return None
            window = expr.window
            if isinstance(window, ConstExpr) and isinstance(window.value, int):
                window_count = int(window.value)
            elif source_freq is not None and (products or warmup_only) and (
                isinstance(window, WindowBarsExpr) or isinstance(window, ConstExpr) and isinstance(window.value,(str,pd.Timedelta))
            ):
                value = window.window.value if isinstance(window,WindowBarsExpr) else window.value
                if (warmup_only or session_calendar is not None) and isinstance(value,(str,pd.Timedelta)) and pd.Timedelta(value)>=pd.Timedelta(days=1):
                    if not warmup_only and (expr.trunc_start is not None or expr.trunc_end is not None):
                        raise ValueError('session rolling does not support truncation')
                    duration=pd.Timedelta(value)
                    if duration % pd.Timedelta(days=1):raise ValueError("session window must contain whole trading days")
                    lookback=int(duration / pd.Timedelta(days=1))
                    sessions = [
                        [int(item.start_ns), int(item.end_ns), int(item.bar_count)]
                        for item in session_calendar.sessions
                    ] if session_calendar is not None else []
                    if session_calendar is not None and (
                        not sessions or any(item[2] <= 0 for item in sessions)
                    ):
                        return None
                    child = build(expr.operands[expr._data_start])
                    if child is None:
                        return None
                    op, _, q = expr.op.partition(":") if ":" in expr.op else (expr.op, "", "")
                    op = op.removeprefix("rolling_")
                    node = {
                        "kind": "session_rolling", "child": child,
                        "lookback_sessions": lookback, "sessions": sessions,
                        "op": op, "quantile": expr.quantile, "min_periods": expr._min_periods_value(1),
                        "propagate_nan": expr.nan_policy.value == "propagate",
                    }
                    memo[key] = len(nodes); keys.append(repr(key)); key_tuples.append(key); nodes.append(node)
                    return memo[key]
                common, window_count, per_product = _resolve_windows(value, source_freq, products)
                if not common:
                    if not per_product:
                        return None
                    windows = [int(per_product[product]) for product in products]
                    op, _, q = expr.op.partition(":") if ":" in expr.op else (expr.op, "", "")
                    op = op.removeprefix("rolling_")
                    node = {
                        "kind": "rolling_dynamic", "child": child, "windows": windows,
                        "op": op, "quantile": expr.quantile, "min_periods": 1,
                        "propagate_nan": expr.nan_policy.value == "propagate",
                    }
                    memo[key] = len(nodes); keys.append(repr(key)); key_tuples.append(key); nodes.append(node)
                    return memo[key]
            else:
                return None
            child = build(expr.operands[expr._data_start])
            if child is None:
                return None
            op, _, q = expr.op.partition(":") if ":" in expr.op else (expr.op, "", "")
            op = op.removeprefix("rolling_")
            trunc = []
            trunc_children = []
            for value in (expr.trunc_start, expr.trunc_end):
                if value is None:
                    trunc.append(-1); trunc_children.append(None)
                elif isinstance(value, ConstExpr) and isinstance(value.value, int):
                    trunc.append(int(value.value)); trunc_children.append(None)
                else:
                    child_index = build(value)
                    if child_index is None:
                        return None
                    trunc.append(-1); trunc_children.append(child_index)
            node = {
                "kind": "rolling", "child": child, "window": window_count,
                "op": op, "min_periods": expr._min_periods_value(window_count),
                "propagate_nan": expr.nan_policy.value == "propagate",
                "trunc_start": trunc[0], "trunc_end": trunc[1],
                "trunc_start_child": trunc_children[0], "trunc_end_child": trunc_children[1],
            }
            if op == "quantile":
                node["quantile"] = float(expr.quantile)
        elif isinstance(expr, GroupByScopeOp):
            if isinstance(expr.scope, (SessionScope, TradingDayScope)) and (
                session_calendar is None or isinstance(expr.scope, SessionScope)
            ):
                if expr.trunc_start is not None or expr.trunc_end is not None :
                    return None
                child = build(expr.operands[0])
                if child is None:
                    return None
                event = "trading_day_start" if isinstance(expr.scope, TradingDayScope) else "trading_session_start"
                boundary_key = ("event_boundary", event)
                if boundary_key not in memo:
                    if event not in boundaries:
                        boundaries.append(event)
                    memo[boundary_key] = len(nodes)
                    nodes.append({"kind": "boundary", "index": boundaries.index(event)})
                    keys.append(repr(boundary_key)); key_tuples.append(boundary_key)
                node = {
                    "kind": "session_reset", "child": child, "boundary": memo[boundary_key],
                    "op": expr.op, "min_periods": expr.min_periods or 1,
                    "propagate_nan": expr.nan_policy.value == "propagate",
                }
            elif isinstance(expr.scope, TradingDayScope) and session_calendar is not None:
                sessions = [[int(item.start_ns), int(item.end_ns), int(item.bar_count)]
                            for item in session_calendar.sessions]
                if not sessions or any(item[2] <= 0 for item in sessions):
                    return None
                child = build(expr.operands[0])
                if child is None :
                    return None
                node = {
                    "kind": "session_rolling", "child": child, "lookback_sessions": 1,
                    "sessions": sessions, "op": expr.op,
                    "min_periods": expr.min_periods or 1,
                    "propagate_nan": expr.nan_policy.value == "propagate",
                }
            elif not isinstance(expr.scope, BarCountScope):
                return None
            else:
                child = build(expr.operands[0])
                if child is None:
                    return None
                node = {
                    "kind": "scope", "child": child, "count": int(expr.scope.resolved_count()),
                    "op": expr.op, "min_periods": expr.min_periods or 1,
                    "propagate_nan": expr.nan_policy.value == "propagate",
                }
            if expr.op=='quantile':
                q=expr.quantile_value
                if not isinstance(q,ConstExpr):raise TypeError('scope quantile must resolve to a scalar')
                node['quantile']=float(q.value)
        elif isinstance(expr, SignalAlign):
            if expr.daily_basepoint is not None:
                return None
            if str(expr.signal_freq).lower() in {"1d", "1day", "daily"}:
                return None
            if not isinstance(expr.basepoint, str) or expr.basepoint not in {"last", "first"}:
                return None
            child = build(expr.operands[0])
            if child is None:
                return None
            if source_freq is None:
                return None
            signal_ns = int(pd.Timedelta(str(expr.signal_freq)).value)
            source_ns = int(pd.Timedelta(source_freq.value).value)
            if source_ns <= 0 or signal_ns <= 0 or signal_ns % source_ns:
                return None
            node = {
                "kind": "signal", "child": child,
                "signal_ns": signal_ns, "observed_period": signal_ns // source_ns,
                "basepoint": expr.basepoint, "include_current": True,
                "partial": "drop", "scope_anchor": "start", "sessions": [],
                "gap_ns": (
                    int(pd.Timedelta(expr.end_session_gap).value)
                    if expr.end_session_skip and expr.end_session_gap is not None else None
                ),
            }
        elif isinstance(expr, CrossSectionalExprAdapter):
            if len(expr.operands) not in {1, 2}:
                return None
            child = build(expr.operands[0])
            if child is None:
                return None
            mask = build(expr.operands[1]) if len(expr.operands) == 2 else None
            if len(expr.operands) == 2 and mask is None:
                return None
            op = expr.op.removeprefix("cs_")
            groups = []
            group_ops = {
                "group_rank": "rank",
                "group_zscore": "zscore",
                "group_demean": "demean",
            }
            if op in group_ops:
                if expr.category is None:
                    return None
                op = group_ops[op]
                for label in expr.category.categories:
                    group_key = (
                        "static_category_group",
                        expr.category.alias,
                        getattr(expr.category, "_definition_key", None),
                        label,
                    )
                    group = memo.get(group_key)
                    if group is None:
                        group = len(nodes)
                        memo[group_key] = group
                        keys.append(repr(group_key))
                        key_tuples.append(group_key)
                        nodes.append({
                            "kind": "product",
                            "values": [
                                1.0 if expr.category.is_in_category(label, product) else 0.0
                                for product in products
                            ],
                        })
                    groups.append(group)
            if op not in {
                "rank", "rank_masked", "ordinal_rank_asc", "ordinal_rank_desc",
                "zscore", "demean",
            }:
                return None
            node = {
                "kind": "cross", "child": child, "mask": mask,
                "tie_order": sorted(
                    range(len(products)), key=lambda index: str(products[index]),
                ),
                "groups": groups,
                "op": op,
            }
        elif isinstance(expr, (CompositeExprAdapter, AlphaCompositeExpr)):
            children = [build(item) for item in expr.operands]
            if any(child is None for child in children):
                return None
            if expr.op == "neg":
                node = {"kind": "neg", "child": children[0]}
            elif expr.op in _UNARY:
                node = {"kind": "unary", "op": expr.op, "child": children[0]}
            elif expr.op in _BINARY:
                node = {"kind": "binary", "op": expr.op, "left": children[0], "right": children[1]}
            else:
                return None
        elif isinstance(expr, (HostShiftOp, AlphaShiftOp)):
            periods = expr.periods
            if not isinstance(periods, ConstExpr):
                return None
            child = build(expr.operand)
            if child is None:
                return None
            node = {"kind": "shift", "child": child, "periods": int(periods.value)}
        elif isinstance(expr, (HostWhereOp, AlphaWhereOp)):
            children = [build(item) for item in expr.operands]
            if any(child is None for child in children):
                return None
            node = {"kind": "where", "condition": children[0],
                    "when_true": children[1], "when_false": children[2]}
        elif isinstance(expr,(AlphaBarSinceExpr,AlphaMatchBarDistanceExpr)):
            is_match=isinstance(expr,AlphaMatchBarDistanceExpr)
            child=build(expr.value if is_match else expr.condition)
            if child is None:return None
            dependencies=[]
            def external(value):
                index=build(value)
                if index is None:raise TypeError('match dependency cannot compile to Rust')
                if index not in dependencies:dependencies.append(index)
                return dependencies.index(index)
            predicate=_match_predicate(expr.condition,external) if is_match else None
            partition = None
            lookback = (
                BarCountScope(expr.lookback).resolved_count(
                    source_freq=source_freq, products=products,
                )
                if expr.lookback is not None else None
            )
            if isinstance(expr.scope, BarCountScope):
                scope_value = (
                    expr.scope.count.value
                    if isinstance(expr.scope.count, ConstExpr) else None
                )
                scoped_count = expr.scope.resolved_count(
                    source_freq=source_freq, products=products,
                )
                if isinstance(scope_value, (str, pd.Timedelta)):
                    # A duration constrains elapsed history without resetting
                    # the search clock at fixed source-Bar ordinals.
                    lookback = scoped_count if lookback is None else min(lookback, scoped_count)
                else:
                    partition = scoped_count
            boundary=None
            if isinstance(expr.scope,TradingDayScope):
                event='trading_day_start';boundary_key=('event_boundary',event)
                if boundary_key not in memo:
                    if event not in boundaries:boundaries.append(event)
                    memo[boundary_key]=len(nodes);nodes.append(dict(kind='boundary',index=boundaries.index(event)))
                    keys.append(repr(boundary_key));key_tuples.append(boundary_key)
                boundary=memo[boundary_key]
            default=expr.operands[-1];dynamic=isinstance(default,ScopeLengthDefault)
            import math
            value=0.0 if dynamic else float(default.value)
            node=dict(kind='search',child=child,dependencies=dependencies,boundary=boundary,predicate=predicate,
                partition=partition,lookback=lookback,gap_ns=int(pd.Timedelta(expr.scope.gap).value) if isinstance(expr.scope,SessionScope) else None,
                nearest=expr.select=='nearest',default_scope=dynamic,default=None if math.isnan(value) else value,
                include_current=getattr(expr,'include_current',False),propagate_nan=expr.nan_policy.value=='propagate')
        else:
            return None
        memo[key] = len(nodes)
        keys.append(repr(key))
        key_tuples.append(key)
        nodes.append(node)
        return len(nodes) - 1

    output = build(expression)
    if output is None:
        return None
    return {"columns": columns, "column_refs": column_refs,
            "column_reuse_policies": column_reuse_policies,
            "column_streams": column_streams,
            "boundaries": boundaries, "term_columns": term_columns,
            "adjustment_operators": adjustment_operators,
            "adjustment_input_plans": list(adjustment_input_plans.values()),
            "keys": keys, "key_tuples": key_tuples,
            "nodes": nodes, "outputs": [output]}


def factor_alpha_plan_spec(factor: Any) -> dict[str, Any] | None:
    expression = getattr(factor, "_func_expr", None) or getattr(factor, "_expr", None)
    if expression is None:
        return None
    return alpha_plan_spec(expression)
