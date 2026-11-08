"""Lower TradeResearch expression adapters into Alpha-native plans."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from tools.data.types import DataFreq
from tools.factors.expr.core import EvaluateContext, FactorExpr


def _alpha_batch_plan_context(ctx: EvaluateContext, expressions=()):
    """Expose the host inputs through Alpha's small batch-context protocol."""
    from types import SimpleNamespace
    from tools.factors.evaluation.alpha_context import alpha_batch_inputs

    preloaded, timeline, term_curves = alpha_batch_inputs(ctx, expressions)
    return SimpleNamespace(
        products=tuple(ctx.products),
        freq=ctx.freq,
        source=ctx.source,
        execution_mode=ctx.execution_mode,
        preloaded=preloaded,
        cache=ctx.cache if ctx.cache is not None else {},
        categories=None,
        trading_days=(getattr(timeline, "trading_days", None) if timeline is not None else None),
        timeline=timeline,
        start_dt=ctx.start_dt,
        end_dt=ctx.end_dt,
        warmup_window=ctx.warmup_window,
        run_result=ctx.run_result,
        shared_cache_keys=ctx.shared_cache_keys,
        term_curves=term_curves,
    )


def _alpha_batch_plan_eligible(expression: "FactorExpr") -> bool:
    """Keep duration/truncated windows, scoped aggregation and adjustments adapted."""
    from alpha.factor.core import (
        ColumnRef as AlphaColumnRef,
        CompositeExpr as AlphaCompositeExpr,
        ConstExpr as AlphaConstExpr,
        RollingOp as AlphaRollingOp,
        RollingPairOp as AlphaRollingPairOp,
        ShiftOp as AlphaShiftOp,
        WhereOp as AlphaWhereOp,
    )
    from alpha.factor import (
        BarSinceExpr as AlphaBarSinceExpr,
        CategoryBoolRef as AlphaCategoryBoolRef,
        CrossSectionalExpr as AlphaCrossSectionalExpr,
        MatchBarDistanceExpr as AlphaMatchBarDistanceExpr,
        SignalAlign as AlphaSignalAlign,
    )
    from alpha.factor.scope import GroupByScopeOp as AlphaGroupByScopeOp
    from alpha.factor.adjustment import ContinuousAdjustmentExpr
    from alpha.factor.plan import RollingDynamicOp as AlphaRollingDynamicOp
    from alpha.factor.plan import SessionRollingOp as AlphaSessionRollingOp
    from alpha.factor.plan import ProductShiftOp as AlphaProductShiftOp
    from alpha.factor.plan import RollingTruncateOp as AlphaRollingTruncateOp
    from alpha.factor.plan import ProductValueOp as AlphaProductValueOp
    from alpha.factor.plan import IntervalBarsOp as AlphaIntervalBarsOp
    from alpha.factor.term import TermStructureExpr as AlphaTermStructureExpr
    from alpha.factor.match import MatchValueRef as AlphaMatchValueRef
    from tools.factors.adapters.groupby_scope import GroupByScopeOp as HostGroupByScopeOp
    from tools.factors.adapters.host_rolling_op import HostRollingOp
    from tools.factors.adapters.rolling_windows import (
        IntervalBarsExpr as HostIntervalBarsExpr,
        WindowBarsExpr as HostWindowBarsExpr,
    )
    from tools.factors.expr.leaf import ConstExpr as HostConstExpr

    supported = (
        AlphaColumnRef, AlphaConstExpr, AlphaCompositeExpr, AlphaShiftOp,
        AlphaWhereOp, AlphaRollingOp, AlphaRollingPairOp,
        AlphaRollingDynamicOp, AlphaSessionRollingOp, AlphaProductShiftOp,
        AlphaRollingTruncateOp, AlphaProductValueOp, AlphaIntervalBarsOp,
        AlphaGroupByScopeOp,
        AlphaCrossSectionalExpr, AlphaSignalAlign, AlphaBarSinceExpr,
        AlphaMatchBarDistanceExpr, AlphaCategoryBoolRef,
        AlphaTermStructureExpr, AlphaMatchValueRef,
        HostIntervalBarsExpr, HostWindowBarsExpr,
    )
    seen: set[int] = set()

    def visit(node: Any) -> bool:
        identity = id(node)
        if identity in seen:
            return True
        seen.add(identity)
        if getattr(node, "_alpha_dynamic_default", False):
            return True
        if isinstance(node, HostRollingOp):
            window = node.window
            if isinstance(window, HostConstExpr):
                window = window.value
            minimum = node.min_periods
            if isinstance(minimum, HostConstExpr):
                minimum = minimum.value
            rolling_op = node.op.removeprefix("rolling_")
            expected_data = 2 if rolling_op in {"corr", "cov"} else 1
            numeric_window = (
                isinstance(window, (int, np.integer))
                or isinstance(window, str)
                and window.strip().lstrip("-").isdigit()
            )
            if (
                isinstance(window, bool)
                or not numeric_window
                or int(window) <= 0
                or node._n_data != expected_data
                or node.trunc_start is not None
                or node.trunc_end is not None
                or (minimum is not None and (
                    isinstance(minimum, bool)
                    or not isinstance(minimum, (int, np.integer))
                ))
            ):
                return False
            if rolling_op == "quantile":
                try:
                    quantile = float(node.quantile)
                except (AttributeError, TypeError, ValueError):
                    return False
                if not np.isfinite(quantile) or not 0.0 <= quantile <= 1.0:
                    return False
        if (
            not isinstance(node, supported)
            or isinstance(node, (
                HostGroupByScopeOp, ContinuousAdjustmentExpr,
            ))
        ):
            return False
        children = getattr(node, "_operands", ())
        return all(visit(child) for child in children)

    return visit(expression)


def _alpha_batch_plan_expression(
    expression: "FactorExpr", ctx: EvaluateContext | None = None, *,
    preserve_adjustments: bool = False,
) -> "FactorExpr | None":
    """Lower fixed host scope wrappers throughout an Alpha-compatible graph."""
    from alpha.factor.core import FactorExpr as AlphaFactorExpr
    from alpha.factor.category import CategoryBoolRef as AlphaCategoryBoolRef
    from alpha.factor.core import (
        ConstExpr as AlphaConstExpr, RollingOp as AlphaRollingOp,
        RollingPairOp as AlphaRollingPairOp,
        ShiftOp as AlphaShiftOp,
    )
    from alpha.factor.plan import RollingDynamicOp as AlphaRollingDynamicOp
    from alpha.factor.plan import SessionRollingOp as AlphaSessionRollingOp
    from alpha.factor.plan import ProductShiftOp as AlphaProductShiftOp
    from alpha.factor.plan import RollingTruncateOp as AlphaRollingTruncateOp
    from alpha.factor.plan import ProductValueOp as AlphaProductValueOp
    from alpha.factor.plan import IntervalBarsOp as AlphaIntervalBarsOp
    from alpha.factor.semantics import WindowSemantics
    from alpha.factor.adjustment import ContinuousAdjustmentExpr
    from tools.factors.adapters.groupby_scope import GroupByScopeOp as HostGroupByScopeOp
    from tools.factors.adapters.host_rolling_op import HostRollingOp
    from tools.factors.adapters.rolling_windows import (
        IntervalBarsExpr, WindowBarsExpr, _resolve_windows,
    )
    from tools.factors.adapters.shift import ShiftOp as HostShiftOp
    from tools.factors.expr.leaf import CategoryBoolRef as HostCategoryBoolRef
    from alpha.factor.scope import (
        BarCountScope as AlphaBarCountScope,
        GroupByScopeExpr as AlphaGroupByScopeExpr,
        GroupByScopeOp as AlphaGroupByScopeOp,
    )
    from alpha.factor.scopes import (
        EventBoundaryScope as AlphaEventBoundaryScope,
        TradingDayScope as AlphaTradingDayScope,
    )
    from tools.factors.adapters.lookback_scope import (
        BarCountScope, SessionScope as HostSessionScope, TradingDayScope,
    )
    from tools.factors.expr.leaf import ConstExpr

    memo: dict[int, AlphaFactorExpr | None] = {}

    def lower_value(value: Any) -> Any:
        if isinstance(value, AlphaFactorExpr):
            return lower(value)
        if isinstance(value, tuple):
            mapped = tuple(lower_value(item) for item in value)
            return value if all(a is b for a, b in zip(value, mapped, strict=True)) else mapped
        if isinstance(value, list):
            mapped = [lower_value(item) for item in value]
            return value if all(a is b for a, b in zip(value, mapped, strict=True)) else mapped
        return value

    def resolved_window(node: Any) -> int | None:
        value = node.window
        if isinstance(value, WindowBarsExpr):
            value = value.window
        if isinstance(value, ConstExpr):
            value = value.value
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, np.integer)):
            return int(value) if value > 0 else None
        if ctx is None:
            return None
        # Preserve the public error for a numeric bar count without a
        # resolved data frequency; it must not silently fall through to the
        # removed matrix evaluator.
        if isinstance(value, str) and value.strip().lstrip("-").isdigit() and ctx.freq is None:
            _resolve_windows(value, ctx.freq, ctx.products)
        try:
            DataFreq(value)
        except (TypeError, ValueError):
            pass
        try:
            common, count, _ = _resolve_windows(value, ctx.freq, ctx.products)
        except (AttributeError, TypeError, ValueError):
            return None
        return int(count) if common and count > 0 else None

    def product_windows(node: Any) -> tuple[int, ...] | None:
        if ctx is None:
            return None
        value = node.window
        if isinstance(value, WindowBarsExpr):
            value = value.window
        if isinstance(value, ConstExpr):
            value = value.value
        try:
            DataFreq(value)
            common, _, counts = _resolve_windows(value, ctx.freq, ctx.products)
        except (AttributeError, TypeError, ValueError):
            return None
        if common or not counts:
            return None
        windows = tuple(int(counts[product]) for product in ctx.products)
        return windows if all(window > 0 for window in windows) else None

    def session_lookback(node: Any) -> int | None:
        if ctx is None or ctx.panel_timeline is None:
            return None
        value = node.window
        if isinstance(value, WindowBarsExpr):
            value = value.window
        if isinstance(value, ConstExpr):
            value = value.value
        try:
            duration = DataFreq(value)
        except (TypeError, ValueError):
            return None
        if duration.days < 1 or duration.subday != pd.Timedelta(0):
            return None
        return int(duration.days)

    def lower(node: AlphaFactorExpr) -> AlphaFactorExpr | None:
        identity = id(node)
        if identity in memo:
            return memo[identity]

        if isinstance(node, ContinuousAdjustmentExpr):
            if ctx is None and not preserve_adjustments:
                memo[identity] = node
                return node
            if preserve_adjustments:
                values = {
                    name: lower_value(getattr(node, name))
                    for name in (
                        "operand", "direction", "ratio_numerator",
                        "ratio_denominator", "bundle_adjusted_data",
                        "reuse_source_data",
                    )
                }
                if any(
                    getattr(node, name) is not None and values[name] is None
                    for name in (
                        "operand", "direction", "ratio_numerator",
                        "ratio_denominator", "bundle_adjusted_data",
                        "reuse_source_data",
                    )
                ):
                    memo[identity] = None
                    return None
                result = ContinuousAdjustmentExpr(
                    values["operand"], node.operator,
                    direction=values["direction"],
                    ratio_numerator=values["ratio_numerator"],
                    ratio_denominator=values["ratio_denominator"],
                    bundle_adjusted_data=values["bundle_adjusted_data"],
                    reuse_source_data=values["reuse_source_data"],
                )
                memo[identity] = result
                return result
            from tools.factors.evaluation.alpha_batch_plan import (
                _matches_precomputed_adjustment,
            )

            if not _matches_precomputed_adjustment(node, ctx):
                memo[identity] = None
                return None
            result = lower(node.bundle_adjusted_data)
            memo[identity] = result
            return result

        if isinstance(node, HostCategoryBoolRef):
            result = AlphaCategoryBoolRef(node.category, node.category_name)
            memo[identity] = result
            return result

        if isinstance(node, WindowBarsExpr):
            if ctx is None:
                memo[identity] = None
                return None
            window = node.window
            if isinstance(window, ConstExpr):
                window = window.value
            try:
                common, count, counts = _resolve_windows(
                    window, ctx.freq, ctx.products,
                )
                values = (
                    (count,) * len(ctx.products)
                    if common else tuple(counts[product] for product in ctx.products)
                )
                result = AlphaProductValueOp(values)
            except (AttributeError, KeyError, TypeError, ValueError):
                memo[identity] = None
                return None
            memo[identity] = result
            return result

        if isinstance(node, IntervalBarsExpr):
            result = AlphaIntervalBarsOp(node.start_ns, node.end_ns)
            memo[identity] = result
            return result

        if isinstance(node, HostShiftOp):
            period = node.periods
            if isinstance(period, ConstExpr):
                period = period.value
            # Integer shifts are already source-independent.  Keep them
            # lowerable while serializing a bridge plan without an evaluation
            # context, including when nested under SignalAlign/bar-distance.
            if ctx is None:
                if isinstance(period, (int, np.integer)) and not isinstance(period, bool):
                    data = lower(node.operand)
                    result = None if data is None else AlphaShiftOp(int(period), data)
                    memo[identity] = result
                    return result
                memo[identity] = None
                return None
            try:
                common, common_periods, periods = _resolve_windows(
                    period, ctx.freq, ctx.products,
                    allow_zero=True, allow_negative=True,
                )
            except (AttributeError, TypeError, ValueError):
                memo[identity] = None
                return None
            data = lower(node.operand)
            if data is None:
                memo[identity] = None
                return None
            if common:
                result = AlphaShiftOp(int(common_periods), data)
            else:
                try:
                    by_product = tuple(int(periods[product]) for product in ctx.products)
                except (KeyError, TypeError, ValueError):
                    memo[identity] = None
                    return None
                result = AlphaProductShiftOp(data, by_product)
            memo[identity] = result
            return result

        if isinstance(node, HostRollingOp):
            op = node.op.removeprefix("rolling_")
            window = resolved_window(node)
            if node.trunc_start is not None or node.trunc_end is not None:
                if (
                    window is None or node._n_data != 1
                    or op in {"corr", "cov"}
                ):
                    memo[identity] = None
                    return None
                try:
                    minimum = node._min_periods_value(window)
                    quantile = float(node.quantile) if op == "quantile" else 0.5
                except (AttributeError, TypeError, ValueError):
                    memo[identity] = None
                    return None
                if (
                    isinstance(minimum, bool)
                    or not isinstance(minimum, (int, np.integer))
                    or minimum < 1
                    or not np.isfinite(quantile)
                    or not 0.0 <= quantile <= 1.0
                ):
                    memo[identity] = None
                    return None

                def truncate_boundary(value: Any) -> Any:
                    if value is None:
                        return None
                    if (
                        isinstance(value, ConstExpr)
                        and isinstance(value.value, (int, np.integer))
                        and not isinstance(value.value, bool)
                    ):
                        return int(value.value)
                    return lower(value)

                data = lower(node.operands[node._data_start])
                start = truncate_boundary(node.trunc_start)
                end = truncate_boundary(node.trunc_end)
                if (
                    data is None
                    or (node.trunc_start is not None and start is None)
                    or (node.trunc_end is not None and end is None)
                ):
                    memo[identity] = None
                    return None
                result = AlphaRollingTruncateOp(
                    op, data, window, minimum,
                    node.nan_policy.value == "propagate", quantile,
                    start, end,
                )
                memo[identity] = result
                return result
            lookback = session_lookback(node)
            if (
                lookback is not None
                and node._n_data == 1
                and node.trunc_start is None
                and node.trunc_end is None
            ):
                try:
                    minimum = node._min_periods_value(1)
                    quantile = float(node.quantile) if op == "quantile" else 0.5
                except (AttributeError, TypeError, ValueError):
                    memo[identity] = None
                    return None
                if (
                    isinstance(minimum, bool)
                    or not isinstance(minimum, (int, np.integer))
                    or minimum < 1
                    or not np.isfinite(quantile)
                    or not 0.0 <= quantile <= 1.0
                ):
                    memo[identity] = None
                    return None
                data = lower(node.operands[node._data_start])
                if data is None:
                    memo[identity] = None
                    return None
                result = AlphaSessionRollingOp(
                    op, data, lookback, minimum,
                    node.nan_policy.value == "propagate", quantile,
                )
                memo[identity] = result
                return result
            if (
                window is None
                and node._n_data == 1
                and op not in {"corr", "cov"}
                and node.trunc_start is None
                and node.trunc_end is None
            ):
                windows = product_windows(node)
                if windows is not None:
                    try:
                        minimums = tuple(
                            node._min_periods_value(count) for count in windows
                        )
                        quantile = float(node.quantile) if op == "quantile" else 0.5
                    except (AttributeError, TypeError, ValueError):
                        memo[identity] = None
                        return None
                    if (
                        any(
                            isinstance(minimum, bool)
                            or not isinstance(minimum, (int, np.integer))
                            or minimum < 1 or minimum > count
                            for minimum, count in zip(minimums, windows, strict=True)
                        )
                        or not np.isfinite(quantile)
                        or not 0.0 <= quantile <= 1.0
                    ):
                        memo[identity] = None
                        return None
                    data = lower(node.operands[node._data_start])
                    if data is None:
                        memo[identity] = None
                        return None
                    result = AlphaRollingDynamicOp(
                        op, data, windows, minimums,
                        node.nan_policy.value == "propagate", quantile,
                    )
                    memo[identity] = result
                    return result
            if window is not None and node.trunc_start is None and node.trunc_end is None:
                if op in {"corr", "cov"} and node._n_data == 2:
                    try:
                        minimum = node._min_periods_value(window)
                    except (TypeError, ValueError):
                        memo[identity] = None
                        return None
                    if (
                        isinstance(minimum, bool)
                        or not isinstance(minimum, (int, np.integer))
                        or minimum < 1
                        or minimum > window
                    ):
                        memo[identity] = None
                        return None
                    left, right = (
                        lower(value)
                        for value in node.operands[node._data_start:node._data_start + 2]
                    )
                    if left is None or right is None:
                        memo[identity] = None
                        return None
                    result = AlphaRollingPairOp(
                        op, left, right, int(window),
                        WindowSemantics(int(window), int(minimum), node.nan_policy),
                    )
                    memo[identity] = result
                    return result
                if op not in {"corr", "cov"} and node._n_data == 1:
                    try:
                        minimum = node._min_periods_value(window)
                        if op == "quantile":
                            quantile = float(node.quantile)
                    except (AttributeError, TypeError, ValueError):
                        memo[identity] = None
                        return None
                    if (
                        isinstance(minimum, bool)
                        or not isinstance(minimum, (int, np.integer))
                        or minimum < 1
                        or minimum > window
                        or (op == "quantile" and (
                            not np.isfinite(quantile)
                            or not 0.0 <= quantile <= 1.0
                        ))
                    ):
                        memo[identity] = None
                        return None
                    data = lower(node.operands[node._data_start])
                    if data is None:
                        memo[identity] = None
                        return None
                    alpha_op = f"quantile:{quantile}" if op == "quantile" else op
                    result = AlphaRollingOp(
                        alpha_op, data, int(window),
                        WindowSemantics(int(window), int(minimum), node.nan_policy),
                    )
                    memo[identity] = result
                    return result

        if isinstance(node, HostGroupByScopeOp):
            operator = node._alpha_op
            owner = operator.owner
            op, _, embedded_quantile = operator.op.partition(":")
            if op == "quantile":
                if operator.quantile is not None or not embedded_quantile:
                    memo[identity] = None
                    return None
                try:
                    quantile = float(embedded_quantile)
                except ValueError:
                    memo[identity] = None
                    return None
                if not np.isfinite(quantile) or not 0.0 <= quantile <= 1.0:
                    memo[identity] = None
                    return None

            scope = owner.scope
            if isinstance(scope, BarCountScope):
                count = scope.count
                if not isinstance(count, ConstExpr):
                    memo[identity] = None
                    return None
                value = count.value
                if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
                    memo[identity] = None
                    return None
                try:
                    alpha_scope = AlphaBarCountScope(int(value))
                except ValueError:
                    memo[identity] = None
                    return None
            elif isinstance(scope, TradingDayScope):
                alpha_scope = AlphaTradingDayScope()
            elif isinstance(scope, HostSessionScope):
                alpha_scope = AlphaEventBoundaryScope("trading_session_start")
            else:
                memo[identity] = None
                return None

            data = lower(owner.data)
            if data is None:
                memo[identity] = None
                return None
            truncation = []
            for boundary in (owner.trunc_start, owner.trunc_end):
                if boundary is None:
                    truncation.append(None)
                    continue
                lowered = lower(boundary)
                if not isinstance(lowered, AlphaConstExpr):
                    memo[identity] = None
                    return None
                offset = float(lowered.value)
                if not np.isfinite(offset) or not offset.is_integer():
                    memo[identity] = None
                    return None
                truncation.append(lowered)
            alpha_owner = AlphaGroupByScopeExpr(
                alpha_scope, data, owner.partition_semantics, *truncation,
            )
            result = AlphaGroupByScopeOp(operator.op, alpha_owner)
            memo[identity] = result
            return result

        attributes = getattr(node, "__dict__", None)
        if attributes is None:
            memo[identity] = node
            return node
        replacements = {
            key: mapped
            for key, value in attributes.items()
            if (mapped := lower_value(value)) is not value
        }
        if not replacements:
            memo[identity] = node
            return node

        result = object.__new__(type(node))
        result.__dict__.update(attributes)
        if any(value is None for value in replacements.values()):
            memo[identity] = None
            return None
        result.__dict__.update(replacements)
        memo[identity] = result
        return result

    return lower(expression)


def _evaluate_alpha_batch_plan(
    expression: "FactorExpr", ctx: EvaluateContext,
) -> pd.DataFrame | None:
    """Run vendor-owned Rust semantics before the remaining host adapters."""
    alpha_expression = _alpha_batch_plan_expression(expression, ctx)
    if alpha_expression is None or not _alpha_batch_plan_eligible(alpha_expression):
        return None
    from alpha.factor.plan import compile_plan

    planned = compile_plan(
        [alpha_expression], _alpha_batch_plan_context(ctx, [alpha_expression]),
    )
    return None if planned is None else planned[0]
