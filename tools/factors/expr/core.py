# =============================================================================
# tools/factors/expr/core.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

from alpha.factor.core import FactorExpr as AlphaFactorExpr
from alpha.factor import SYMMETRIC_FACTOR_OPS
from alpha.factor.identity import semantic_structural_key

import numpy as np
import pandas as pd
from typing import (
    TYPE_CHECKING, Any, Dict, Iterator, List, NamedTuple,
    Optional, Sequence, Set, Tuple, Union
)

from tools.decorators import factor_workspace
from tools.data.types import DataFreq

if TYPE_CHECKING:
    from tools.products.Product import Product
    from tools.data.providers import DataProviderProductTS as DataSource
    from tools.parameters.Parameter import Parameter
    from .leaf import ConstExpr, ColumnRef
    from tools.factors.adapters.rolling_builder import RollingBuilderAdapter
    from tools.factors.adapters.cross_sectional import CrossSectionalExprAdapter
    from tools.factors.evaluation.timeline import PanelTimeline


# ── 求值上下文（统一 evaluate/_evaluate 签名） ──
class EvaluateContext(NamedTuple):
    """因子表达式求值所需的所有上下文参数。

    The Rust batch boundary receives the run window explicitly. Factor
    operations are compiled as Alpha plans; only source leaves load host data.
    """
    products: Sequence['Product']
    freq: DataFreq
    source: Optional['DataSource'] = None
    cache: Optional[Dict[Any, Any]] = None
    preloaded: Optional[Dict[Any, pd.DataFrame]] = None
    start_dt: Optional[Any] = None  # DataTime | None
    end_dt: Optional[Any] = None  # DataTime | None
    warmup_window: Optional[Any] = None
    run_result: Optional[Any] = None
    panel_timeline: Optional['PanelTimeline'] = None
    shared_cache_keys: Optional[frozenset[Tuple[Any, ...]]] = None
    execution_mode: str = "backtest"



# ═════════════════════════════════════════════════════════════════════════════
# 延迟导入（避免与子模块的循环导入）
# ═════════════════════════════════════════════════════════════════════════════

_LAZY = None

def _lazy():
    global _LAZY
    if _LAZY is None:
        from .leaf import _to_expr, ConstExpr, ColumnRef, ParamRef
        from tools.factors.adapters.composite import CompositeExprAdapter
        from tools.factors.adapters.rolling_builder import RollingBuilderAdapter
        from tools.factors.adapters.shift import ShiftOp
        from tools.factors.adapters.cross_sectional import CrossSectionalExprAdapter
        _LAZY = {
            '_to_expr': _to_expr,
            'ConstExpr': ConstExpr,
            'ColumnRef': ColumnRef,
            'ParamRef': ParamRef,
            'CompositeExprAdapter': CompositeExprAdapter,
            'RollingBuilderAdapter': RollingBuilderAdapter,
            'ShiftOp': ShiftOp,
            'CrossSectionalExprAdapter': CrossSectionalExprAdapter,
        }
    return _LAZY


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


@factor_workspace
class FactorExpr(AlphaFactorExpr):
    """
    因子表达式抽象基类。

    所有叶子节点、算子节点、复合表达式都继承此类。
    核心能力：
      - 运算符重载（+, -, *, /, >, <, ==, &, |）
      - 依赖追踪（.dependencies 返回上游节点集合）
      - 求值接口（.evaluate(ctx=EvaluateContext(...)) → DataFrame）
      - LaTeX 表达式生成（.to_latex() → str）

    数据源：
      EvaluateContext 接受 source: DataSource 参数。若未指定，自动为每个品种
      选择包含所需列的第一个可用数据源；若指定了 source，校验是否兼容后使用。
    """

    __array_priority__ = 1000

    # ── 中间因子标记 ──



    # ── 可哈希（用于 set/dict 中的依赖追踪和缓存） ──

    def __hash__(self) -> int:
        return id(self)

    # ── 结构等价（用于 FactorData 去重 key） ──

    _SYMMETRIC_OPS = SYMMETRIC_FACTOR_OPS

    def _structural_hash(self) -> int:
        """
        递归计算表达式树的结构 hash。

        对于对称二元运算，operand 顺序无关（先 sort operands 的 hash）。
        对于非对称运算，按原始顺序计算。
        """
        return hash(self._structural_key())

    def _structural_key(self) -> tuple:
        """
        返回表达式树的标准化元组表示，用于结构等价判断和 hash。

        格式：(type_tag, ...type_specific...)
        """
        raise NotImplementedError(
            f"{type(self).__name__} 未实现 _structural_key()")

    def _structural_eq(self, other: 'FactorExpr') -> bool:
        """基于结构的表达式等价判断。"""
        if type(self) is not type(other):
            return False
        return self._structural_key() == other._structural_key()

    # ── 子类必须实现的接口 ──

    def resolve(self, *args, **kwargs) -> 'FactorExpr':
        """将 ParamRef → 对应的 ConstExpr 或 ColumnRef（取决于参数值类型）。"""
        return self

    def supports_vectorized(self) -> bool:
        """Whether this expression can be evaluated as a whole historical table.

        Ordinary OHLCV-style FactorExpr graphs are vectorizable by default.
        Path-dependent or live-only nodes, such as future order-book/event
        fields, should override this to return False so backtest factor-mode
        selection can reject forced precomputation or choose live replay in
        auto mode.
        """
        return all(
            child.supports_vectorized()
            for child in getattr(self, "_operands", ())
            if isinstance(child, FactorExpr)
        )

    def supports_incremental(self) -> bool:
        """Whether this expression is intended to be incrementally compilable.

        Expressions default to being eligible for incremental compilation when
        their children are. This is intentionally independent from
        supports_vectorized(): live-only leaves can be non-vectorizable while
        still compiling into an incremental executor. The compiler remains the
        source of truth for detailed unsupported operators.
        """
        return all(
            child.supports_incremental()
            for child in getattr(self, "_operands", ())
            if isinstance(child, FactorExpr)
        )

    def compile_incremental(
        self,
        *,
        factor_alias: str = "factor",
        products: Sequence['Product'],
        source_freq: DataFreq | str | None = None,
        execution_mode: str = "backtest",
    ) -> Any:
        """Compile this FactorExpr into a run-scoped incremental executor."""
        from tools.factors.evaluation.incremental import (
            UnsupportedStreamingFactor,
            compile_incremental_factor,
        )

        if not self.supports_incremental():
            raise UnsupportedStreamingFactor(
                f"{type(self).__name__} does not support incremental execution"
            )
        return compile_incremental_factor(
            factor_alias,
            self,
            tuple(products),
            source_freq=source_freq,
            execution_mode=execution_mode,
        )

    def evaluate(self, *, ctx: EvaluateContext) -> pd.DataFrame:
        """Evaluate a historical expression using the Alpha plan."""
        execution_mode = getattr(ctx, "execution_mode", "backtest")
        if execution_mode not in {"backtest", "paper", "live"}:
            raise ValueError(f"unsupported factor execution mode: {execution_mode!r}")
        if execution_mode in {"paper", "live"}:
            raise RuntimeError(
                f"FactorExpr.evaluate is a historical batch API and cannot calculate "
                f"{execution_mode} signals; use the incremental Rust factor runtime"
            )
        cache = ctx.cache
        sk = self._structural_key()
        cacheable = (
            ctx.shared_cache_keys is not None and sk in ctx.shared_cache_keys
        )
        if cacheable and cache is not None and sk in cache:
            return cache[sk]
        from .leaf import ColumnRef, ConstExpr, ParamRef
        from alpha.factor import MatchValueRef
        from tools.factors.evaluation.alpha_batch_plan import try_evaluate_alpha_batch_plan, unsupported_alpha_plan_nodes

        # Parameters are bound before a numerical plan is built. Resolving a
        # default here is definition binding, not factor evaluation.
        if isinstance(self, ParamRef):
            result = self.resolve().evaluate(ctx=ctx)
        elif isinstance(self, MatchValueRef):
            raise ValueError(
                f"{self.kind.upper()} is only valid inside FactorExpr.bar_distance condition"
            )
        else:
            # Every non-leaf factor operation must execute in Alpha's Rust
            # plan. The former `_evaluate` fallback silently moved unsupported
            # expressions back to Python and made the execution engine depend
            # on which node happened to be at the graph root.
            planned = _evaluate_alpha_batch_plan(self, ctx)
            if planned is None:
                planned = try_evaluate_alpha_batch_plan(self, ctx)
            if planned is not None:
                result = planned
            elif isinstance(self, (ColumnRef, ConstExpr)):
                # These are source/scalar inputs; they do not perform factor
                # math. All derived expressions must have a compiled plan.
                result = self._evaluate(ctx)
            else:
                blockers = unsupported_alpha_plan_nodes(self, ctx)
                details = ", ".join(blockers) if blockers else "planner returned no output"
                raise RuntimeError(
                    "factor expression has no Alpha Rust execution plan; " + details
                )
        if cacheable and cache is not None:
            cache[sk] = result
        # 全局求值进度：每次完成一个节点的实际计算后递增。
        # hook seam 归 engine 所有；server 只负责注册/消费，不反向渗入核心层。
        from tools.factors.eval_progress import bump as _bump
        _bump()
        return result
    
    @property
    def op_name(self) -> str:
        """表达式操作名，用于生成别名和 LaTeX。"""
        raise NotImplementedError




    def _presentation_fields(self):
        from .presentation import describe
        return describe(self)

    def _get_alias(self) -> str:
        """生成唯一别名，用于 Factor 注册。"""
        raise NotImplementedError

    def _repr_head(self) -> str:
        """单个节点的展示名（不含子节点）。"""
        if hasattr(self, 'op'):
            return str(getattr(self, 'op'))
        if hasattr(self, 'column'):
            col = getattr(self, 'column')
            return f"ColumnRef[{getattr(col, 'name', col)}]"
        if hasattr(self, 'param'):
            param = getattr(self, 'param')
            return f"ParamRef[{getattr(param, 'alias', param)}]"
        if hasattr(self, 'value'):
            return f"Const[{getattr(self, 'value')!r}]"
        return type(self).__name__

    def __repr__(self) -> str:
        operands = list(getattr(self, '_operands', ()))
        head = self._repr_head()
        if not operands:
            return head
        return f"{head}({', '.join(repr(op) for op in operands)})"

    def tree_repr(self, indent: int = 2, _level: int = 0) -> str:
        """以树状格式打印表达式。"""
        branch_indent = max(indent, 2)
        horizontal = '─' * (branch_indent - 1)
        lines = [(' ' * (indent * _level)) + self._repr_head()]

        def append_children(node: 'FactorExpr', prefix: str) -> None:
            operands = list(getattr(node, '_operands', ()))
            for index, operand in enumerate(operands):
                is_last = index == len(operands) - 1
                connector = ('└' if is_last else '├') + horizontal + ' '
                if isinstance(operand, FactorExpr):
                    lines.append(f"{prefix}{connector}{operand._repr_head()}")
                    extension = (' ' if is_last else '│') + (' ' * branch_indent)
                    append_children(operand, prefix + extension)
                else:
                    lines.append(f"{prefix}{connector}{operand!r}")

        append_children(self, '')
        return '\n'.join(lines)

    @property
    def is_leaf_ref(self) -> bool:
        """是否作为依赖追踪中的叶子引用节点。"""
        ops = getattr(self, '_operands', ())
        return len(list(ops)) == 0

    @property
    def dependencies(self) -> Set['FactorExpr']:
        """返回此节点依赖的叶子表达式集合（不含自身与 ConstExpr）。"""
        deps = {
            d for d in self.get_ref_types(FactorExpr, leaf_only=True)
            if not isinstance(d, _lazy()['ConstExpr'])
        }
        deps.discard(self)
        return deps

    @property
    def param_deps(self) -> Set['Parameter']:
        """返回此节点依赖的参数集合。"""
        from alpha.factor import ParamRef as AlphaParamRef

        params: dict[str, 'Parameter'] = {}
        seen: set[tuple] = set()
        stack = [self]
        while stack:
            node = stack.pop()
            key = node._structural_key()
            if key in seen:
                continue
            seen.add(key)
            if isinstance(node, AlphaParamRef):
                parameter = getattr(node, 'param', None)
                if parameter is None:
                    parameter = getattr(node, 'parameter', None)
                if parameter is not None:
                    params[parameter.alias] = parameter
            stack.extend(reversed(list(getattr(node, '_operands', ()))))
        return set(params.values())

    @property
    def ordered_param_deps(self) -> List['Parameter']:
        params = list(self.param_deps)
        params.sort(key=lambda p: (type(p).__name__, p.alias))
        return params
    
    def get_ref_types(self, typ: type, leaf_only: bool = False) -> Set[Any]:
        """收集表达式树中的所有指定类型的引用节点。"""
        result: Set[Any] = set()
        seen: set[tuple] = set()  # 用 structural_key 去重
        stack: list[FactorExpr] = [self]

        while stack:
            node = stack.pop()
            sk = node._structural_key()
            if sk in seen:
                continue
            seen.add(sk)
            ops = getattr(node, '_operands', [])
            ops_list = list(ops)
            # Alpha-owned expression nodes may participate in a TradeResearch
            # graph without inheriting this compatibility base. Treat their
            # explicit operand contract as the source of leaf-ness.
            is_leaf = getattr(node, 'is_leaf_ref', not ops_list)

            if isinstance(node, typ) and (not leaf_only or is_leaf):
                result.add(node)
            for op in reversed(ops_list):
                stack.append(op)

        return result

    @property
    def column_refs(self) -> Set['ColumnRef']:
        """收集表达式树中的所有 ColumnRef 叶子节点。"""
        return self.get_ref_types(_lazy()['ColumnRef'])

    @property
    def const_refs(self) -> Set['ConstExpr']:
        """收集表达式树中的所有 ConstExpr 叶子节点"""
        return self.get_ref_types(_lazy()['ConstExpr'])

    # ── 运算符重载：构建 Alpha 算子并绑定宿主上下文 ──

    @factor_workspace
    def __add__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('add', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __radd__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('add', _lazy()['_to_expr'](other), self)

    @factor_workspace
    def __sub__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('sub', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __rsub__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('sub', _lazy()['_to_expr'](other), self)

    @factor_workspace
    def __mul__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('mul', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __rmul__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('mul', _lazy()['_to_expr'](other), self)

    @factor_workspace
    def __truediv__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('div', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __rtruediv__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('div', _lazy()['_to_expr'](other), self)

    @factor_workspace
    def __neg__(self) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('neg', self)

    @factor_workspace
    def __pos__(self) -> 'FactorExpr':
        return self

    @factor_workspace
    def __abs__(self) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('abs', self)

    @factor_workspace
    def __gt__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('gt', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __lt__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('lt', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __ge__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('ge', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __le__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('le', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __eq__(self, other: Any) -> 'FactorExpr':  # type: ignore[override]
        return _lazy()['CompositeExprAdapter']('eq', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __ne__(self, other: Any) -> 'FactorExpr':  # type: ignore[override]
        return _lazy()['CompositeExprAdapter']('ne', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __and__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('and', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __or__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('or', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __invert__(self) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('not', self)

    @factor_workspace
    def __pow__(self, other: Any) -> 'FactorExpr':
        """幂运算：self ** other。"""
        return _lazy()['CompositeExprAdapter']('pow', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def max(self, other: Any) -> 'FactorExpr':
        """逐元素最大值：max(self, other)。"""
        return _lazy()['CompositeExprAdapter']('bimax', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def min(self, other: Any) -> 'FactorExpr':
        """逐元素最小值：min(self, other)。"""
        return _lazy()['CompositeExprAdapter']('bimin', self, _lazy()['_to_expr'](other))

    # ── 便利方法：时序算子 ──

    @factor_workspace
    def rolling_mean(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期移动平均（简单平均）。"""
        return self.rolling(window).mean()

    @factor_workspace
    def groupby_scope(self, scope: Any) -> 'FactorExpr':
        """按作用域分区后聚合（当日／会话／每 K 根）。

        与 ``rolling`` 的固定长度滑动窗口不同：本方法在当前分区内累计，不跨分区
        回溯。例如 1 分钟频率下 ``X.rolling('1d')`` 是「最近 255 根」，而
        ``X.groupby_scope(scope_trading_day())`` 是「当日至当前根」。
        """
        from tools.factors.adapters.groupby_scope import GroupByScopeExprAdapter

        return GroupByScopeExprAdapter(scope, self)

    def rolling(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingBuilderAdapter':
        """创建滚动窗口，支持 .truncate() + .mean()/.argmax_raw() 等逐步构建。

        示例：
            CLOSE.rolling(240).truncate(0, 8).argmin_raw()
        """
        return _lazy()['RollingBuilderAdapter'](self, _lazy()['_to_expr'](window))

    @factor_workspace
    def rolling_std(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期移动标准差。"""
        return self.rolling(window).std()

    @factor_workspace
    def rolling_var(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期移动方差。"""
        return self.rolling(window).var()

    @factor_workspace
    def rolling_min(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期滚动最小值。"""
        return self.rolling(window).min()

    @factor_workspace
    def rolling_max(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期滚动最大值。"""
        return self.rolling(window).max()

    @factor_workspace
    def rolling_sum(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期滚动求和。"""
        return self.rolling(window).sum()

    @factor_workspace
    def rolling_ema(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期指数移动平均（EMA, span=window）。"""
        return self.rolling(window).ema()

    @factor_workspace
    def rolling_corr(self, other: 'FactorExpr', window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期滚动相关系数：self 与 other 的 rolling correlation。"""
        return self.rolling(window).corr(other)

    @factor_workspace
    def rolling_skew(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期滚动偏度。"""
        return self.rolling(window).skew()

    @factor_workspace
    def rolling_median(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'FactorExpr':
        """N 期滚动中位数。"""
        return self.rolling(window).median()

    @factor_workspace
    def rolling_quantile(
        self,
        q: Any,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'FactorExpr':
        """N 期滚动 q 分位数，q 必须位于 [0, 1]。"""
        return self.rolling(window).quantile(q)

    @factor_workspace
    def rolling_mad(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'FactorExpr':
        """N 期未缩放中位绝对偏差。"""
        return self.rolling(window).mad()

    @factor_workspace
    def rolling_linreg_slope(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'FactorExpr':
        """带截距的滚动线性时间趋势斜率。"""
        return self.rolling(window).linreg_slope()

    @factor_workspace
    def rolling_linreg_r2(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'FactorExpr':
        """带截距的滚动线性时间趋势 R²。"""
        return self.rolling(window).linreg_r2()

    @factor_workspace
    def rolling_linreg_tstat(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'FactorExpr':
        """滚动线性时间趋势斜率的 t 统计量。"""
        return self.rolling(window).linreg_tstat()

    @factor_workspace
    def rolling_linreg_resid_std(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'FactorExpr':
        """滚动线性时间趋势回归的残差标准差。"""
        return self.rolling(window).linreg_resid_std()

    @factor_workspace
    def rolling_argmax(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期内最大值出现位置（0=最早, 1=最新），归一化到 [0,1]。"""
        return self.rolling(window).argmax()

    @factor_workspace
    def rolling_argmin(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'FactorExpr':
        """N 期内最小值出现位置（0=最早, 1=最新），归一化到 [0,1]。"""
        return self.rolling(window).argmin()

    @factor_workspace
    def bar_distance(
        self,
        condition: Any,
        *,
        scope: Any = None,
        lookback: Any = None,
        select: str = "nearest",
        default: Any = None,
    ) -> 'FactorExpr':
        """Distance to a matching historical value; unmatched defaults to scope age."""
        from tools.factors.adapters.bar_search import SCOPE_LENGTH, bar_distance

        return bar_distance(
            self,
            condition,
            scope=scope,lookback=lookback,
            select=select,
            default=SCOPE_LENGTH if default is None else default,
        )

    @factor_workspace
    def shift(self, periods: Union[int, str, pd.Timedelta, 'Parameter', 'FactorExpr'] = 1) -> 'FactorExpr':
        """前 N 期值：x.shift(1) 即昨天值。"""
        period_expr = _lazy()['_to_expr'](periods)
        expression = AlphaFactorExpr.shift(self, period_expr)
        return _lazy()['ShiftOp'].from_alpha(expression)

    @factor_workspace
    def delta(self, period: Union[int, str, pd.Timedelta, 'Parameter'] = 1) -> 'FactorExpr':
        """N 期变化量：self - self.shift(N)。"""
        return self - self.shift(period)

    @factor_workspace
    def log(self) -> 'FactorExpr':
        """自然对数。"""
        return _lazy()['CompositeExprAdapter']('log', self)

    @factor_workspace
    def sign(self) -> 'FactorExpr':
        """符号函数：+1, -1, 0。"""
        return _lazy()['CompositeExprAdapter']('sign', self)

    @factor_workspace
    def abs(self) -> 'FactorExpr':
        """绝对值。"""
        return _lazy()['CompositeExprAdapter']('abs', self)

    @factor_workspace
    def sqrt(self) -> 'FactorExpr':
        """平方根。"""
        return _lazy()['CompositeExprAdapter']('sqrt', self)

    @factor_workspace
    def tanh(self) -> 'FactorExpr':
        """逐元素双曲正切，将有限输入平滑压缩到 (-1, 1)。"""
        return _lazy()['CompositeExprAdapter']('tanh', self)

    @factor_workspace
    def where(self, condition: Any, other: Any = np.nan) -> 'FactorExpr':
        """按条件选择当前表达式，否则选择 ``other``。"""
        from tools.factors.adapters.conditional import where

        return where(condition, self, other)

    @factor_workspace
    def neg(self) -> 'FactorExpr':
        """取负。"""
        return _lazy()['CompositeExprAdapter']('neg', self)

    # Cross-sectional construction and semantics live in Alpha. The host
    # wrapper only supplies its evaluation context to the compiled Alpha plan.
    def _alpha_cross_section(self, method: str, *args, **kwargs):
        from alpha.factor.core import FactorExpr as AlphaFactorExpr

        expression = getattr(AlphaFactorExpr, method)(self, *args, **kwargs)
        return _lazy()['CrossSectionalExprAdapter'].from_alpha(expression)

    @factor_workspace
    def cs_zscore(self):
        return self._alpha_cross_section('cs_zscore')

    @factor_workspace
    def cs_rank(self, mask: Any = None):
        return self._alpha_cross_section('cs_rank', mask=mask)

    @factor_workspace
    def cs_ordinal_rank(self, mask: Any = None, *, ascending: bool = True):
        return self._alpha_cross_section(
            'cs_ordinal_rank', mask=mask, ascending=ascending,
        )

    @factor_workspace
    def cs_group_rank(self, category: Any, mask: Any = None):
        return self._alpha_cross_section('cs_group_rank', category, mask=mask)

    @factor_workspace
    def cs_group_zscore(self, category: Any, mask: Any = None):
        return self._alpha_cross_section('cs_group_zscore', category, mask=mask)

    @factor_workspace
    def cs_group_demean(self, category: Any, mask: Any = None):
        return self._alpha_cross_section('cs_group_demean', category, mask=mask)

    @factor_workspace
    def cs_residualize(self, *exposures: 'FactorExpr', mask: Any = None):
        return self._alpha_cross_section(
            'cs_residualize', *exposures, mask=mask,
        )

    @factor_workspace
    def cs_spearman(self, other: 'FactorExpr'):
        return self._alpha_cross_section('cs_spearman', other)

    @factor_workspace
    def cs_corr(self, other: 'FactorExpr'):
        return self._alpha_cross_section('cs_corr', other)

# ═════════════════════════════════════════════════════════════════════════════
# Layer 1.5: 多元算子基类
# ═════════════════════════════════════════════════════════════════════════════
