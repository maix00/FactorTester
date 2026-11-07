"""Presentation adapters for custom factor definitions."""

from .expression_facts import fixed_column_refs
from .operator_catalog import operator_category, operator_groups, visual_composite_key

__all__ = [
    "fixed_column_refs", "operator_category", "operator_groups",
    "visual_composite_key",
]
