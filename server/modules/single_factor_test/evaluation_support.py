"""Series formatting and lookup helpers for direct factor evaluation."""

from __future__ import annotations

from typing import cast

import numpy as np
import pandas as pd

from tools.data.types import finest_index


def match_product_column(table: pd.DataFrame | None, product) -> object | None:
    """Match a product column where columns may be Product objects or names."""
    if not isinstance(table, pd.DataFrame) or table.empty:
        return None
    if product in table.columns:
        return product
    target_name = getattr(product, 'name', str(product))
    target_alias = getattr(product, 'alias', target_name)
    for col in table.columns:
        col_name = getattr(col, 'name', str(col))
        col_alias = getattr(col, 'alias', col_name)
        if str(col_name) == str(target_name) or str(col_alias) == str(target_alias):
            return col
    return None


def find_factor(factors, factor_name: str | None, factor_alias: str | None):
    if factor_alias not in (None, ''):
        by_alias = next((factor for factor in factors if factor.alias == factor_alias), None)
        if by_alias is not None:
            return by_alias
    if factor_name not in (None, ''):
        return next(
            (factor for factor in factors if factor.name == factor_name or factor.alias == factor_name),
            None,
        )
    return None


def clip_series_to_session_range(series, session):
    def _get_idx(value):
        return finest_index(value.index) if isinstance(value.index, pd.MultiIndex) else value.index

    def _loc(ts, idx):
        tz = getattr(idx, 'tz', None)
        return ts.tz_localize(tz) if tz and ts.tzinfo is None else (
            ts.replace(tzinfo=None) if not tz and ts.tzinfo else ts
        )

    idx = _get_idx(series)
    if session.start_date is not None:
        series = series[idx >= _loc(pd.Timestamp(session.start_date), idx)]
        idx = _get_idx(series)
    if session.end_date is not None:
        series = series[idx <= _loc(pd.Timestamp(session.end_date), idx)]
    return series


def series_to_frontend(series, is_daily: bool):
    idx = finest_index(series.index) if isinstance(series.index, pd.MultiIndex) else series.index
    if is_daily:
        dates_out = [ts.strftime('%Y-%m-%d') for ts in idx]
    else:
        raw = cast(np.ndarray, idx.view(np.int64))
        dates_out = cast('list[int]', (raw // 10**6).tolist())
    values = [
        None if isinstance(value, float) and (pd.isna(value) or np.isinf(value)) else value
        for value in series.values.tolist()
    ]
    return dates_out, values
