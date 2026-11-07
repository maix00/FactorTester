from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_group_result_metadata_does_not_import_legacy_module_registry() -> None:
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from tools.factors.tester_calc.single_factor_test.group "
                "import metadata; "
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


def test_group_research_run_import_does_not_load_page_runtime() -> None:
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from tools.factors.tester_calc.single_factor_test.group "
                "import research_run as module; "
                "assert callable(module.prepare_group_run_spec); "
                "assert not hasattr(module, 'execute_group_run_spec'); "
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


def test_group_research_run_has_no_legacy_backtest_imports() -> None:
    package = (
        REPOSITORY_ROOT / "tools/factors/tester_calc/single_factor_test/group"
        / "research_run"
    )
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
