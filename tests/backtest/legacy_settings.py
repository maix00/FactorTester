"""Settings access for tests that still exercise the retired executor."""

from tools.testers.backtest.applications import legacy_backtest_setting_registry
from tools.testers.settings import backtest_setting_registry


def group_test_application():
    return legacy_backtest_setting_registry.get("group_test")


def setting_application(name: str):
    if name == "group_test":
        return group_test_application()
    return backtest_setting_registry.get(name)
