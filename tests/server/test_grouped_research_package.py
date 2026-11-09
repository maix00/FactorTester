from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_grouped_result_metadata_is_owned_by_job_reports() -> None:
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from server.jobs.report_outputs.grouped_research import metadata; "
                "assert 'Total Return' in metadata.GROUP_TEST_METRICS_META['cn']; "
                "assert 'tools.testers.backtest.modules.registry' not in sys.modules"
            ),
        ],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr


def test_retired_grouped_research_planner_is_absent() -> None:
    assert importlib.util.find_spec(
        "server.jobs.planning.grouped_research"
    ) is None
    assert importlib.util.find_spec(
        "server.jobs.planning.research_execution"
    ) is not None


def test_retired_group_page_paths_are_absent() -> None:
    assert importlib.util.find_spec(
        "tools.factors.tester_calc.single_factor_test.group"
    ) is None
    assert importlib.util.find_spec("server.modules.single_factor_test.group") is None
