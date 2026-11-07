from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_job_dispatch_import_does_not_load_legacy_runner_path() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from server.jobs.dispatch import research_runners; "
                "assert 'server.modules.single_factor_test.process_runners' not in sys.modules"
            ),
        ],
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr
