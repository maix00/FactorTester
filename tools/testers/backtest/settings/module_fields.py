"""Project executable module fields into the legacy settings contract."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from tools.testers.backtest.modules.base import ExecutableModule
from tools.testers.backtest.modules.custom_product import (
    refresh_custom_product_field_definitions,
)
from tools.testers.backtest.modules.catalog import BACKTEST_MODULE_CLASSES


def register_module_field_settings(
    app: Any,
    module_classes: Iterable[type[ExecutableModule]],
    *,
    setting_module_keys: Mapping[type[ExecutableModule], str] | None = None,
    tab_keys: Mapping[type[ExecutableModule], str] | None = None,
    scope_policy_overrides: Mapping[str, str] | None = None,
    add_missing_modules: bool = True,
) -> None:
    """Register an application's settings from executable module fields.

    ``FieldDefinition`` is the single field-schema source. Applications may
    retain their own high-level setting modules and tabs, but must not
    duplicate module fields merely to change where they are mounted.
    """
    from tools.testers.settings.contracts import (
        ScopePolicy,
        SettingDefinition,
        SettingModule,
        SettingOption,
        TabMountPoint,
    )

    setting_module_keys = setting_module_keys or {}
    tab_keys = tab_keys or {}
    scope_policy_overrides = scope_policy_overrides or {}
    scope_map = {policy.value: policy for policy in ScopePolicy}
    for cls in sorted(module_classes, key=lambda item: getattr(item, "order", 0)):
        setting_module_key = setting_module_keys.get(cls, cls.key)
        if (
            add_missing_modules
            and getattr(cls, "fields", None)
            and setting_module_key not in app.modules
        ):
            app.register_module(SettingModule(
                key=setting_module_key,
                label=getattr(cls, "label", cls.key),
                layer="backtest",
                order=getattr(cls, "order", 100),
            ))
        for field_name, field in getattr(cls, "fields", {}).items():
            if not field.public or field_name in app.settings:
                continue
            scope = scope_map.get(
                scope_policy_overrides.get(field_name, field.scope_policy),
                ScopePolicy.OVERRIDABLE,
            )
            options = tuple(
                SettingOption(str(value), str(label))
                for value, label in field.options
            )
            tab_defaults = tuple(
                TabMountPoint(value) for value in field.tab_default_mount_points
            )
            app.register_setting(SettingDefinition(
                key=field_name,
                label=field.label or field_name,
                tab=tab_keys.get(cls, field.tab or cls.key),
                editor=field.editor or "text",
                default=field.default,
                module=setting_module_key,
                scope_policy=scope,
                options=options,
                minimum=field.minimum,
                maximum=field.maximum,
                step=field.step,
                chip_template=field.chip_template or None,
                info_overlay=field.info_overlay,
                instance_class=field.instance_class,
                help_text=field.help_text,
                serialization=dict(field.serialization or {}),
                visible_if=dict(field.visible_if or {}),
                editable_if=dict(field.editable_if or {}),
                default_if={
                    key: dict(values)
                    for key, values in (field.default_if or {}).items()
                },
                tab_label=field.tab_label,
                tab_order=field.tab_order,
                tab_layout_template=field.tab_layout_template,
                tab_default_mount_points=tab_defaults,
                tab_summary_template=field.tab_summary_template,
                tab_summary_keys=field.tab_summary_keys,
                tab_content_adapter=field.tab_content_adapter,
                tab_content_options=dict(field.tab_content_options or {}),
                adapter_managed=field.adapter_managed,
                show_chip=field.show_chip,
                execution_policy=field.execution_policy,
                value_descriptor=field.descriptor_for(field_name),
                runtime_role=field.field_spec(field_name, owner=cls.key).runtime,
            ))


def register_all_module_settings(app: Any) -> None:
    """Register every executable module's public fields for group_test."""
    from tools.testers.backtest.counterparty import apply_counterparty_profile_defaults

    refresh_custom_product_field_definitions()
    apply_counterparty_profile_defaults()
    register_module_field_settings(app, BACKTEST_MODULE_CLASSES)
