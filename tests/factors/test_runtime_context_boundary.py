from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_factor_family_import_does_not_load_legacy_tester() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from tools.factors.FactorFamily import FactorFamily; "
                "assert 'tools.factors.FactorTester' not in sys.modules"
            ),
        ],
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr


def test_factor_tester_compatibility_context_uses_shared_contextvars() -> None:
    from tools.factors.FactorTester import _active_tester, _active_user_prefix
    from tools.factors.runtime_context import (
        _active_tester as shared_active_tester,
        _active_user_prefix as shared_active_user_prefix,
    )

    assert _active_tester is shared_active_tester
    assert _active_user_prefix is shared_active_user_prefix
