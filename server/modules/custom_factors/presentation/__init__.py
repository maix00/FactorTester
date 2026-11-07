"""Presentation adapters for custom factor definitions."""

from .expression_facts import fixed_column_refs
from .operator_catalog import operator_category, operator_groups, visual_composite_key
from .visual_graph import factor_expr_to_visual_graph

__all__ = [
    "fixed_column_refs", "operator_category", "operator_groups",
    "factor_expr_to_visual_graph", "visual_composite_key",
]
