"""Source-bound column loading for Alpha factor input leaves."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from tools.data.types import DataColumn, DataColumnRef, normalize_data_column


def is_raw_bundle_column(column: DataColumnRef) -> bool:
    adjustment = dict(column.adjustment)
    return (
        adjustment.get("state") == "raw"
        and adjustment.get("method") in {None, "none"}
        and adjustment.get("direction") in {None, "none"}
        and adjustment.get("price_basis") in {None, "raw_close"}
        and adjustment.get("anchor") in {None, "none"}
    )


def realtime_input_blockers(expression: Any) -> tuple[str, ...]:
    """Only active columns in the lowered real-time graph must be raw."""
    from alpha.factor import ColumnRef, walk_expression

    blockers = []
    for node in walk_expression(expression):
        if not isinstance(node, ColumnRef):
            continue
        try:
            column = normalize_data_column(node.column)
        except (TypeError, ValueError):
            continue
        if isinstance(column, DataColumnRef):
            if not is_raw_bundle_column(column):
                blockers.append("precomputed or unspecified Bundle adjustment columns are backtest-only")
        elif column in {DataColumn.ADJUSTMENT_MUL, DataColumn.ADJUSTMENT_ADD}:
            blockers.append(f"precomputed adjustment input {column.name} is backtest-only")
    return tuple(dict.fromkeys(blockers))


def evaluate_column_input(column_ref: Any, ctx: Any) -> pd.DataFrame:
    """Load one host-owned column input and align it to the run products."""
    from tools.factors.adapters.alpha.refs import (
        _NATIVE_ADJUSTED_RAW_COLUMNS, _validate_column_execution_mode,
    )

    _validate_column_execution_mode(column_ref.column, ctx)

    if column_ref.column in _NATIVE_ADJUSTED_RAW_COLUMNS:
        raise RuntimeError(
            f"native adjusted DataColumn {column_ref.column.value} is a factor identity; "
            "resolve it to its adjustment operator before execution"
        )

    if isinstance(column_ref.column, DataColumnRef):
        cache = getattr(ctx, "cache", None)
        cache_key = ("bundle-column-ref-input", column_ref._structural_key())
        result = cache.get(cache_key) if isinstance(cache, dict) else None
        source = getattr(ctx, "source", None)
        resolver = getattr(source, "resolve_data_column_ref", None)
        if result is None and not callable(resolver):
            raise ValueError(
                "source-bound Bundle DataColumnRef requires a capability-backed "
                "resolve_data_column_ref adapter for "
                f"{column_ref.column.installation_ref}/{column_ref.column.member_id}/"
                f"{column_ref.column.column_key} on node {column_ref.column.node_id}"
            )
        if result is None:
            result = resolver(column_ref.column, context=ctx)
        if not isinstance(result, pd.DataFrame):
            raise TypeError("Bundle data column adapter must return a DataFrame")
        missing = set(ctx.products) - set(result.columns)
        if missing:
            raise ValueError(
                "Bundle data column adapter omitted requested products: "
                + ", ".join(map(str, sorted(missing, key=str)))
            )
        if isinstance(cache, dict):
            cache[cache_key] = result
        return result.reindex(columns=list(ctx.products))

    from tools.data.views.ProductDataView import ProductDataView

    products = ctx.products
    freq = ctx.freq
    source = ctx.source
    preloaded = ctx.preloaded
    column_name = column_ref.column.name

    series_dict = {}
    for p in products:
        # 优先使用预加载数据
        if preloaded is not None:
            preload_key = (p, freq.name)
            preloaded_df = preloaded.get(preload_key)
            if preloaded_df is not None and column_name in preloaded_df.columns:
                series_dict[p] = preloaded_df[column_name]
                continue

        dm: ProductDataView = getattr(p, freq.name)
        if source is not None:
            try:
                dm.set_current_source(source)
            except ValueError as e:
                raise Warning(f"ColumnRef: source {source.key} is not compatible with product {p.name} at freq {freq.name}") from e
        if dm.next_available_source() is None:
            continue  # 无可用数据源，跳过此品种
        col_name = column_name   # native raw column, e.g. 'CLOSE'

        # Native adjusted enum identities have already failed closed above;
        # this path only loads raw native columns.
        data = dm.get_and_adjust_cols(
            [col_name],
            copy=False,
            start_dt=ctx.start_dt,
            end_dt=ctx.end_dt,
            warmup_window=ctx.warmup_window,
        )
        if data.empty:
            continue
        series_dict[p] = data[col_name]

    result = pd.concat(series_dict, axis=1).sort_index(level=-1, sort_remaining=False)
    result.columns = list(series_dict.keys())
    run_result = ctx.run_result
    if (
        run_result is not None
        and isinstance(run_result.data_present_mask, pd.DataFrame)
        and run_result.data_present_mask.empty
    ):
        data_present_mask = pd.DataFrame(
            {
                product: np.asarray(result.index.isin(series.index), dtype=bool)
                for product, series in series_dict.items()
            },
            index=result.index,
            dtype=bool,
        )
        run_result.data_present_mask = data_present_mask
        run_result.data_present_all = bool(data_present_mask.to_numpy(dtype=bool).all())
    return result
