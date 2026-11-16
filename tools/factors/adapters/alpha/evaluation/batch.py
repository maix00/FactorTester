"""Run a frozen factor evaluation through Alpha batch plans."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import pandas as pd

from tools.data.types import DataFreq
from tools.factors.adapters.alpha.evaluation.run_result import FactorRunResult
from tools.factors.adapters.alpha.inputs.timeline import build_panel_timeline
from tools.products.Product import Product

if TYPE_CHECKING:
    from tools.factors.adapters.alpha.evaluation.factor import Factor


def evaluate_factor_batch(
    factor: Factor,
    products: Sequence[Product] | set[Product],
    freq: DataFreq | None = None,
    *args,
    start_dt: Any = None,
    end_dt: Any = None,
    warmup_window: Any = None,
    **kwargs,
) -> pd.DataFrame:
    """
    计算因子值。

    Resolve TradeResearch inputs, then evaluate requested outputs in one
    Alpha Rust batch plan. Alpha owns intermediate aliases and selection.
    """
    evaluation_context = kwargs.pop("_evaluation_context", None)
    intermediate_requests = kwargs.pop("intermediates", ())
    session_calendar = kwargs.pop("session_calendar", None)
    if isinstance(products, Product):
        products = [products]
    products = list(products)
    if not products:
        raise ValueError(f"{factor}: 无法计算，因为没有提供产品")

    if factor._expr is None:
        raise ValueError(
            f"{factor}: 没有 _expr，无法计算。请通过 FactorFamily.get_factor() 创建。"
        )
    if factor.family is None:
        raise ValueError(f"{factor}: 没有关联的 FactorFamily，无法计算。")

    from tools.factors.adapters.alpha.evaluation.source_frequency import (
        resolve_source_frequency,
    )

    freq = resolve_source_frequency(factor, products, freq)

    requested_products = list(products)
    freq_name = freq.name
    products = [
        product
        for product in requested_products
        if any(
            getattr(available, "name", str(available)) == freq_name
            for available in product.list_available_freqs()
        )
    ]
    if not products:
        available_sample = {
            str(getattr(product, "name", product)): [
                f"{getattr(available, 'name', str(available))}<{type(available).__module__}.{type(available).__name__}>"
                for available in product.list_available_freqs()
            ]
            for product in requested_products[:5]
        }
        raise ValueError(
            f"{factor}: 没有产品提供数据频率 {freq_name}，无法计算因子值；"
            f"requested_type={type(freq).__module__}.{type(freq).__name__}, "
            f"available_sample={available_sample}"
        )
    factor._source_freq = freq

    # ── 运行窗口：调用方必须显式提供 start_dt，不能再从 session/参数隐式回退 ──
    if start_dt is None:
        raise ValueError(f"{factor}: factor.evaluate() requires explicit start_dt")
    _session = factor._get_active_evaluation_session()

    if evaluation_context is not None:
        if session_calendar is None:
            session_calendar = evaluation_context.session_calendar
        evaluation_context.assert_compatible(
            products=products,
            freq=freq,
            start_dt=start_dt,
            end_dt=end_dt,
            warmup_window=warmup_window,
            session_calendar=session_calendar,
        )
        preloaded = evaluation_context.preloaded
        panel_timeline = evaluation_context.panel_timeline
        shared_cache_keys = evaluation_context.shared_cache_keys
    else:
        # ── 预加载：收集需要的列，每个品种只读一次 ──
        from tools.data.types import DataColumn
        from tools.data.views.ProductDataView import ProductDataView

        preloaded: dict = {}
        column_refs = factor._expr.column_refs
        columns = [
            ref.column.name for ref in column_refs if isinstance(ref.column, DataColumn)
        ]
        if columns:
            for p in products:
                dm: ProductDataView = getattr(p, freq.name)
                data = dm.get_and_adjust_cols(
                    columns,
                    copy=False,
                    start_dt=start_dt,
                    end_dt=end_dt,
                    warmup_window=warmup_window,
                )
                if not data.empty:
                    preloaded[(p, freq.name)] = data
        panel_timeline = build_panel_timeline(products, freq, preloaded)
        shared_cache_keys = None

    # ── 获取/创建 FactorRunResult；选择缓存目标 ──
    # 有 session → 局部 dict（每次 evaluate() 调用独立，不跨 session 污染）
    # 无 session → 使用本次求值缓存；仅保留显式请求的中间输出
    if _session is not None:
        r = _session._get_result(factor)
        _intermediate_cache = (
            evaluation_context.shared_cache if evaluation_context is not None else {}
        )
    else:
        r = FactorRunResult(factor=factor)
        # Interned factors may be reused by later runs; keep batch values in
        # the prepared run's cache instead of on the factor object.
        _intermediate_cache = (
            evaluation_context.shared_cache if evaluation_context is not None else {}
        )

    # ── 1. Rust 批量计划：一次生成信号值、源序列与请求的中间值 ──
    from alpha.factor.results import IntermediateIndex

    from tools.factors.adapters.alpha.expression import EvaluateContext

    execution_mode = str(kwargs.get("execution_mode", "backtest"))
    if execution_mode not in {"backtest", "paper", "live"}:
        raise ValueError(f"unsupported factor execution mode: {execution_mode!r}")
    if execution_mode in {"paper", "live"}:
        raise RuntimeError(
            f"historical factor batch evaluation cannot calculate "
            f"{execution_mode} signals; use the incremental Rust factor runtime"
        )
    index = IntermediateIndex(factor._expr) if intermediate_requests else None
    selected = index.select(intermediate_requests) if index is not None else ()
    retained = {key: index.nodes[key] for key in selected}
    output_nodes = [factor._expr, factor._func_expr, *retained.values()]
    from tools.factors.adapters.alpha.refs import ConstExpr

    planned_nodes = []
    planned_keys = set()
    for node in output_nodes:
        key = node._structural_key()
        if isinstance(node, ConstExpr):
            _intermediate_cache[key] = node.value
        elif key not in _intermediate_cache and key not in planned_keys:
            planned_nodes.append(node)
            planned_keys.add(key)
    if planned_nodes:
        from tools.factors.adapters.alpha.planning.batch import (
            evaluate_alpha_batch_plan,
        )

        plan_context = EvaluateContext(
            products=products,
            freq=freq,
            preloaded=preloaded,
            source=kwargs.get("source"),
            cache=_intermediate_cache,
            start_dt=start_dt,
            end_dt=end_dt,
            warmup_window=warmup_window,
            run_result=r,
            panel_timeline=panel_timeline,
            shared_cache_keys=shared_cache_keys,
            execution_mode=execution_mode,
            session_calendar=session_calendar,
            resolve_adjustment_rolls=getattr(evaluation_context, "resolve_adjustment_rolls", None),
        )
        planned = evaluate_alpha_batch_plan(planned_nodes, plan_context)
        if planned is None:
            raise RuntimeError(
                "Alpha plan did not produce the requested factor outputs"
            )
        for node, frame in zip(planned_nodes, planned, strict=True):
            _intermediate_cache[node._structural_key()] = frame
    output_keys = {node._structural_key() for node in output_nodes}
    shared_cache_keys = frozenset(
        set(shared_cache_keys or ()) | output_keys | set(selected)
    )
    result = _intermediate_cache.get(factor._expr._structural_key())
    if not isinstance(result, pd.DataFrame):
        raise RuntimeError(  # noqa: TRY004 -- missing Alpha output is an executor invariant failure.
            "Alpha plan did not produce a DataFrame for the requested factor signal"
        )

    # ── 2. 读取同一 Alpha plan 输出的未对齐源序列 ──
    raw_data: pd.DataFrame = _intermediate_cache.get(
        factor._func_expr._structural_key(),
        result,
    )

    # ── 3. 保留无信息信号 ──
    # 常数信号是合法的研究结果；其 IC 应为 NaN，而不是因列被删除导致求值失败。
    # 全 NaN 信号同样交由 IC/分组测试层决定如何呈现或提示。
    if result.empty:
        raise ValueError(f"{factor}: 计算结果为空，无法计算因子值")

    # ── 4. 全部数据写入 FactorRunResult（per-session 隔离）──
    if _session is not None:
        r = _session._get_result(factor)
        r.source_table = raw_data
        r.table = result
        r.panel_timeline = panel_timeline
    else:
        # 无 session（如 CrossSectionIC 独立 evaluate）：写入 Factor 本地缓存
        factor._source_data = raw_data
        factor._data = result

    # ── 5. 收集中间因子别名索引 ──
    factor._collect_intermediates_from_cache(
        _intermediate_cache, requested=intermediate_requests
    )

    return result
