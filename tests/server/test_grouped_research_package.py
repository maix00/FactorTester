from __future__ import annotations

import importlib.util


def test_retired_grouped_result_labels_are_not_a_second_report_catalog() -> None:
    assert importlib.util.find_spec(
        "server.jobs.report_outputs.grouped_research.metadata"
    ) is None
    assert importlib.util.find_spec("nautilus_trader.analysis") is not None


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
