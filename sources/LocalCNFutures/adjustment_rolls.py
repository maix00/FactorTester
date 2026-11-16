"""Read the GenerateMain transition inputs for this Bundle's continuous data."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

import pandas as pd

_COLUMNS = [
    "PRODUCT", "STARTDATE", "ENDDATE", "BACKWARD_BASE_DATE", "END_CLOSE", "PREV_CLOSE",
]


def read_adjustment_rolls(
    windows: Mapping[Any, tuple[date, date]], *, policy: dict,
) -> dict | None:
    """Bind one continuous history per product, retaining its original anchor."""
    import pyarrow.dataset as ds

    from sources.LocalCNFutures import ROLLER_INFO_PATH
    from traderesearch_data.nautilus import ContinuousAdjustmentPolicy

    wanted = (
        ContinuousAdjustmentPolicy.causal()
        if policy.get("direction") == "backward" else ContinuousAdjustmentPolicy.default()
    ).manifest()
    if {key: value for key, value in policy.items() if key != "reuse_source_data"} != wanted:
        return None

    names = {product.name: product for product in windows}
    if len(names) != len(windows):
        raise ValueError("continuous adjustment products must have distinct source names")
    rows = ds.dataset(ROLLER_INFO_PATH, format="parquet").to_table(
        columns=_COLUMNS, filter=ds.field("PRODUCT").isin(tuple(names)),
        use_threads=False,
    ).to_pandas()
    groups = {name: group for name, group in rows.groupby("PRODUCT", sort=False)}
    result = {}
    for name, product in names.items():
        start, end = map(pd.Timestamp, windows[product])
        group = groups.get(name)
        if group is None:
            raise ValueError(f"LocalCNFutures has no roll history for {name}")
        group = group.sort_values("STARTDATE")
        active = group[group.STARTDATE.le(end) & group.ENDDATE.ge(start)]
        bases = active.BACKWARD_BASE_DATE.unique()
        if len(bases) != 1 or pd.isna(bases[0]) or active.END_CLOSE.isna().any():
            raise ValueError(f"LocalCNFutures has no single roll chain for {name} in the requested window")
        chain = group[group.BACKWARD_BASE_DATE.eq(bases[0]) & group.END_CLOSE.notna()]
        if (
            chain.empty or chain.STARTDATE.iloc[0] > start or chain.ENDDATE.iloc[-1] < end
            or (chain.STARTDATE.iloc[1:].to_numpy() <= chain.ENDDATE.iloc[:-1].to_numpy()).any()
        ):
            raise ValueError(f"LocalCNFutures roll history has incomplete or overlapping coverage for {name}")
        result[product] = tuple(
            (effective.date(), float(old_close), float(new_previous))
            for effective, old_close, new_previous in zip(
                chain.STARTDATE.iloc[1:], chain.END_CLOSE.iloc[:-1],
                chain.PREV_CLOSE.iloc[1:], strict=True,
            )
        )
    return result
