from tools.data.modules.registry import ModuleRegistry
from tools.testers.backtest import modules as backtest_modules
from tools.testers.backtest.modules import (
    GroupTestModuleRegistry,
    LongShortModuleRegistry,
)
from tools.testers.backtest.modules import registry as module_registry
from tools.testers.backtest.settings.module_fields import (
    register_all_module_settings,
    register_module_field_settings,
)


def test_strategy_registries_only_expose_shared_module_and_strategy_apis():
    assert not hasattr(backtest_modules, "BacktestModuleRegistry")

    for registry_type in (GroupTestModuleRegistry, LongShortModuleRegistry):
        registry = registry_type()
        assert issubclass(registry_type, ModuleRegistry)
        assert registry.module_keys
        for retired_ui_api in (
            "get_app",
            "manifest",
            "tab_manifest",
            "setting_keys_for_module",
            "setting_values_for_strategy",
        ):
            assert not hasattr(registry, retired_ui_api)


def test_group_and_long_short_strategy_normalization_remains_available():
    group = GroupTestModuleRegistry().parse_strategy(
        {"group_id": "g-1", "group_name": "Group 1"}
    )
    assert group["strategy_id"] == "g-1"
    assert group["display_name"] == "Group 1"
    assert group["strategy_kind"] == "group"

    long_short = LongShortModuleRegistry().parse_strategy(
        {"strategy_id": "long-short:1", "display_name": "Long / Short"}
    )
    assert long_short["strategy_id"] == "long-short:1"
    assert long_short["display_name"] == "Long / Short"
    assert long_short["strategy_kind"] == "long_short"


def test_setting_projection_is_owned_by_the_settings_package():
    assert callable(register_all_module_settings)
    assert callable(register_module_field_settings)
    assert not hasattr(module_registry, "register_all_module_settings")
    assert not hasattr(module_registry, "register_module_field_settings")
