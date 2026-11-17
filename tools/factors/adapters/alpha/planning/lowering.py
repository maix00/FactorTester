"""Lower TradeResearch adapter nodes into Alpha-native expression nodes."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd

from tools.data.types import DataFreq
from alpha.factor import FactorExpr
from tools.factors.adapters.alpha.expression import EvaluateContext


def lower_alpha_host_expression(
    expression: "FactorExpr", ctx: EvaluateContext | None = None, *,
    preserve_adjustments: bool = False,
) -> "FactorExpr | None":
    """Lower one host expression in the given execution context."""
    return lower_alpha_host_expressions(
        (expression,), ctx, preserve_adjustments=preserve_adjustments,
    )[0]


def lower_alpha_host_expressions(
    expressions: Sequence[FactorExpr], ctx: EvaluateContext | None = None, *,
    preserve_adjustments: bool = False,
) -> tuple[FactorExpr | None, ...]:
    """Lower host scope wrappers once per node shared by these roots."""
    from alpha.factor import FactorExpr as AlphaFactorExpr, walk_expression
    from alpha.factor.category import CategoryBoolRef as AlphaCategoryBoolRef
    from alpha.factor import ConstExpr as AlphaConstExpr, ShiftOp as AlphaShiftOp
    from alpha.factor.operators.rolling import (
        RollingOp as AlphaRollingOp,
        RollingPairOp as AlphaRollingPairOp,
    )
    from alpha.factor.compiler import RollingDynamicOp as AlphaRollingDynamicOp
    from alpha.factor.compiler import SessionRollingOp as AlphaSessionRollingOp
    from alpha.factor.compiler import ProductShiftOp as AlphaProductShiftOp
    from alpha.factor.compiler import RollingTruncateOp as AlphaRollingTruncateOp
    from alpha.factor.compiler import ProductValueOp as AlphaProductValueOp
    from alpha.factor.compiler import IntervalBarsOp as AlphaIntervalBarsOp
    from alpha.factor.semantics import WindowSemantics
    from alpha.factor.operators.adjustment import ContinuousAdjustmentExpr
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeOp as HostGroupByScopeOp
    from tools.factors.adapters.alpha.rolling.op import HostRollingOp
    from tools.factors.adapters.alpha.rolling.windows import (
        IntervalBarsExpr, WindowBarsExpr, _resolve_windows,
    )
    from alpha.factor.scope import (
        BarCountScope as AlphaBarCountScope,
        GroupByScopeExpr as AlphaGroupByScopeExpr,
        GroupByScopeOp as AlphaGroupByScopeOp,
    )
    from alpha.factor.scopes import (
        EventBoundaryScope as AlphaEventBoundaryScope,
        TradingDayScope as AlphaTradingDayScope,
    )
    from tools.factors.adapters.alpha.scopes.lookback import (
        BarCountScope, SessionScope as HostSessionScope, TradingDayScope,
    )
    from tools.factors.adapters.alpha.inputs.adjustment import matches_precomputed_adjustment
    from tools.factors.adapters.alpha.refs import ConstExpr, expand_native_adjusted_column

    memo: dict[int, AlphaFactorExpr | None] = {}
    expanded_aliases: list[AlphaFactorExpr] = []

    def lower_value(value: Any) -> Any:
        if isinstance(value, AlphaFactorExpr):
            return lower(value)
        if isinstance(value, (tuple, list)):
            mapped = [lower_value(item) for item in value]
            if any(before is not None and after is None for before, after in zip(value, mapped, strict=True)):
                return None
            if all(before is after for before, after in zip(value, mapped, strict=True)):
                return value
            return tuple(mapped) if isinstance(value, tuple) else mapped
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

        expanded = expand_native_adjusted_column(node)
        if expanded is not node:
            expanded_aliases.append(expanded)
            result = lower(expanded)
            memo[identity] = result
            return result

        if isinstance(node, ContinuousAdjustmentExpr):
            if ctx is None and not preserve_adjustments:
                memo[identity] = node
                return node
            if not preserve_adjustments and matches_precomputed_adjustment(node, ctx):
                result = lower(node.bundle_adjusted_data)
                memo[identity] = result
                return result
            if preserve_adjustments or callable(getattr(ctx, "resolve_adjustment_rolls", None)):
                fields = ("operand", "direction", "ratio_numerator", "ratio_denominator")
                realtime = getattr(ctx, "execution_mode", "backtest") in {"paper", "live"}
                if not realtime:
                    fields += ("bundle_adjusted_data", "reuse_source_data")
                values = {name: lower_value(getattr(node, name)) for name in fields}
                if any(getattr(node, name) is not None and values[name] is None for name in fields):
                    memo[identity] = None
                    return None
                for name in ("ratio_numerator", "ratio_denominator"):
                    if values[name] is not getattr(node, name) and any(
                        isinstance(child, ContinuousAdjustmentExpr) for child in walk_expression(values[name])
                    ):
                        raise ValueError("continuous adjustment ratio inputs cannot contain another continuous adjustment operator")
                if realtime:
                    values.update(bundle_adjusted_data=None, reuse_source_data=False)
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
            memo[identity] = None
            return None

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

        if isinstance(node, AlphaShiftOp):
            period = node.resolved_period
            # Integer shifts are already source-independent.  Keep them
            # lowerable while serializing a bridge plan without an evaluation
            # context, including when nested under SignalAlign/bar-distance.
            if type(period) is int:
                data = lower(node.data)
                result = None if data is None else AlphaShiftOp(period, data)
                memo[identity] = result
                return result
            if ctx is None:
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
            data = lower(node.data)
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
            # A host window has to become a native window before execution.
            memo[identity] = None
            return None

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

    return tuple(lower(expression) for expression in expressions)
