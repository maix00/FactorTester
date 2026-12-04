from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_python_backtest_framework_and_unwired_projector_are_retired() -> None:
    assert find_spec("tools.testers.backtest") is None
    assert find_spec("server.services.backtest_runs") is None
    assert find_spec(
        "server.modules.research.backtest_research_artifacts"
    ) is None
    assert not (ROOT / "tools" / "testers" / "backtest").exists()
    assert not (ROOT / "tests" / "backtest").exists()
    assert not (
        ROOT / "server" / "modules" / "single_factor_test"
        / "backtest_research_artifacts.py"
    ).exists()


def test_historical_strategy_analysis_has_no_executable_module() -> None:
    for name in (
        "server.jobs.report_outputs.strategy_analysis",
        "server.jobs.supplemental.backtest_strategy_analysis",
        "server.modules.research.group",
        "tools.factors.tester_calc",
    ):
        spec = find_spec(name)
        assert spec is None or spec.loader is None


def test_external_backtest_framework_bootstrap_and_environments_are_retired() -> None:
    assert not (ROOT / "scripts" / "setup_backtest_envs.py").exists()
    assert all(
        not (ROOT / "environments" / f"{framework}.yml").exists()
        for framework in ("backtrader", "qlib", "zipline")
    )


def test_legacy_python_book_policies_are_retired() -> None:
    package = ROOT / "tools" / "strategies" / "policies"
    assert not list(package.rglob("*.py"))

    from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup

    assert CrossSectionalGroup(2, 1).allocation_policy == "equal_notional"


def test_old_factor_operator_package_and_manager_frontend_are_retired() -> None:
    assert find_spec("tools.factors.expr") is None
    assert find_spec("tools.factors.operators") is None
    assert not (ROOT / "server" / "manager" / "web").exists()
    retired = find_spec("server.modules.single_factor_test")
    assert retired is None or retired.loader is None


def test_alpha_factor_evaluation_state_has_no_flat_legacy_import_paths() -> None:
    assert find_spec("tools.factors.Factors") is None
    assert find_spec("tools.factors.FactorRunResult") is None
    assert find_spec("tools.factors.adapters.alpha.evaluation.factor") is not None
    assert find_spec("tools.factors.adapters.alpha.evaluation.run_result") is not None
    assert not (ROOT / "tools" / "factors" / "Factors.py").exists()
    assert not (ROOT / "tools" / "factors" / "FactorRunResult.py").exists()


def test_factor_tester_execution_helpers_are_not_public_alpha_operators() -> None:
    from alpha import algo

    retired = (
        "FT_AVERAGE_COST_CHAIN",
        "FT_BAR_VISIBILITY",
        "FT_EVENT_ORDER",
        "FT_EXEC_POSITIONS",
        "FT_EXEC_SCHEDULE_TS",
        "FT_TARGET_QUANTITIES",
    )
    assert all(not hasattr(algo, name) for name in retired)
    assert find_spec("nautilus_trader.backtest") is not None


def test_nautilus_catalog_replay_has_no_legacy_runner_import_path() -> None:
    assert find_spec("server.services.nautilus_bridge.backtest_runner") is None
    from server.services.nautilus_bridge.replay import catalog_replay

    assert callable(catalog_replay.replay_catalog_batches)
    assert not hasattr(catalog_replay, "run_small_catalog_replay")


def test_run_spec_resolution_has_no_flask_shared_module_path() -> None:
    assert find_spec("server.modules.shared.run_spec_resolution") is None
    assert find_spec("server.services.run_spec_resolution.factors") is not None
    assert find_spec("server.services.run_spec_resolution.products") is not None
    assert find_spec("server.services.run_spec_resolution.freezing") is not None


def test_retired_factor_visual_graph_serializer_has_no_import_path() -> None:
    assert find_spec(
        "server.modules.custom_factors.presentation.visual_graph"
    ) is None


def test_replay_adjustment_inputs_have_no_flat_legacy_import_path() -> None:
    assert find_spec("server.services.nautilus_bridge.adjustment_inputs") is None
    assert find_spec(
        "server.services.nautilus_bridge.replay.factor_planning.adjustment_inputs"
    ) is not None


def test_shared_catalog_inputs_have_no_flat_legacy_import_path() -> None:
    assert find_spec("server.services.nautilus_bridge.shared_inputs") is None
    assert find_spec("server.services.nautilus_bridge.replay.shared_inputs") is not None


def test_research_job_routes_have_no_backtest_named_import_paths() -> None:
    for legacy_path in (
        "server.modules.research.backtest_job_support",
        "server.modules.research.backtest_job_reads",
        "server.modules.research.backtest_jobs",
    ):
        assert find_spec(legacy_path) is None
    for job_api_path in (
        "server.modules.research.job_api.support",
        "server.modules.research.job_api.read_routes",
        "server.modules.research.job_api.write_routes",
    ):
        assert find_spec(job_api_path) is not None

    from flask import Flask

    from server.modules.research import research_bp

    app = Flask(__name__)
    app.register_blueprint(research_bp)
    registered_paths = {rule.rule for rule in app.url_map.iter_rules()}
    assert {
        "/api/jobs",
        "/api/jobs/<job_id>",
        "/api/jobs/<job_id>/cancel",
        "/api/jobs/<job_id>/stream",
    } <= registered_paths


def test_unreferenced_legacy_backtest_frontend_fixtures_are_retired() -> None:
    retired_fixtures = (
        "tests/scripts/fixtures/backtest_group_form.js",
        "tests/scripts/fixtures/backtest_group_model.js",
        "tests/scripts/fixtures/backtest_group_overrides.js",
        "tests/scripts/fixtures/backtest_group_surfaces.js",
        "tests/scripts/fixtures/backtest_results/analysis_api.js",
        "tests/scripts/fixtures/backtest_results/group_detail_parts.js",
        "tests/scripts/fixtures/backtest_results/result_model.js",
        "tests/scripts/fixtures/backtest_results/result_view.js",
        "tests/scripts/fixtures/backtest_results/strategy_selection.js",
    )

    assert all(not (ROOT / path).exists() for path in retired_fixtures)


def test_python_backtest_factor_series_reevaluator_is_retired() -> None:
    for module in ("evaluation", "evaluation_support", "factor_type_analysis", "signal_schedule_diagnostics"):
        assert find_spec(f"server.modules.research.{module}") is None
        assert find_spec(f"server.jobs.factor_analysis.{module}") is not None

    from server.jobs.factor_analysis import evaluation

    assert not hasattr(evaluation, "factor_series_for_run_spec")
    assert callable(evaluation.factor_series_from_session)


def test_ic_worker_and_result_projection_have_no_old_blueprint_imports() -> None:
    for name in ("ic", "ic_params", "ic_diagnostics", "ic_response", "ic_rolling",
                 "ic_rolling_fast", "ic_rolling_params"):
        assert find_spec(f"server.modules.research.{name}") is None

    from server.jobs.ic_analysis.execution import execute_ic_run_spec
    from server.jobs.ic_analysis.response import build_ic_response

    assert callable(execute_ic_run_spec)
    assert callable(build_ic_response)


def test_retired_submission_api_is_absent_from_shared_routes() -> None:
    from flask import Flask
    from server.modules import shared

    shared.register_routes()
    app = Flask(__name__)
    app.register_blueprint(shared.shared_bp)
    registered = {rule.rule for rule in app.url_map.iter_rules()}

    assert find_spec("server.services.page_runtime") is None
    assert find_spec("server.services.page_state_debug") is None
    assert registered.isdisjoint({
        "/close_page", "/unregister_page", "/page_heartbeat",
        "/api/debug/page_state", "/api/list_submissions", "/get_products", "/submit_selected_products",
        "/reorder_submissions", "/update_submission_paths", "/rename_submission",
        "/delete_submission", "/clear_all_submissions", "/delete_path_of_submission",
    })


def test_research_objects_have_no_retired_execution_blueprint_routes() -> None:
    from flask import Flask
    from server.modules.research import research_bp

    assert find_spec("server.modules.research.research_evidence_routes") is None
    assert find_spec("server.modules.research.category_routes") is None
    app = Flask(__name__)
    app.register_blueprint(research_bp)

    registered = {rule.rule for rule in app.url_map.iter_rules()}
    assert all(not path.startswith("/api/research-evidence") for path in registered)
    assert registered.isdisjoint({
        "/api/runs/<run_id>", "/api/run-specs/<run_spec_hash>",
        "/api/runs/<run_id>/clone-workspace", "/api/trial-plans/direct",
        "/api/trial-plans/direct/<trial_plan_hash>",
        "/api/internal/product-library/data-source-categories",
    })


def test_worker_has_no_old_product_browser_routes() -> None:
    from flask import Flask
    from server.modules import shared

    shared.register_routes()
    app = Flask(__name__)
    app.register_blueprint(shared.shared_bp)
    assert find_spec("server.modules.shared.price_data") is None
    assert find_spec("server.modules.shared.price_data_helpers") is None
    assert find_spec("server.modules.shared.price_services") is None
    registered = {rule.rule for rule in app.url_map.iter_rules()}
    assert all(not path.startswith("/api/internal/product-library/") for path in registered)
    assert registered.isdisjoint({
        "/api/internal/market-data/prices",
        "/api/product-library/product-fields",
    })
