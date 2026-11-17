"""Time bounds for frozen research Jobs."""

from __future__ import annotations

from typing import Any

import pandas as pd

from tools.data.types import DataTime


def _as_data_time(value: Any) -> DataTime | None:
    if value is None:
        return None
    if isinstance(value, DataTime):
        return value
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("Asia/Shanghai")
    return DataTime(ts=ts)


def require_run_window(
    start_dt: Any | None,
    end_dt: Any | None,
) -> tuple[DataTime, DataTime]:
    """Return one explicit, ordered run window; never consult PageRuntime."""
    start = _as_data_time(start_dt)
    end = _as_data_time(end_dt)
    missing = [
        name for name, value in (("start_date", start), ("end_date", end))
        if value is None or value.ts is None
    ]
    if missing:
        raise ValueError(f"运行时间范围缺失: {', '.join(missing)}")
    if start.sort_key() > end.sort_key():
        raise ValueError("运行时间范围错误: start_date 必须早于或等于 end_date")
    return start, end
