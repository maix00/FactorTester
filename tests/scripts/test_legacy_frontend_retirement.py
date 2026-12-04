from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_shared_legacy_frontend_fixture_bag_is_retired() -> None:
    assert not (ROOT / "tests" / "scripts" / "fixtures").exists()


def test_legacy_frontend_contract_tests_are_retired_with_their_modules() -> None:
    from scripts.select_affected_tests import RETIRED_LEGACY_FRONTEND_TEST_PATHS

    assert all(not (ROOT / path).exists() for path in RETIRED_LEGACY_FRONTEND_TEST_PATHS)


def test_replacement_react_and_artifact_contracts_remain() -> None:
    replacements = (
        "web/app/src/object-reference.test.ts",
        "web/app/src/frozen-run-spec-model.test.ts",
        "web/app/src/artifacts.test.ts",
        "tests/scripts/test_frozen_run_spec_browser.py",
        "tests/scripts/test_worktree_manager_artifact_transfer_access.py",
        "tests/scripts/test_dockview_overflow_browser.py",
    )
    assert all((ROOT / path).is_file() for path in replacements)


def test_legacy_template_presentation_package_is_retired() -> None:
    assert not list((ROOT / "server" / "modules" / "templates").glob("*.py"))
    assert (ROOT / "web" / "app" / "src" / "configuration" / "templates.tsx").is_file()


def test_retired_screening_client_helper_has_current_whole_page_replacement():
    assert not (ROOT / "scripts/test/verify_screening_legacy_client.js").exists()
    assert (ROOT / "tests/scripts/test_screening_workbench_browser.py").is_file()
