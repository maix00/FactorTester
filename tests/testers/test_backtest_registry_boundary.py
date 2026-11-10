import importlib.util

import tools.testers.backtest.modules as backtest_modules
from tools.testers.backtest.modules.base import ExecutableModule
from tools.testers.backtest.modules.catalog import BACKTEST_MODULE_CLASSES
from tools.testers.backtest.modules import catalog as module_catalog
from tools.testers.backtest.settings.module_fields import (
    register_all_module_settings,
    register_module_field_settings,
)


def test_retired_strategy_parsers_and_module_registry_path_are_absent():
    assert not hasattr(backtest_modules, "BacktestModuleRegistry")
    assert not hasattr(backtest_modules, "GroupTestModuleRegistry")
    assert not hasattr(backtest_modules, "LongShortModuleRegistry")
    assert importlib.util.find_spec(
        "tools.testers.backtest.modules.registry"
    ) is None
    assert not hasattr(module_catalog, "GroupTestModuleRegistry")


def test_compatibility_engine_uses_one_explicit_module_catalog():
    assert BACKTEST_MODULE_CLASSES
    assert all(issubclass(cls, ExecutableModule) for cls in BACKTEST_MODULE_CLASSES)
    assert len({cls.key for cls in BACKTEST_MODULE_CLASSES}) == len(
        BACKTEST_MODULE_CLASSES
    )


def test_setting_projection_is_owned_by_the_settings_package():
    assert callable(register_all_module_settings)
    assert callable(register_module_field_settings)
    assert not hasattr(module_catalog, "register_all_module_settings")
    assert not hasattr(module_catalog, "register_module_field_settings")
