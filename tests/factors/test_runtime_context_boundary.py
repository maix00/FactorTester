from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_factor_family_import_does_not_load_the_evaluation_runtime() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from tools.factors.FactorFamily import FactorFamily; "
                "assert 'tools.factors.adapters.alpha.evaluation.session' not in sys.modules"
            ),
        ],
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr


def test_evaluation_context_vars_are_shared_without_loading_the_session() -> None:
    from contextvars import ContextVar

    from tools.factors.runtime_context import (
        _active_evaluation_session,
        _active_user_prefix,
    )

    assert isinstance(_active_evaluation_session, ContextVar)
    assert isinstance(_active_user_prefix, ContextVar)
