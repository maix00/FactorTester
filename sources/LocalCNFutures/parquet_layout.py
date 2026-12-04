"""Parquet publishing shared by LocalCNFutures data writers."""
from __future__ import annotations

import os
from uuid import uuid4
from pathlib import Path

import pandas as pd


MINUTE_ROW_GROUP_SIZE = 50_000


def write_source_parquet(
    frame: pd.DataFrame, path: str | Path, *, row_group_size: int | None = None,
) -> None:
    """Replace a published file only after the new Parquet is complete."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    output = temporary.open("xb")
    try:
        with output:
            frame.to_parquet(output, index=False, row_group_size=row_group_size)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def write_minute_parquet(frame: pd.DataFrame, path: str | Path) -> None:
    """Write minute data with row groups that support row pruning."""
    write_source_parquet(frame, path, row_group_size=MINUTE_ROW_GROUP_SIZE)
