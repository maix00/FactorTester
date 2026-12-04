"""Read the GenerateMain transition inputs for this Bundle's continuous data."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from datetime import date
from typing import Any

import pandas as pd

_COLUMNS = [
    "PRODUCT", "STARTDATE", "ENDDATE", "BACKWARD_BASE_DATE", "END_CLOSE", "PREV_CLOSE",
]


def adjustment_roll_revision() -> str | None:
    from sources.LocalCNFutures import ROLLER_INFO_PATH

    try:
        with open(ROLLER_INFO_PATH, "rb") as infile:
            return hashlib.file_digest(infile, "sha256").hexdigest()
    except FileNotFoundError:
        return None


def read_adjustment_rolls(
    windows: Mapping[Any, tuple[date, date]], *, policy: dict,
    expected_revision: str | None = None,
) -> dict | None:
    """Bind one continuous history per product, retaining its original anchor."""
    import pyarrow.parquet as parquet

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
    with open(ROLLER_INFO_PATH, "rb") as infile:
        before = os.fstat(infile.fileno())
        if expected_revision is not None:
            actual_revision = hashlib.file_digest(infile, "sha256").hexdigest()
            if actual_revision != expected_revision:
                raise ValueError("LocalCNFutures roll source revision changed after planning")
            infile.seek(0)
        rows = parquet.read_table(
            infile, columns=_COLUMNS, filters=[("PRODUCT", "in", list(names))],
            use_threads=False,
        ).to_pandas()
        after = os.fstat(infile.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError("LocalCNFutures roll source changed during read")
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
