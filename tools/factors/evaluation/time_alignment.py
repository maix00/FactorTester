"""Timestamp helpers shared by factor-evaluation analyses."""

from __future__ import annotations

from typing import Any

from tools.data.types.time_index import signal_time_value


def align_timestamp_to_reference(lhs: Any, rhs: Any) -> Any:
    """Align ``lhs`` timezone representation with ``rhs`` when both are times."""
    import pandas as pd

    rhs = signal_time_value(rhs)
    if not isinstance(rhs, pd.Timestamp):
        try:
            rhs = pd.Timestamp(rhs)
        except Exception:
            return lhs
    if isinstance(lhs, pd.Timestamp) and isinstance(rhs, pd.Timestamp):
        if lhs.tzinfo is None and rhs.tzinfo is not None:
            return lhs.tz_localize(rhs.tz)
        if lhs.tzinfo is not None and rhs.tzinfo is None:
            return lhs.tz_localize(None)
        if lhs.tzinfo is not None and rhs.tzinfo is not None:
            return lhs.tz_convert(rhs.tz)
    return lhs
