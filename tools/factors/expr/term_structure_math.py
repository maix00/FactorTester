"""Normalize source-owned term-structure curves for Alpha's Rust factor plan."""

from __future__ import annotations

from typing import Any

import pandas as pd

from tools.products.AdjustableTermStructure import (
    TERM_RANK_COL,
)

PAIR_TERM_STRUCTURE_OPS = frozenset({
    "term_spread",
    "term_ratio",
    "term_log_ratio",
    "term_contango",
    "term_carry_annualized",
    "term_slope_segment",
})
DEPTH_TERM_STRUCTURE_OPS = frozenset({"term_slope", "term_curvature"})
RANK_TERM_STRUCTURE_OPS = frozenset({"term_rank_value"})


def normalize_term_curve(curve: Any) -> pd.DataFrame:
    if isinstance(curve, pd.DataFrame):
        frame = curve.copy()
    else:
        frame = pd.DataFrame(curve)
    if frame.empty:
        return frame
    if TERM_RANK_COL in frame.columns:
        frame = frame.sort_values(TERM_RANK_COL)
    return frame.reset_index(drop=True)
