from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_job_run_planner_does_not_import_legacy_single_factor_module() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from server.jobs.planning import research_execution; "
                "assert 'server.modules.single_factor_test.planning' not in sys.modules; "
                "assert 'server.modules.shared.factor_evaluation_runtime' not in sys.modules"
            ),
        ],
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr
