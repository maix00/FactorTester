from __future__ import annotations

import ast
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


def test_grouped_research_planning_does_not_load_execution_or_page_runtime() -> None:
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from server.jobs.planning import grouped_research as module; "
                "assert callable(module.prepare_group_run_spec); "
                "assert 'tools.testers.backtest.engines.native.backtester' "
                "not in sys.modules; "
                "assert 'flask' not in sys.modules; "
                "assert 'server.jobs.report_outputs' not in sys.modules; "
                "assert 'server.services.page_runtime' not in sys.modules"
            ),
        ],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr


def test_grouped_research_planning_has_no_legacy_backtest_imports() -> None:
    package = REPOSITORY_ROOT / "server/jobs/planning/grouped_research"
    for source_path in package.glob("*.py"):
        tree = ast.parse(
            source_path.read_text(encoding="utf-8"), filename=str(source_path),
        )
        imported = {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        imported.update(
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        )
        assert not any(
            module.startswith("tools.testers.backtest") for module in imported
        ), source_path


def test_retired_group_page_paths_are_absent() -> None:
    assert importlib.util.find_spec(
        "tools.factors.tester_calc.single_factor_test.group"
    ) is None
    assert importlib.util.find_spec("server.modules.single_factor_test.group") is None
