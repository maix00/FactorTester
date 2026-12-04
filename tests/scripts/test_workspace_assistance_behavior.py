"""Run browser-state contracts in the standard regression suite."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("fixture", [
    "test_page_assistance_workspace.js",
    "test_report_live_updates.js",
])
def test_workspace_behavior(fixture: str, tmp_path) -> None:
    # Preserve both retired suite IDs while exercising their current React replacements.
    if fixture == "test_report_live_updates.js":
        from tests.scripts.react_report_live_updates import check_react_report_reader_live_updates
        check_react_report_reader_live_updates(tmp_path)
        targets = ["web/app/src/report-live-index.test.ts", "web/app/src/report-export.test.ts"]
    else:
        from tests.scripts.react_page_assistance import check_react_page_assistance
        check_react_page_assistance(tmp_path)
        targets = ["web/app/src/assisted-page-documents.test.ts", "web/app/src/assistant-workspace.test.ts",
                   "web/app/src/assistant-context-publisher.test.ts"]
    result = subprocess.run(
        ["node", "--test", *targets],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr or result.stdout
