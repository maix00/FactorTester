import pytest

from server.jobs.report_outputs.strategy_analysis import (
    STRATEGY_ANALYSIS_TABS,
    build_strategy_analysis_bundle,
    build_strategy_analysis_tab,
)


def test_strategy_analysis_is_owned_by_job_report_outputs():
    import importlib.util

    retired_modules = (
        "tools.factors.tester_calc.single_factor_test.group",
        "server.modules.single_factor_test.group",
    )
    assert all(importlib.util.find_spec(name) is None for name in retired_modules)

    from server.jobs.report_outputs import strategy_analysis

    assert not hasattr(strategy_analysis, "build_strategy_analysis_source")


def test_job_strategy_report_does_not_import_factortester_runtime() -> None:
    import subprocess
    import sys
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[3]
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from server.jobs.report_outputs.strategy_analysis import detail, monotonicity; "
                "assert 'tools.factors.adapters.alpha.evaluation.session' not in sys.modules"
            ),
        ],
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr


@pytest.fixture
def historical_source():
    utc_stamps = ("2024-01-01T00:00:00+00:00", "2024-01-02T00:00:00+00:00")
    return {
        "artifact_version": 1,
        "strategies": {
            "strategy-0": {
                "identity": {
                    "group_index": 0, "product_path_selection_id": "products-a",
                    "strategy_configuration_id": "config-a",
                },
                "result_group": {
                    "metrics_key": "strategy-0",
                    "timestamps": [1704067200000, 1704153600000],
                    "total_equity": [100.0, 102.0],
                },
                "position_curve": {stamp: {"CU.SHF": 1.0} for stamp in utc_stamps},
                "notional_curve": {stamp: {"CU.SHF": 100.0} for stamp in utc_stamps},
                "fill_turnover": {"average": 0.25, "observations": 2},
            },
            "strategy-1": {
                "identity": {
                    "group_index": 1, "product_path_selection_id": "products-a",
                    "strategy_configuration_id": "config-a",
                },
                "equity_curve": dict(zip(utc_stamps, (100.0, 99.0))),
            },
            "strategy-other": {
                "identity": {
                    "group_index": 0, "product_path_selection_id": "products-b",
                    "strategy_configuration_id": "config-a",
                },
                "equity_curve": dict(zip(utc_stamps, (100.0, 120.0))),
            },
        },
        "metrics": {"strategy-0": {"Total Return": 0.02}},
    }


def test_strategy_analysis_tab_returns_requested_payload(historical_source):
    result = build_strategy_analysis_tab(historical_source, {
        "analysis_tab": "distribution", "strategy_id": "strategy-0",
    })

    assert set(result) == {"distribution"}
    assert result["distribution"]["period_count"] == 2


def test_strategy_analysis_bundle_fills_every_registered_strategy_tab(historical_source):
    bundle = build_strategy_analysis_bundle(historical_source, {"strategy_id": "strategy-0"})

    assert set(bundle) == STRATEGY_ANALYSIS_TABS
    assert all(isinstance(bundle[tab], dict) and bundle[tab] for tab in STRATEGY_ANALYSIS_TABS)
    assert bundle["overview"]["summary"]["Total Return"] == 0.02
    assert bundle["membership"]["entry_frequency"]
    assert bundle["products"]["product_analysis"]["rows"]
    assert bundle["tradability"]["tradability_analysis"]["avg_trade_notional_ratio"] == 0.25


def test_strategy_ranking_uses_configuration_and_product_selection(historical_source):
    result = build_strategy_analysis_tab(historical_source, {
        "analysis_tab": "ranking",
        "strategy_configuration_id": "config-a",
        "product_path_selection_id": "products-a",
    })

    assert result["comparable_period_count"] == 2
    assert result["top_bottom"]["mean_spread"] == pytest.approx(0.015)
