"""The active settings package must not load the retired backtest executor."""

from __future__ import annotations

import subprocess
import sys


def test_settings_package_does_not_import_retired_backtest_executor():
    code = (
        "import sys, tools.testers.settings\n"
        "bad = sorted(m for m in sys.modules if m.startswith('tools.testers.backtest'))\n"
        "assert not bad, bad\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr


def test_legacy_group_test_application_is_materialized_on_demand():
    from tools.testers.settings import backtest_setting_registry

    application = backtest_setting_registry.get("group_test")

    assert application.application == "group_test"
    assert application.settings
    assert application.tabs
