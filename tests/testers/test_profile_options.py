from __future__ import annotations

import pytest
import subprocess
import sys
from pathlib import Path

from tools.testers.profile_options import (
    normalize_margin_execution_profile,
    normalize_performance_profile,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_profile_options_default_to_disabled() -> None:
    assert normalize_performance_profile(None) is None
    assert normalize_performance_profile(False) is None
    assert normalize_margin_execution_profile(None) is None
    assert normalize_margin_execution_profile(False) is None


def test_profile_options_normalize_supported_configuration() -> None:
    assert normalize_performance_profile({
        "kind": "cumulative_flow",
        "min_total_ms": "125.5",
    }) == {
        "kind": "cumulative_flow",
        "min_total_ms": 125.5,
    }
    assert normalize_margin_execution_profile(True) == {
        "kind": "cumulative",
        "min_total_ms": 0.0,
    }


@pytest.mark.parametrize(
    "value",
    [True, {}, {"kind": "unknown"}, {"kind": "cumulative_flow", "min_total_ms": -1}],
)
def test_invalid_performance_profile_is_rejected(value) -> None:
    with pytest.raises(ValueError):
        normalize_performance_profile(value)


@pytest.mark.parametrize("value", [{"kind": "unknown"}, {"min_total_ms": -1}])
def test_invalid_margin_execution_profile_is_rejected(value) -> None:
    with pytest.raises(ValueError):
        normalize_margin_execution_profile(value)


def test_profile_options_import_does_not_load_legacy_engine_or_settings_registry() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from tools.testers.profile_options import normalize_performance_profile; "
                "assert normalize_performance_profile(None) is None; "
                "assert 'tools.testers.backtest.settings' not in sys.modules; "
                "assert 'tools.testers.settings.applications' not in sys.modules"
            ),
        ],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
