"""Access the currently published test configuration contracts."""

from tools.testers.settings.applications import (
    analysis_settings_registry,
    nautilus_configuration_registry,
)


def group_test_application():
    """Return the current Nautilus-backed group-test settings contract."""
    return nautilus_configuration_registry.get("group_test")


def setting_application(name: str):
    if name == "group_test":
        return group_test_application()
    return analysis_settings_registry.get(name)
