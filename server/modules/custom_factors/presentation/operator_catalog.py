"""Static authoring metadata for the custom factor visual editor."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

_CATALOG_PATH = Path(__file__).with_name("operator_catalog.json")
_OPERATOR_GROUPS: list[dict[str, Any]] = json.loads(
    _CATALOG_PATH.read_text(encoding="utf-8"),
)
_COMPOSITE_KEYS = {
    "add": "+",
    "sub": "-",
    "mul": "*",
    "div": "/",
    "pow": "**",
    "gt": ">",
    "lt": "<",
    "ge": ">=",
    "le": "<=",
    "eq": "==",
    "ne": "!=",
    "and": "&",
    "or": "|",
    "not": "~",
    "neg": "neg",
    "abs": "abs",
    "log": "log",
    "sqrt": "sqrt",
    "tanh": "tanh",
    "sign": "sign",
    "bimax": "max",
    "bimin": "min",
    "max": "expr_max",
    "min": "expr_min",
}
_OPERATOR_CATEGORIES = {
    **dict.fromkeys(("~", "neg", "abs", "log", "sqrt", "tanh", "sign"), "arithUnary"),
    "expr_max": "arithVariadic",
    "expr_min": "arithVariadic",
    **dict.fromkeys(
        (
            "term_spread",
            "term_ratio",
            "term_slope",
            "term_carry_annualized",
            "term_log_ratio",
            "term_contango",
            "term_curvature",
            "term_slope_segment",
            "term_rank_value",
        ),
        "termStructure",
    ),
}


def operator_groups() -> list[dict[str, Any]]:
    """Return a detached catalog so request consumers cannot mutate shared state."""
    return deepcopy(_OPERATOR_GROUPS)


def visual_composite_key(op: str) -> str:
    """Map an Alpha composite operation to the editor's stable node key."""
    return _COMPOSITE_KEYS.get(op, op)


def operator_category(key: str, default: str = "arithBinary") -> str:
    """Return the editor category for a visual node key."""
    return _OPERATOR_CATEGORIES.get(key, default)
