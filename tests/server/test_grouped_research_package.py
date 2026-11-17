from __future__ import annotations

import importlib.util
import pytest


def test_retired_grouped_result_writer_has_no_import_path() -> None:
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("server.jobs.report_outputs.grouped_research.projection")
    assert importlib.util.find_spec("server.services.nautilus_bridge.reports") is not None


def test_retired_grouped_research_planner_is_absent() -> None:
    assert importlib.util.find_spec(
        "server.jobs.planning.grouped_research"
    ) is None
    assert importlib.util.find_spec(
        "server.jobs.planning.research_execution"
    ) is not None


def test_retired_group_page_paths_are_absent() -> None:
    retired = importlib.util.find_spec("tools.factors.tester_calc")
    assert retired is None or retired.loader is None
    assert importlib.util.find_spec("server.modules.single_factor_test.group") is None
