"""Tester setting schemas and resolution — shared across all test applications."""

from .applications import backtest_setting_registry
from .contracts import RunFieldDefinition, SettingScope, TabMountPoint
from .resolver import resolve_group_settings
from tools.testers.field_spec import FieldRules, FieldSpec, ValueDescriptor

__all__ = [
    "SettingScope",
    "RunFieldDefinition",
    "FieldSpec",
    "FieldRules",
    "ValueDescriptor",
    "TabMountPoint",
    "backtest_setting_registry",
    "resolve_group_settings",
]
