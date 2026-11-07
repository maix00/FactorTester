"""Normalize source-owned term curves at the evaluation boundary."""

from __future__ import annotations

from typing import Any

import pandas as pd

from tools.products.AdjustableTermStructure import TERM_RANK_COL


def normalize_term_curve(curve: Any) -> pd.DataFrame:
    """Return a rank-ordered detached curve for Alpha's Rust factor plan."""
    frame = curve.copy() if isinstance(curve, pd.DataFrame) else pd.DataFrame(curve)
    if frame.empty:
        return frame
    if TERM_RANK_COL in frame.columns:
        frame = frame.sort_values(TERM_RANK_COL, kind="stable")
    return frame.reset_index(drop=True)
