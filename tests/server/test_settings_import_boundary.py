"""The active settings package must not load the retired backtest executor."""

from __future__ import annotations

import subprocess
import sys


def test_settings_package_does_not_import_retired_backtest_executor():
    code = (
        "import importlib.util, sys, tools.testers.settings\n"
        "bad = sorted(m for m in sys.modules if m.startswith('tools.testers.backtest'))\n"
        "assert not bad, bad\n"
        "assert not hasattr(tools.testers.settings, 'resolve_group_settings')\n"
        "assert importlib.util.find_spec('tools.testers.settings.resolver') is None\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr


def test_group_test_application_uses_the_nautilus_registry_without_old_runtime():
    code = (
        "import sys, tools.testers.settings.registry as registry\n"
        "from tools.testers.settings import analysis_settings_registry\n"
        "from tools.testers.settings.applications import nautilus_configuration_registry\n"
        "application = nautilus_configuration_registry.get('group_test')\n"
        "assert application.application == 'group_test'\n"
        "assert application.settings and application.tabs\n"
        "assert 'group_test' not in analysis_settings_registry._applications\n"
        "assert 'group_test' in nautilus_configuration_registry._applications\n"
        "assert not hasattr(registry, 'BacktestSettingRegistry')\n"
        "bad = sorted(m for m in sys.modules if m.startswith('tools.testers.backtest'))\n"
        "assert not bad, bad\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
