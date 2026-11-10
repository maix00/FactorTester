"""Access the currently published test configuration contracts."""

from tools.testers.settings.applications import (
    backtest_setting_registry,
    nautilus_configuration_registry,
)


def nautilus_configuration_application():
    """Return the current RunSpec-backed application, never the retired UI schema."""
    return nautilus_configuration_registry.get("group_test")


def setting_application(name: str):
    if name == "group_test":
        return nautilus_configuration_application()
    return backtest_setting_registry.get(name)
