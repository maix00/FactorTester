"""Legacy in-process backtest application settings.

This module keeps the retired executor application contract available to
historical Job/config read paths. New configuration work uses the Nautilus
registry; importing ``tools.testers.settings`` must not import this module.
"""

from __future__ import annotations

from tools.testers.settings.applications import (
    ApplicationSettings, SettingsSurface, SurfaceFlow, TabMountPoint,
    register_run_fields,
)
from tools.testers.settings.registry import BacktestSettingRegistry


def group_test_settings() -> ApplicationSettings:
    """Legacy in-process backtest settings retained until semantic retirement.

    The React configuration schema uses ``nautilus_configuration_settings``;
    the existing executor and its historical contracts keep this registry
    intact until their behaviors have equivalent Alpha/Nautilus coverage.
    """
    app = ApplicationSettings("group_test")
    from tools.testers.backtest.settings import register_group_test_settings
    from tools.testers.backtest.settings.module_fields import register_all_module_settings
    register_group_test_settings(app)
    from tools.testers.settings.strategy_editor import register_strategy_editor_contract
    register_strategy_editor_contract(app)
    register_all_module_settings(app)
    register_run_fields(app, backtest=True)
    app.set_default_mounted_tabs(
        TabMountPoint.LOCAL_SETTINGS,
        ("test_template", "engine", "time"),
    )
    app.register_surface(SettingsSurface(
        "local", "本地设置", TabMountPoint.LOCAL_SETTINGS, kind="panel", order=10,
    ))
    app.register_surface(SettingsSurface(
        "groups", "策略组", TabMountPoint.GROUP_SETTINGS, kind="list", order=20,
        selection="multi", run_mode="run_all", editable=True, item_label="策略",
        content_adapter="backtest_groups",
    ))
    for flow in (
        SurfaceFlow("groups", "add_strategy", "添加策略", "create", order=0, form_tab="add-strategy"),
        SurfaceFlow("groups", "edit_strategy", "编辑", "edit", order=10, min_selected=1, max_selected=1),
        SurfaceFlow("groups", "rename_strategy", "重命名", "rename", order=15, min_selected=1, max_selected=1),
        SurfaceFlow("groups", "delete_strategy", "删除", "delete", order=20, min_selected=1,
                    button_class="btn-outline-danger"),
    ):
        app.register_flow(flow)
    return app


legacy_backtest_setting_registry = BacktestSettingRegistry()
legacy_backtest_setting_registry.register_lazy("group_test", group_test_settings)
