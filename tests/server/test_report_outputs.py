import json

import pytest

from server.jobs.report_outputs import (
    build_report_artifacts,
    normalize_output_requests,
    output_capabilities,
    output_declarations,
    output_requests_for_analysis,
    output_requests_for_artifacts,
    result_retention_mode_for,
    validate_output_requests,
    validate_test_output_requests,
)
from server.jobs.report_outputs.ic_definitions import IC_OUTPUT_DEFINITIONS


def test_output_capabilities_and_aliases_are_declared() -> None:
    names = {item["name"] for item in output_capabilities()}
    assert {
        "backtest_fills", "backtest_account", "backtest_factor_series",
        "ic_holding_half_life",
    } <= names
    assert normalize_output_requests(["equity", "fees_detail", {"name": "margin"}]) == [
        "equity_curve", "fee_detail", "margin_detail",
    ]
    assert normalize_output_requests(["holding_half_life"]) == ["ic_holding_half_life"]
    capabilities = {item["name"]: item for item in output_capabilities()}
    assert capabilities["factor_series_values"]["before_run"] is True
    assert capabilities["factor_series_values"]["after_run"] is False
    assert set(capabilities["factor_series_values"]["analyses"]) == {
        "factor_evaluation", "ic",
    }
    assert capabilities["ic_holding_half_life"]["formats"] == ["svg", "json"]
    assert "ic_holding_half_life_data" in capabilities["ic_holding_half_life"]["artifacts"]
    assert capabilities["ic_statistics"]["artifacts"] == [
        "ic_statistics_csv", "ic_statistics_data", "ic_statistics_receipt",
    ]
    assert capabilities["backtest_orders"]["artifacts"] == ["orders.csv", "orders.csv.gz"]
    assert {"group_research_detail", "equity_curve", "order_detail", "turnover_detail"}.isdisjoint(names)
    declarations = output_declarations(["equity", "fees"])
    assert [(item["presentation"], item["viewer"]) for item in declarations] == [
        ("chart", "equity_curve"), ("table", "data_table"),
    ]
    assert declarations[0]["artifacts"][0] == "equity_curve_report"
    assert declarations[0]["canonical_artifact"] == "equity_curve_data"
    assert declarations[0]["rendition_artifacts"] == ["equity_curve_report"]
    assert declarations[0]["receipt_artifact"] == "equity_curve_receipt"
    assert declarations[0]["result_surface"] == "time_series"
    assert declarations[0]["result_view"] == "equity"
    assert declarations[0]["supplemental_bundle"] == "time_series"
    assert "equity_curve_data_receipt" not in declarations[0]["artifacts"]
    assert "fee_detail_data" in declarations[1]["artifacts"]


def test_retired_backtest_requests_still_describe_frozen_artifacts() -> None:
    historical = ["equity_curve", "order_detail", "turnover_detail", "margin_detail"]
    assert normalize_output_requests(historical) == historical
    declarations = output_declarations(historical)
    assert all(not item["before_run"] and not item["after_run"] for item in declarations)
    assert [item["canonical_artifact"] for item in declarations] == [
        "equity_curve_data", "order_detail_data", "turnover_detail_data", "margin_detail_data",
    ]
    margin = declarations[-1]
    assert {item["name"] for item in margin["required_sources"]} == {
        "result", "group_execution",
    }
    assert margin["result_retention_mode"] == "full"
    assert result_retention_mode_for(["margin_detail"]) == "summary"
    assert result_retention_mode_for(["margin_detail"], requested="full") == "full"


def test_every_test_page_output_picker_has_compatible_candidates() -> None:
    from tools.testers.settings.applications import (
        analysis_settings_registry,
        nautilus_configuration_registry,
    )

    analysis_by_application = {
        "group_test": "backtest",
        "ic_test": "ic",
        "factor_evaluation": "factor_evaluation",
        "factor_type_analysis": "factor_type_analysis",
    }
    capabilities = output_capabilities()
    for application, analysis in analysis_by_application.items():
        registry = (
            nautilus_configuration_registry
            if application == "group_test"
            else analysis_settings_registry
        )
        manifest = registry.get(application).manifest()
        has_picker = any(
            field["key"] == "output_requests"
            for field in manifest["run_fields"]
        )
        candidates = [
            item for item in capabilities
            if item.get("before_run") is True
            and analysis in (item.get("analyses") or [])
        ]
        assert has_picker == bool(candidates), (application, candidates)
        for item in candidates:
            assert validate_output_requests([item["name"]], [analysis]) == [item["name"]]




def test_ic_statistics_columns_follow_semantic_order() -> None:
    from server.jobs.report_outputs.builders import ordered_ic_statistics_columns

    columns = ordered_ic_statistics_columns([{
        "t_stat_hac": 2.0,
        "factor_alias": "F",
        "forward_return_horizon": "DAY1",
        "mean_ic": 0.1,
        "entry_delay_bars": 0,
        "factor_ref": "ref",
        "n_signal_observations": 10,
    }])
    assert columns[:7] == [
        "factor_alias", "factor_ref", "forward_return_horizon",
        "entry_delay_bars", "n_signal_observations", "mean_ic", "t_stat_hac",
    ]


def test_ic_quantile_portfolio_rows_keep_portfolio_units_separate() -> None:
    from server.jobs.report_outputs.ic import quantile_portfolio_statistics_rows

    result = {
        "factors": [{
            "factor_alias": "ROC", "factor_ref": "factor:v2:C_hxmG_kcqe_YUpCZtfvY7cvSxHKmqFz1vC8-DpM0hY",
            "ic_method": "rank", "primary_forward_return_horizon": "DAY1",
            "primary_entry_delay_bars": 0,
            "ic_statistics": {
                "quantile_portfolio_statistics": {
                    "status": "computed", "group_count": 2, "product_count": 4,
                    "initial_capital": 1.0, "capital_normalization": "unit_equity_decimal",
                    "target_margin_utilization": 0.3,
                    "modes": {"no_fee": {
                        "groups": [{"group_index": 0, "metrics": {
                            "Total Return": 1.0, "Avg Turnover": 0.2,
                        }}],
                        "long_short": {"metrics": {"Total Return": 2.0}},
                        "monotonicity": {"top_bottom": {"mean_spread": 0.01}},
                        "turnover_proxy": 0.4,
                        "long_short_turnover_proxy": 0.5,
                    }},
                    "turnover_semantics": "target-weight proxy",
                    "metric_semantics": [{"name": "Total Return"}],
                },
            },
        }],
    }
    rows = quantile_portfolio_statistics_rows(result)
    assert [row["portfolio_kind"] for row in rows] == ["group", "long_short"]
    assert rows[0]["avg_turnover"] == 0.2
    assert "metric_semantics" not in rows[0]


def test_ic_quantile_portfolio_rows_include_non_primary_horizon_variants() -> None:
    from server.jobs.report_outputs.ic import quantile_portfolio_statistics_rows

    primary = {
        "status": "computed",
        "group_count": 2,
        "product_count": 4,
        "initial_capital": 1.0,
        "capital_normalization": "unit_equity_decimal",
        "modes": {"no_fee": {"groups": [{"group_index": 0, "metrics": {"Total Return": 1.0}}]}},
    }
    secondary = {
        "status": "computed",
        "source_scope": "forward_return_panel",
        "modes": {"no_fee": {"groups": [{"group_index": 0, "metrics": {"Total Return": 2.0}}]}},
    }
    rows = quantile_portfolio_statistics_rows({
        "factors": [{
            "factor_alias": "ROC",
            "factor_ref": "factor:v2:C_hxmG_kcqe_YUpCZtfvY7cvSxHKmqFz1vC8-DpM0hY",
            "ic_method": "rank",
            "primary_forward_return_horizon": "DAY1",
            "primary_entry_delay_bars": 0,
            "ic_statistics": {
                "quantile_portfolio_statistics": {
                    **primary,
                    "by_forward_horizon": {"MIN3": {"1": secondary}},
                },
            },
        }],
    })
    assert {(row["forward_return_horizon"], row["entry_delay_bars"]) for row in rows} == {
        ("DAY1", 0), ("MIN3", 1),
    }
    assert next(row for row in rows if row["forward_return_horizon"] == "MIN3")["source_scope"] == "forward_return_panel"


def test_historical_artifact_declarations_do_not_dispatch_a_builder():
    assert output_declarations(["equity_curve"])[0]["canonical_artifact"] == "equity_curve_data"
    with pytest.raises(ValueError, match="unregistered derived outputs: equity_curve"):
        build_report_artifacts({}, requested=["equity_curve"])


def test_report_builder_emits_monotonic_output_progress() -> None:
    observed = []

    build_report_artifacts(
        {},
        requested=["ic_statistics", "ic_period_diagnostics", "ic_autocorrelation"],
        progress=lambda completed, total, name: observed.append(
            (completed, total, name),
        ),
    )

    assert observed == [
        (1, 3, "ic_statistics"),
        (2, 3, "ic_period_diagnostics"),
        (3, 3, "ic_autocorrelation"),
    ]


def test_requested_ic_outputs_include_series_and_statistics() -> None:
    factor_ref = "factor:v2:" + "a" * 43
    result = {
        "success": True,
        "forward_horizon_sampling": {
            "mode": "scale_aware", "source": "request",
            "resolved_horizons": ["MIN1", "MIN5", "DAY1"],
        },
        "factors": [{
            "factor_alias": "MmRateOfChg|P:CA|N:20d|$F:1d",
            "factor_ref": factor_ref,
            "ic_method": "rank",
            "primary_forward_return_horizon": "DAY1",
            "ic_series_by_forward_horizon": [{
                "horizon": "DAY1",
                "entry_delay_bars": 0,
                "dates": ["2024-01-02", "2024-01-03"],
                "values": [0.2, 0.4],
            }],
            "ic_stats_by_forward_horizon": {
                "DAY1": {"0": {"mean": 0.3, "std": 0.1, "IR": 3.0, "t_stat": 4.0}},
                "DAY2": {"0": {"mean": 0.2, "std": 0.12, "IR": 1.7, "t_stat": 2.2}},
            },
            "period_diagnostics": {
                "schema": "ic-period-diagnostics-v1",
                "periods": {
                    "month": {
                        "rule": "month",
                        "min_signal_observations": 2,
                        "min_periods": 3,
                        "n_periods_total": 1,
                        "n_periods_estimable": 1,
                        "n_periods_hac_estimable": 1,
                        "period_estimability_status": "not_estimable",
                        "periods": [{
                            "period_start": "2024-01-01T00:00:00",
                            "period_estimable": True,
                            "hac_estimable": True,
                            "n_signal_observations": 2,
                            "mean_ic": 0.3,
                            "std_ic": 0.1,
                            "icir_signal": 3.0,
                            "t_stat_hac": 2.0,
                            "ci95_hac_lower": 0.01,
                            "ci95_hac_upper": 0.59,
                            "hac_status": "estimable",
                            "direction_rate": 1.0,
                            "positive_ic_rate": 1.0,
                            "effective_n_capped": 2,
                            "ic_series_acf1": 0.1,
                        }],
                    },
                },
            },
        }],
    }

    artifacts = build_report_artifacts(
        result,
        requested=["ic_series", "ic_statistics", "ic_statistics_summary", "ic_period_diagnostics"],
        job_id="job-123",
    )

    names = {item.name for item in artifacts}
    assert names == {
        "ic_series_report", "ic_series_data",
        "ic_statistics_csv", "ic_statistics_data",
        "ic_statistics_summary_csv", "ic_statistics_summary_data",
        "ic_period_diagnostics_csv", "ic_period_diagnostics_data",
    }
    ic_svg = next(
        item.raw for item in artifacts if item.name == "ic_series_report"
    ).decode("utf-8")
    assert "初始金额" not in ic_svg
    capabilities = {item["name"]: item for item in output_capabilities()}
    assert capabilities["ic_series"]["analyses"] == ["ic"]
    assert capabilities["ic_statistics"]["presentation"] == "table"
    payloads = {
        item.name: json.loads(item.raw)
        for item in artifacts if item.extension == "json"
    }
    assert payloads["ic_series_data"]["series"][0]["factor_ref"] == factor_ref
    assert payloads["ic_statistics_data"]["rows"][0]["factor_ref"] == factor_ref
    summary = payloads["ic_statistics_summary_data"]
    assert summary["artifact_kind"] == "ic_statistics_summary"
    assert summary["artifact_role"] == "report_table"
    assert summary["columns"] == [
        "factor", "experiment", "entry_delay_bars",
        "primary_forward_return_horizon", "n_horizons",
        "n_signal_observations_primary", "mean_ic_primary", "std_ic_primary",
        "icir_signal_primary", "t_stat_hac_primary", "ci95_hac_lower_primary",
        "ci95_hac_upper_primary", "hac_status_primary", "direction_rate_primary",
        "positive_ic_rate_primary", "effective_n_capped_primary",
        "ic_series_acf1_primary", "forward_ic_half_life_status",
        "forward_ic_half_life_registered_direction",
        "forward_ic_half_life_observed_direction",
        "forward_ic_half_life_direction_match",
        "forward_ic_half_life_direction_status",
        "forward_ic_half_life_exponential_seconds", "source",
    ]
    assert len(summary["rows"]) == 1
    assert summary["rows"][0]["primary_forward_return_horizon"] == "DAY1"
    assert summary["rows"][0]["n_horizons"] == 2
    assert summary["aggregation"]["half_life"] == (
        "fit over all available horizon-level mean IC values"
    )
    summary_artifact = next(
        item for item in artifacts if item.name == "ic_statistics_summary_data"
    )
    assert summary_artifact.receipt["aggregation"]["row_key"] == [
        "factor_ref", "factor_alias", "ic_method", "entry_delay_bars",
    ]
    assert "factortester://factor/" in summary["rows"][0]["factor"]
    assert "factortester://job/job%3Ajob-123" in summary["rows"][0]["experiment"]
    assert "factortester://artifact/" in summary["rows"][0]["source"]
    period = payloads["ic_period_diagnostics_data"]
    assert period["artifact_kind"] == "ic_period_diagnostics"
    assert period["period_diagnostics_schema"] == "ic-period-diagnostics-v1"
    assert period["rows"][0]["period_label"] == "month"
    assert "factortester://factor/" in period["rows"][0]["factor"]
    assert payloads["ic_statistics_data"]["column_presentations"] == {
        "factor_alias": {
            "presentation": "reference",
            "kind": "factor",
            "target_ref_field": "factor_ref",
        }
    }
    assert payloads["ic_statistics_data"]["ic_diagnostics_schema"] == "ic-diagnostics-v1"
    assert payloads["ic_statistics_data"]["forward_horizon_sampling"]["mode"] == "scale_aware"
    assert any(
        item["name"] == "forward_ic_half_life_exponential"
        for item in payloads["ic_statistics_data"]["ic_metric_semantics"]
    )


def test_ic_statistics_rows_expose_explicit_uncertainty_and_half_life_fields() -> None:
    from server.jobs.report_outputs.ic import ic_statistics_rows

    rows = ic_statistics_rows({
        "factors": [{
            "factor_alias": "F1",
            "factor_ref": "factor-ref:F1",
            "ic_method": "rank",
            "forward_ic_half_life_exponential": {
                "status": "estimated",
                "duration": "MIN5",
                "half_life_seconds": 300.0,
                "r_squared": 0.9,
                "n_horizons": 4,
                "baseline_horizon": "MIN1",
                "baseline_seconds": 60.0,
                "baseline_mean_ic": 0.08,
                "expected_direction": 1,
                "log_fit_rmse": 0.02,
            },
            "ic_stats_by_forward_horizon": {
                "MIN1": {"0": {
                    "diagnostics_schema": "ic-diagnostics-v1",
                    "n_signal_observations": 10,
                    "mean_ic": 0.02,
                    "std_ic": 0.04,
                    "expected_sign": 1,
                    "se_iid": 0.012,
                    "ci95_hac_lower": -0.01,
                    "ci95_hac_upper": 0.05,
                    "hac_lag": 3,
                    "hac_lag_source": "temporal_support_overlap",
                    "hac_lag_formula": "formula",
                    "hac_kernel": "bartlett",
                    "ic_series_ar1_half_life_seconds": 120.0,
                }},
            },
        }],
    })

    assert rows[0]["se_iid"] == 0.012
    assert rows[0]["hac_lag_source"] == "temporal_support_overlap"
    assert rows[0]["hac_kernel"] == "bartlett"
    assert rows[0]["ic_series_ar1_half_life_seconds"] == 120.0
    assert rows[0]["forward_ic_half_life_exponential_seconds"] == 300.0
    assert rows[0]["forward_ic_half_life_exponential_baseline_seconds"] == 60.0
    assert rows[0]["forward_ic_half_life_exponential_log_fit_rmse"] == 0.02
    assert rows[0]["forward_ic_half_life_registered_direction"] == 1
    assert rows[0]["forward_ic_half_life_observed_direction"] == 1
    assert rows[0]["forward_ic_half_life_direction_match"] is True
    assert rows[0]["forward_ic_half_life_direction_status"] == "match"


def test_half_life_direction_comparison_reports_mismatch_without_changing_fit() -> None:
    from server.jobs.report_outputs.ic import ic_statistics_rows

    rows = ic_statistics_rows({
        "factors": [{
            "factor_alias": "F1",
            "forward_ic_half_life": {
                "status": "estimated",
                "expected_direction": -1,
            },
            "forward_ic_half_life_exponential": {
                "status": "estimated",
                "expected_direction": -1,
                "half_life_seconds": 90.0,
            },
            "ic_stats_by_forward_horizon": {
                "MIN1": {"0": {"mean_ic": -0.1, "expected_sign": 1}},
            },
        }],
    })

    assert rows[0]["forward_ic_half_life_expected_direction"] == -1
    assert rows[0]["forward_ic_half_life_registered_direction"] == 1
    assert rows[0]["forward_ic_half_life_observed_direction"] == -1
    assert rows[0]["forward_ic_half_life_direction_match"] is False
    assert rows[0]["forward_ic_half_life_direction_status"] == "mismatch"


def test_ic_statistics_rows_respect_metric_selection_projection() -> None:
    from server.jobs.report_outputs.ic import ic_statistics_rows

    rows = ic_statistics_rows({
        "ic_metric_selection": {"include": ["core"]},
        "factors": [{
            "factor_alias": "F1",
            "ic_stats_by_forward_horizon": {
                "MIN1": {"0": {
                    "mean_ic": 0.02,
                    "std_ic": 0.04,
                    "t_stat_hac": 3.0,
                }},
            },
        }],
    })

    assert rows[0]["mean_ic"] == 0.02
    assert rows[0]["std_ic"] == 0.04
    assert "t_stat_hac" not in rows[0]


def test_holding_period_half_life_is_parallel_on_demand_plot() -> None:
    result = {
        "forward_horizon_sampling": {
            "mode": "scale_aware", "source": "request",
            "resolved_horizons": ["MIN1", "MIN3", "MIN5"],
        },
        "factors": [{
            "factor_alias": "F1|N:1m|$F:1m",
            "factor_ref": "factor-ref:F1",
            "ic_method": "rank",
            "ic_stats_by_forward_horizon": {
                "MIN1": {"0": {"mean_ic": 0.08}},
                "MIN3": {"0": {"mean_ic": 0.04}},
                "MIN5": {"0": {"mean_ic": 0.02}},
            },
        }],
    }
    artifacts = build_report_artifacts(result, requested=["ic_holding_half_life"])
    assert {item.name for item in artifacts} == {
        "ic_holding_half_life_report", "ic_holding_half_life_data",
    }
    svg = next(item.raw for item in artifacts if item.name == "ic_holding_half_life_report").decode("utf-8")
    assert "真实持有期 IC 半衰期" in svg
    assert "指数拟合" in svg
    assert "基准 IC ($F=1m, 方向对齐)" in svg
    assert "entry_delay=0" in svg
    assert "F1 · entry_delay=0 ·" not in svg
    data = json.loads(next(item.raw for item in artifacts if item.name == "ic_holding_half_life_data"))
    assert data["artifact_kind"] == "ic_holding_half_life"
    assert data["rows"][0]["exponential_half_life_seconds"] == 120.0
    assert len(data["rows"][0]["fit_points"]) == 201
    assert data["rows"][0]["fit_points"][0]["horizon_seconds"] == 60.0
    assert abs(data["rows"][0]["fit_points"][-1]["oriented_mean_ic"] - 0.02) < 1e-12
    assert data["rows"][0]["baseline_horizon"] == "MIN1"
    assert data["inference"].startswith("descriptive_only")
    assert "may overlap" in data["horizon_overlap_note"]
    assert data["forward_horizon_sampling"]["resolved_horizons"] == ["MIN1", "MIN3", "MIN5"]


def test_holding_period_numbers_are_inside_ic_statistics_table() -> None:
    from server.jobs.report_outputs.ic import ic_statistics_rows

    rows = ic_statistics_rows({
        "factors": [{
            "factor_alias": "F1",
            "forward_ic_half_life_by_entry_delay": {
                "0": {"status": "estimated", "seconds": 60.0, "duration": "MIN1"},
                "1": {"status": "estimated", "seconds": 120.0, "duration": "MIN2"},
            },
            "forward_ic_half_life_exponential_by_entry_delay": {
                "0": {"status": "estimated", "half_life_seconds": 90.0, "r_squared": 0.8, "n_horizons": 3},
                "1": {"status": "estimated", "half_life_seconds": 180.0, "r_squared": 0.7, "n_horizons": 3},
            },
            "ic_stats_by_forward_horizon": {
                "MIN1": {"0": {"mean_ic": 0.1}, "1": {"mean_ic": 0.1}},
                "MIN3": {"0": {"mean_ic": 0.05}, "1": {"mean_ic": 0.05}},
            },
        }],
    })
    assert rows[0]["forward_ic_half_life_exponential_seconds"] == 90.0
    assert rows[1]["forward_ic_half_life_exponential_seconds"] == 180.0
    assert rows[0]["forward_ic_half_life_crossing_seconds"] == 60.0


def test_omitted_output_requests_opt_out_for_every_analysis() -> None:
    capabilities = output_capabilities()
    for analysis in {analysis for item in capabilities for analysis in item["analyses"]}:
        assert validate_test_output_requests(None, [analysis]) == []
    assert all(not item.get("default") for item in capabilities)


def test_output_requests_are_validated_against_selected_analyses() -> None:
    assert validate_output_requests(["ic_series"], ["ic"]) == ["ic_series"]
    assert validate_output_requests(["equity_curve", "ic_statistics"], [
        "backtest", "ic",
    ]) == ["equity_curve", "ic_statistics"]
    with pytest.raises(ValueError, match="requires one of analyses: ic"):
        validate_output_requests(["ic_series"], ["backtest"])
    assert output_requests_for_analysis([
        "equity_curve", "ic_statistics",
    ], "ic") == ["ic_statistics"]


def test_new_runs_use_the_same_output_registration_as_the_picker() -> None:
    choices: dict[str, set[str]] = {}
    for item in output_capabilities():
        if item["before_run"]:
            for analysis in item["analyses"]:
                choices.setdefault(analysis, set()).add(item["name"])
                assert validate_test_output_requests([item["name"]], [analysis]) == [item["name"]]
    assert choices["backtest"] == {
        "backtest_report", "backtest_orders", "backtest_fills", "backtest_order_events", "backtest_positions",
        "backtest_market_bars", "backtest_resting_prices", "backtest_portfolio_equity",
        "backtest_account", "backtest_turnover", "backtest_factor_series",
    }
    factor_outputs = {"factor_series_values", "factor_series_overview", "factor_series_summary"}
    assert choices["factor_evaluation"] == factor_outputs
    assert choices["ic"] == factor_outputs | IC_OUTPUT_DEFINITIONS.keys()
    assert "factor_type_analysis" not in choices
    assert result_retention_mode_for(["ic_full_result"]) == "full"
    assert result_retention_mode_for(["ic_statistics"]) == "summary"
    assert output_requests_for_artifacts(["result"]) == []

    for historical in ("equity_curve", "factor_series"):
        with pytest.raises(ValueError, match="unavailable for a new test"):
            validate_test_output_requests([historical], ["backtest"])
        assert output_requests_for_analysis([historical], "backtest") == [historical]
    with pytest.raises(ValueError, match="requires one of analyses: ic"):
        validate_test_output_requests(["ic_series"], ["backtest"])


def test_artifact_recovery_matches_declared_names_without_prefix_guesses():
    assert output_requests_for_artifacts([
        "result", "nautilus_receipt.json", "ic_statistics_user_notes.json",
        "order_detail_unrelated.json", "orders.csv.gz", "orders.csv",
        "fee_detail_data.json", "ic_statistics_data",
    ]) == ["backtest_orders", "fee_detail", "ic_statistics"]


def test_historical_factor_series_retains_its_viewer_contract_only():
    from server.jobs.report_outputs import output_declarations

    declaration, = output_declarations(["factor_series"])
    assert declaration["viewer"] == "factor_series"
    assert declaration["canonical_artifact"] == "factor_series_data"
    assert "factor_series_overview_full" in declaration["rendition_artifacts"]
    assert not declaration["before_run"] and not declaration["after_run"]
    for analysis in ("backtest", "ic", "factor_evaluation"):
        with pytest.raises(ValueError, match="unavailable for a new test"):
            validate_test_output_requests(["factor_series"], [analysis])
    with pytest.raises(ValueError, match="unregistered derived outputs"):
        build_report_artifacts({}, requested=["factor_series"])


def test_post_run_selection_only_accepts_outputs_registered_for_that_phase(monkeypatch) -> None:
    for output in output_capabilities():
        for analysis in output["analyses"]:
            requests = [output["name"]]
            if output["after_run"]:
                assert validate_test_output_requests(
                    requests, [analysis], phase="after_run",
                ) == requests
            else:
                with pytest.raises(ValueError, match="unavailable for post-run generation"):
                    validate_test_output_requests(requests, [analysis], phase="after_run")

    with pytest.raises(ValueError, match="requires one of analyses: ic"):
        validate_test_output_requests(["ic_series"], ["backtest"], phase="after_run")

    monkeypatch.setitem(IC_OUTPUT_DEFINITIONS["ic_series"], "before_run", False)
    # IC composes its registration from its own and the shared factor outputs.
    assert validate_test_output_requests(["ic_series"], ["ic"], phase="after_run") == ["ic_series"]
    with pytest.raises(ValueError, match="unavailable for a new test"):
        validate_test_output_requests(["ic_series"], ["ic"])


def test_frozen_output_selection_is_validated_across_analyses_then_projected():
    from server.jobs.report_outputs.definitions import selected_outputs_for_run

    run_spec = {
        "analyses": ["backtest", "ic"],
        "output_requests": ["ic_series", "backtest_fills"],
    }
    assert selected_outputs_for_run(run_spec, "backtest") == ["backtest_fills"]
    assert selected_outputs_for_run(run_spec, "ic") == ["ic_series"]
    with pytest.raises(ValueError, match="requires one of analyses: ic"):
        selected_outputs_for_run({**run_spec, "analyses": ["backtest"]}, "backtest")
