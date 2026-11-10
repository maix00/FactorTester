import importlib.util

import tools.testers.backtest.modules as backtest_modules
from tools.testers.backtest.modules.base import ExecutableModule
from tools.testers.backtest.modules.catalog import BACKTEST_MODULE_CLASSES
from tools.testers.backtest.modules import catalog as module_catalog


def test_retired_strategy_parsers_and_module_registry_path_are_absent():
    assert not hasattr(backtest_modules, "BacktestModuleRegistry")
    assert not hasattr(backtest_modules, "GroupTestModuleRegistry")
    assert not hasattr(backtest_modules, "LongShortModuleRegistry")
    assert importlib.util.find_spec(
        "tools.testers.backtest.modules.registry"
    ) is None
    assert not hasattr(module_catalog, "GroupTestModuleRegistry")
    assert importlib.util.find_spec("tools.testers.backtest.applications") is None
    assert importlib.util.find_spec("tools.testers.backtest.settings") is None


def test_compatibility_engine_uses_one_explicit_module_catalog():
    assert BACKTEST_MODULE_CLASSES
    assert all(issubclass(cls, ExecutableModule) for cls in BACKTEST_MODULE_CLASSES)
    assert len({cls.key for cls in BACKTEST_MODULE_CLASSES}) == len(
        BACKTEST_MODULE_CLASSES
    )
