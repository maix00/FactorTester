#!/usr/bin/env python3
"""Select focused pytest and JavaScript tests for a Git hook.

Mappings stay explicit at domain boundaries. Unknown production paths run the
full suite; known paths should select the narrowest tests that exercise them.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZERO_SHA = "0" * 40
TEST_MODULES = {
    "analytics", "calc", "catalog", "cli", "data", "factors",
    "group", "js", "migrations", "products", "release", "scripts", "server",
    "skills", "sources", "templates", "testers", "traderules",
}
# Cross-module consumers are included, even if a test does not directly import
# the changed package. Keep these groups broad until dependency coverage can
# justify a narrower selection.
IMPACT = {
    "cli": ("cli", "release", "scripts", "server", "catalog"),
    "factors": ("factors", "calc", "testers", "server",
                "catalog", "data", "migrations", "release", "scripts"),
    "testers": ("testers", "server", "release", "factors", "scripts"),
    "data": ("data", "sources", "products", "factors", "testers",
             "calc", "catalog", "scripts", "server"),
    "products": ("products", "data", "sources", "testers", "factors", "server"),
    "sources": ("sources", "data", "products", "testers"),
    "analytics": ("analytics", "testers", "server"),
    "traderules": ("traderules", "testers"),
    "migrations": ("migrations", "server", "release", "data"),
    "templates": ("templates", "server", "release"),
    "apple": ("release", "cli"),
    "skills": ("skills",),
    "js": ("js", "server", "release"),
}
LEAF_TEST_MODULES = {"calc", "catalog", "group", "scripts", "release"}
LEGACY_FRONTEND_FIXTURE_PATHS = tuple(
    f"tests/scripts/fixtures/{name}"
    for name in (
        "configuration_group_surface.js",
        "factor_family_picker.js",
        "help_popover.js",
        "ic_configuration_group_form.js",
        "ic_configuration_group_model.js",
        "ic_result_charts.js",
        "ic_result_model.js",
        "ic_result_view.js",
        "job_custom_analysis_tabs.js",
        "job_detail_tabs.js",
        "job_input_detail.js",
        "multi_select_filter.js",
        "product_categories_async.js",
        "product_detail_fields_first_paint.js",
        "product_detail_groups_lazy.js",
        "product_group_detail_first_paint.js",
        "report_entry_first_paint.js",
        "report_entry_real_source_first_paint.js",
        "strategy_editor_scope.js",
        "strategy_list.js",
        "template_actions_ic_group.js",
        "test_input_state.js",
        "test_mount_adapter_contract.js",
        "test_run_fields.js",
        "test_run_input_panel.js",
        "test_setting_chips.js",
        "test_setting_chips_integration.js",
        "test_setting_control_contract.js",
        "test_settings_mounts.js",
        "test_source_upload.js",
        "test_temporary_template_state.js",
    )
)
RETIRED_LEGACY_FRONTEND_TEST_PATHS = (
    "tests/scripts/test_hover_tooltip_browser.py",
    "tests/scripts/test_sidebar_row_alignment.py",
    "tests/scripts/test_web_icon_symbols.py",
    "tests/scripts/test_web_reference_page.py",
    "tests/scripts/test_worktree_manager_artifact_client.py",
    "tests/scripts/test_worktree_manager_task_input_runtime.py",
)
# Precise ownership mappings for modules that previously expanded to most of
# the repository. Add the directly affected tests here when a domain changes.
EXACT_PATH_TESTS = {
    "deploy/docker/job-dispatch/README.md": ("tests/scripts/test_central_job_dispatcher_compose.py", "tests/server/test_job_dispatch_service.py"),
    "deploy/docker/job-dispatch/compose.dispatcher.yaml": ("tests/scripts/test_central_job_dispatcher_compose.py", "tests/server/test_job_dispatch_service.py"),
    "tests/benchmarks/fixtures/managed-image-admissions/report-read-failure.json": ("tests/benchmarks/test_managed_job_chain.py",),
    "web/app/src/components/nautilus-job-results.tsx": (
        "tests/scripts/test_nautilus_job_results_browser.py",
    ),
    "web/app/src/components/job-detail.tsx": (
        "tests/scripts/test_frozen_run_spec_browser.py",
        "tests/scripts/test_nautilus_job_results_browser.py",
    ),
    "web/app/src/pages/test-configuration.tsx": (
        "tests/release/test_configuration_editor_frontend.py",
    ),
    "tests/scripts/research_sharing_keycloak_smoke.py": (
        "tests/scripts/test_research_sharing_smoke_fixture.py",
    ),
    "tests/scripts/research_sharing_keycloak_smoke.tsx": (
        "tests/scripts/test_research_sharing_smoke_fixture.py",
    ),
    "tests/scripts/fixtures/research_sharing_keycloak_smoke.tsx": (
        "tests/scripts/test_research_sharing_smoke_fixture.py",
    ),
    "tools/testers/settings/json_schema.py": ("tests/server/test_configuration_editor_schema.py",),
    "tests/server/test_manager_local_run_identity.py": ("tests/server/test_manager_local_run_identity.py",),
    "tests/benchmarks/fixtures/managed-image-admissions/job-owner-failure.json": ("tests/benchmarks/test_managed_job_chain.py",),
    "tests/server/test_nonbar_manager_transient_sources.py": ("tests/server/test_nonbar_manager_transient_sources.py",),
    "server/manager/http/service_selection.py": ("tests/server/test_manager_local_run_identity.py", "tests/scripts/test_worktree_manager_client_app.py", "tests/server/test_nonbar_manager_transient_sources.py", "tests/server/test_federated_job_delegation.py"),
    "server/manager/services/test_authoring.py": (
        "tests/server/test_configuration_editor_schema.py",
        "tests/server/test_job_configuration_restore.py",
        "tests/server/test_strategy_library.py",
    ),
    "server/services/job_configuration_restore.py": (
        "tests/server/test_job_configuration_restore.py",
    ),
    "tests/server/test_job_configuration_restore.py": (
        "tests/server/test_job_configuration_restore.py",
    ),
    "vendor/nautilus_trader": ("tests/scripts/test_nautilus_extension_build.py",),
    "environment.yml": ("tests/scripts/test_nautilus_extension_build.py",),
    "scripts/test.sh": ("tests/scripts/test_nautilus_extension_build.py",),
    "scripts/build_nautilus_extension.sh": ("tests/scripts/test_nautilus_extension_build.py",),
    "scripts/xpert-chatkit/build.py": (
        "tests/scripts/test_xpert_chatkit.py",
        "tests/server/test_asset_bundles.py",
    ),
    "scripts/chart-workbench/vendor_lightweight_charts.py": (
        "tests/scripts/test_lightweight_charts_vendor.py",
        "tests/scripts/test_lightweight_charts_browser.py",
        "tests/scripts/test_mobile_chart_expand_browser.py",
        "tests/server/test_asset_bundles.py",
    ),
    "server/services/nautilus_bridge/version.py": (
        "tests/server/test_nautilus_bridge_version.py",
    ),
    "tests/server/test_nautilus_bridge_version.py": (
        "tests/server/test_nautilus_bridge_version.py",
    ),
    "tests/strategies/test_actor_contract.py": (
        "tests/strategies/test_actor_contract.py",
    ),
    "tests/testers/test_backtest_registry_boundary.py": (
        "tests/server/test_backtest_retirement.py",
    ),
    "tests/scripts/test_nautilus_extension_build.py": (
        "tests/scripts/test_nautilus_extension_build.py",
    ),
    "tests/nautilus_runtime.py": (
        "tests/server/test_nautilus_catalog_replay.py",
        "tests/server/test_nautilus_bridge_bar_timing.py",
        "tests/server/test_nautilus_bridge_catalog.py",
        "tests/server/test_nautilus_bridge_data_contract.py",
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/server/test_nautilus_bridge_historical_fees.py",
        "tests/server/test_nautilus_bridge_historical_rule_events.py",
        "tests/server/test_nautilus_bridge_integration.py",
        "tests/server/test_nautilus_bridge_rule_transition.py",
    ),
    "tools/factors/host/expression.py": (
        "tests/factors/test_factor_expr_incremental.py",
    ),
    "tools/factors/adapters/alpha/expression.py": (
        "tests/factors/test_factor_expr_incremental.py",
    ),
    "tools/factors/host/rolling/op.py": (
        "tests/factors/test_rolling_builder_adapter.py",
    ),
    "tools/factors/adapters/alpha/rolling/op.py": (
        "tests/factors/test_rolling_builder_adapter.py",
    ),
    "tests/factors/bench_groupby_scope_streaming.py": (
        "tests/factors/test_groupby_scope_streaming.py",
    ),
    "tests/benchmarks/bench_nautilus_historical_fees.py": (
        "tests/server/test_nautilus_bridge_historical_fees.py",
    ),
    "tests/factors/rolling_benchmarks/extrema.py": (
        "tests/factors/test_factor_expr_incremental.py",
    ),
    "tests/factors/rolling_benchmarks/incremental.py": (
        "tests/factors/test_factor_expr_incremental.py",
    ),
    "tests/factors/rolling_benchmarks/window.py": (
        "tests/factors/test_factor_expr_incremental.py",
    ),
    "scripts/test_js.sh": ("tests/js/test_playwright_runtime.js",),
    # Retired, unreferenced browser contracts and fixtures map to their direct
    # replacement checks rather than expanding to the whole test directory.
    "tests/js/test_compat_module_loader.js": (
        "tests/server/test_asset_bundles.py",
        "tests/scripts/test_xpert_chatkit.py",
    ),
    "tests/js/test_help_launcher.js": (
        "tests/scripts/test_select_affected_tests.py",
    ),
    "tests/js/test_page_state_registry.js": (
        "tests/scripts/test_select_affected_tests.py",
    ),
    "tests/js/test_profile_agent_readonly.js": (
        "tests/server/test_agent_skills.py",
        "tests/scripts/test_xpert_chatkit.py",
    ),
    "tests/scripts/fixtures/module_loader_retry.js": (
        "tests/scripts/test_select_affected_tests.py",
    ),
    "tests/scripts/fixtures/report_route_source_hint.js": (
        "tests/scripts/test_select_affected_tests.py",
    ),
    "server/services/nautilus_bridge/config.py": (
        "tests/server/test_nautilus_bridge_config.py",
        "tests/server/test_nautilus_native_configuration_contract.py",
    ),
    "server/services/nautilus_bridge/native_configuration.py": (
        "tests/server/test_nautilus_bridge_config.py",
        "tests/server/test_nautilus_native_configuration_contract.py",
    ),
    "server/services/nautilus_bridge/engine_factory.py": (
        "tests/server/test_nautilus_bridge_engine_factory.py",
    ),
    "server/services/nautilus_bridge/market_data.py": (
        "tests/server/test_nautilus_bridge_data_contract.py",
        "tests/server/test_nautilus_bridge_historical_rule_events.py",
    ),
    "server/services/nautilus_bridge/catalog.py": (
        "tests/server/test_nautilus_bridge_catalog.py",
        "tests/server/test_nautilus_catalog_staging.py",
    ),
    "server/services/nautilus_bridge/catalog_staging.py": (
        "tests/server/test_nautilus_catalog_staging.py",
        "tests/server/test_nautilus_strategy_runspec.py",
        "tests/server/test_nautilus_bridge_catalog.py",
    ),
    "tests/benchmarks/bench_nautilus_catalog_staging.py": (
        "tests/server/test_nautilus_bridge_catalog.py",
    ),
    "tests/benchmarks/bench_nautilus_real_t_tl_shared_factors.py": (
        "tests/server/test_nautilus_strategy_family_replay.py",
    ),
    "tests/benchmarks/bench_nautilus_real_t_tl_policy_matrix.py": (
        "tests/benchmarks/test_nautilus_policy_benchmark.py",
    ),
    "tests/benchmarks/test_nautilus_policy_benchmark.py": (
        "tests/benchmarks/test_nautilus_policy_benchmark.py",
    ),
    "tests/server/test_nautilus_policy_benchmark.py": (
        "tests/benchmarks/test_nautilus_policy_benchmark.py",
    ),
    "tests/server/bench_nautilus_real_t_tl_policy_matrix.py": (
        "tests/benchmarks/test_nautilus_policy_benchmark.py",
    ),
    "tests/benchmarks/bench_strategy_catalog_runtime.py": (
        "tests/server/test_nautilus_strategy_family_replay.py",
        "tests/server/test_catalog_streaming_limits.py",
    ),
    "tests/nautilus_catalog_fixture.py": (
        "tests/server/test_nautilus_catalog_replay.py",
        "tests/server/test_nautilus_bridge_dmtm.py",
        "tests/server/test_native_worker_acceptance_fixture.py",
    ),
    "tests/nautilus_catalog_probe.py": (
        "tests/server/test_nautilus_catalog_replay.py",
        "tests/server/test_nautilus_bridge_dmtm.py",
    ),
    "server/services/nautilus_bridge/replay/settlement.py": (
        "tests/server/test_nautilus_bridge_dmtm.py",
        "tests/server/test_nautilus_settlement_pins.py",
        "tests/server/test_native_worker_acceptance_fixture.py",
    ),
    "server/services/nautilus_bridge/replay/catalog_replay.py": (
        "tests/server/test_nautilus_bridge_dmtm.py",
        "tests/server/test_catalog_streaming_limits.py",
        "tests/server/test_nautilus_catalog_replay.py",
        "tests/server/test_nautilus_bridge_reports.py",
        "tests/server/test_nautilus_strategy_backtest.py",
        "tests/server/test_nautilus_strategy_family_replay.py",
    ),
    "server/services/nautilus_bridge/nautilus_events.py": (
        "tests/server/test_nautilus_bridge_factor_stream.py",
    ),
    "tests/server/test_nautilus_events.py": (
        "tests/server/test_nautilus_bridge_factor_stream.py",
    ),
    "server/services/nautilus_bridge/factor_stream.py": (
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/server/test_nautilus_strategy_backtest.py",
        "tests/server/test_nautilus_strategy_family_replay.py",
        "tests/server/test_nautilus_strategy_runspec.py",
    ),
    "server/services/nautilus_bridge/strategy_families.py": (
        "tests/server/test_nautilus_strategy_families.py",
        "tests/server/test_nautilus_strategy_family_replay.py",
    ),
    "server/services/nautilus_bridge/replay/strategy.py": (
        "tests/server/test_catalog_streaming_limits.py",
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/server/test_nautilus_strategy_backtest.py",
        "tests/server/test_nautilus_strategy_family_replay.py",
        "tests/server/test_nautilus_strategy_runspec.py",
    ),
    "server/services/nautilus_bridge/rule_transition.py": (
        "tests/server/test_nautilus_bridge_rule_transition.py",
        "tests/server/test_nautilus_bridge_historical_rule_events.py",
    ),
    "server/services/nautilus_bridge/account_ledger.py": (
        "tests/server/test_nautilus_bridge_reports.py",
        "tests/server/test_nautilus_catalog_replay.py",
    ),
    "server/services/nautilus_bridge/order_ledgers.py": (
        "tests/server/test_nautilus_bridge_reports.py",
        "tests/server/test_nautilus_catalog_replay.py",
    ),
    "server/services/nautilus_bridge/position_ledger.py": (
        "tests/server/test_nautilus_bridge_reports.py",
        "tests/server/test_nautilus_catalog_replay.py",
    ),
    "server/services/nautilus_bridge/report_files.py": (
        "tests/server/test_nautilus_bridge_reports.py",
    ),
    "server/services/nautilus_bridge/reports.py": (
        "tests/server/test_nautilus_bridge_reports.py",
        "tests/server/test_nautilus_catalog_replay.py",
    ),
    "server/jobs/report_outputs/backtest_tables.py": (
        "tests/server/test_report_outputs.py",
        "tests/server/test_job_supplemental_api.py",
    ),
    "server/jobs/report_outputs/native_backtest.py": (
        "tests/server/test_report_outputs.py",
        "tests/server/test_nautilus_strategy_family_runspec.py",
    ),
    "server/services/execution_plans.py": (
        "tests/server/test_configuration_editor_schema.py",
        "tests/server/test_research_job_lifecycle.py",
    ),
    "server/services/nautilus_bridge/replay/factor_artifacts.py": (
        "tests/server/test_nautilus_strategy_family_runspec.py",
    ),
    "server/jobs/report_outputs/builders.py": (
        "tests/server/test_report_outputs.py",
        "tests/server/test_report_outputs_return_contract.py",
        "tests/server/test_ic_result_semantic_tabs.py",
        "tests/server/test_ic_rolling_windows.py",
        "tests/server/test_job_artifact_api.py",
    ),
    "tools/testers/ic_test/result_projection_contract.py": (
        "tests/server/test_ic_result_semantic_tabs.py",
        "tests/testers/settings/test_registry.py",
    ),
    "server/jobs/report_outputs/definitions.py": (
        "tests/server/test_report_outputs.py",
        "tests/server/test_job_supplemental_api.py",
    ),
    "server/jobs/supplemental/backtest_strategy_analysis.py": (
        "tests/server/test_backtest_retirement.py",
        "tests/server/test_job_supplemental_api.py",
    ),
    "server/jobs/report_outputs/grouped_research/metadata.py": (
        "tests/server/test_grouped_research_package.py",
        "tests/server/test_nautilus_bridge_reports.py",
    ),
    "server/jobs/report_outputs/grouped_research/projection.py": (
        "tests/server/test_grouped_research_package.py",
        "tests/server/test_nautilus_bridge_reports.py",
        "tests/server/test_nautilus_catalog_replay.py",
        "tests/server/test_nautilus_strategy_family_replay.py",
        "tests/factors/test_quantile_portfolio_statistics.py",
    ),
    "server/jobs/report_outputs/grouped_research/__init__.py": (
        "tests/server/test_grouped_research_package.py",
    ),
    "tests/server/report_outputs/test_event_execution_projection.py": (
        "tests/server/test_nautilus_bridge_reports.py",
        "tests/server/test_nautilus_strategy_family_replay.py",
    ),
    "tools/analytics/factor_analysis/quantile_portfolio.py": (
        "tests/factors/test_ic_semantic_diagnostics.py",
        "tests/factors/test_quantile_portfolio_statistics.py",
        "tests/server/test_report_outputs.py",
        "tests/testers/ic_test/test_quantile_analysis_adapter.py",
    ),
    "server/jobs/dispatch/contract.py": (
        "tests/server/test_job_dispatch_outbox.py",
        "tests/server/test_job_dispatch_celery.py",
        "tests/server/test_job_dispatch_executors.py",
    ),
    "server/jobs/repository/sqlite.py": (
        "tests/server/test_job_dispatch_outbox.py",
        "tests/server/test_job_dispatch_executors.py",
        "tests/server/test_job_repository.py",
    ),
    "deploy/docker/job-dispatch/compose.yaml": (
        "tests/server/test_job_dispatch_service.py",
        "tests/server/test_job_dispatch_preflight.py",
    ),
    "server/jobs/dispatch/artifact_events.py": (
        "tests/server/test_job_dispatch_executors.py",
        "tests/server/test_job_dispatch_nautilus_executor.py",
        "tests/server/test_nautilus_job_executor.py",
    ),
    "server/jobs/dispatch/executors.py": (
        "tests/server/test_job_dispatch_executors.py",
        "tests/server/test_job_dispatch_celery.py",
    ),
    "server/jobs/dispatch/artifact_sink.py": (
        "tests/server/test_job_output_progress.py",
        "tests/server/test_nautilus_job_executor.py",
        "tests/server/test_job_dispatch_celery.py",
    ),
    "server/services/nautilus_bridge/job_executor.py": (
        "tests/server/test_nautilus_job_executor.py",
        "tests/server/test_job_dispatch_nautilus_executor.py",
        "tests/server/test_native_worker_acceptance_fixture.py",
    ),
    "server/services/nautilus_bridge/job_reports.py": (
        "tests/server/test_job_dispatch_nautilus_executor.py",
        "tests/server/test_verify_job_reports.py",
    ),
    "tests/server/test_nautilus_job_executor.py": (
        "tests/server/test_nautilus_job_executor.py",
    ),
    "tests/server/test_job_dispatch_celery.py": (
        "tests/server/test_job_dispatch_celery.py",
    ),
    "server/jobs/dispatch/celery_app.py": (
        "tests/server/test_job_dispatch_celery.py",
    ),
    "server/jobs/dispatch/worker_app.py": (
        "tests/server/test_job_dispatch_celery.py",
    ),
    # Container images are qualified by their build/admission contracts and
    # the actual source-free CLI package, not source-tree imports alone.
    "deploy/docker/factortester-public/FactorTester.Dockerfile": (
        "tests/scripts/test_container_cli_package.py",
        "tests/scripts/test_public_build_builder.py",
        "tests/scripts/test_public_release_prepare.py",
        "tests/scripts/test_public_container_runtime.py",
        "tests/scripts/test_public_python_dependencies.py",
        "tests/scripts/test_public_container_deployment.py",
        "tests/scripts/test_public_prebuilt_image.py",
        "tests/scripts/test_public_incremental_image.py",
        "tests/scripts/test_public_publish_noop_push.py",
        "tests/scripts/test_public_build_capacity.py",
        "tests/scripts/test_local_container_deployment.py",
        "tests/release/test_beta_release_pipeline.py",
        "tests/release/test_frozen_cli_smoke.py",
        "tests/cli/test_strategy_commands.py",
        "tests/cli/test_strategy_actor.py",
        "tests/cli/test_strategy_intent_commands.py",
    ),
    "deploy/docker/factortester-public/compose.yaml": (
        "tests/scripts/test_public_container_deployment.py",
    ),
    "deploy/docker/factortester-public/compose.couchdb.yaml": (
        "tests/scripts/test_public_container_deployment.py",
    ),
    "deploy/docker/factortester-public/public.env.example": (
        "tests/scripts/test_public_container_deployment.py",
    ),
    "deploy/docker/execution-node/compose.yaml": (
        "tests/scripts/test_public_container_deployment.py",
    ),
    "deploy/docker/execution-node/README.md": (
        "tests/scripts/test_public_container_deployment.py",
    ),
    "server/services/nautilus_bridge/historical_fees.py": (
        "tests/server/test_nautilus_bridge_historical_fees.py",
        "tests/server/test_nautilus_bridge_historical_rule_events.py",
    ),
    "server/services/nautilus_bridge/trading_fields.py": (
        "tests/server/test_nautilus_bridge_trading_fields.py",
    ),
    "server/services/nautilus_bridge/run_spec.py": (
        "tests/server/test_nautilus_bridge_run_spec.py",
        "tests/server/test_research_runspec_field_contract.py",
    ),
    "server/services/configuration_authoring/signal_schedule.py": (
        "tests/server/test_nautilus_bridge_run_spec.py",
        "tests/server/test_nautilus_strategy_runspec.py",
        "tests/server/test_research_runspec_field_contract.py",
    ),
    "server/services/configuration_authoring/saved_venue_options.py": (
        "tests/server/test_nautilus_bridge_run_spec.py",
        "tests/server/test_nautilus_preview_routes.py",
    ),
    "server/services/nautilus_bridge/venues.py": (
        "tests/server/test_nautilus_bridge_run_spec.py",
        "tests/server/test_nautilus_bridge_engine_factory.py",
    ),
    "server/services/nautilus_bridge/position_offsets.py": (
        "tests/server/test_nautilus_bridge_position_offsets.py",
    ),
    "server/services/run_spec_resolution/freezing.py": (
        "tests/server/test_nautilus_bridge_run_spec.py",
        "tests/server/test_research_runspec_field_contract.py",
        "tests/server/test_strategy_plans.py",
    ),
    "server/modules/nautilus_workbench/__init__.py": (
        "tests/server/test_nautilus_manager_preview.py",
    ),
    "server/manager/http/job_list_routes.py": (
        "tests/server/test_nautilus_report_route.py",
    ),
    "server/manager/http/job_transfer_routes.py": (
        "tests/server/test_nautilus_report_route.py",
    ),
    "server/manager/http/write_routes.py": (
        "tests/server/test_nautilus_report_route.py",
    ),
    "server/jobs/repository/queries.py": (
        "tests/server/test_job_repository.py",
    ),
    "server/jobs/planning/daemon.py": (
        "tests/server/test_job_dispatch_planning.py",
    ),
    "server/modules/single_factor_test/backtest_jobs.py": (
        "tests/server/test_backtest_retirement.py",
        "tests/server/test_research_job_lifecycle.py",
    ),
    "server/modules/research/job_api/write_routes.py": (
        "tests/server/test_backtest_retirement.py",
        "tests/server/test_research_job_lifecycle.py",
    ),
    "server/modules/research/job_api/support.py": (
        "tests/server/test_backtest_retirement.py",
    ),
    "server/modules/research/job_api/__init__.py": (
        "tests/server/test_backtest_retirement.py",
    ),
    "server/modules/single_factor_test/backtest_job_support.py": (
        "tests/server/test_backtest_retirement.py",
    ),
    "server/modules/single_factor_test/backtest_job_reads.py": (
        "tests/server/test_backtest_retirement.py",
    ),
    "server/modules/research/job_api/read_routes.py": (
        "tests/server/test_backtest_retirement.py",
    ),
    "server/modules/research/supplemental_routes.py": (
        "tests/server/test_backtest_retirement.py",
    ),
    "server/modules/single_factor_test/group.py": (
        "tests/server/test_nautilus_strategy_family_replay.py",
        "tests/server/test_nautilus_strategy_runspec.py",
    ),
    "server/modules/single_factor_test/process_runners.py": (
        "tests/server/test_research_job_lifecycle.py",
        "tests/server/test_job_runner_import_boundary.py",
    ),
    "server/jobs/dispatch/research_runners.py": (
        "tests/server/test_ic_grouped_production_tracer.py",
        "tests/server/test_research_job_lifecycle.py",
        "tests/server/test_run_spec_factor_resolution.py",
        "tests/server/test_factor_evaluation_frozen_input.py",
        "tests/server/test_job_runner_import_boundary.py",
    ),
    "server/modules/research/research_jobs.py": (
        "tests/server/test_research_job_lifecycle.py",
        "tests/server/test_research_run_sample_use.py",
    ),
    "server/services/research_run_identity.py": (
        "tests/server/test_research_run_sample_use.py",
    ),
    "server/services/research_runs.py": (
        "tests/server/test_research_run_sample_use.py",
    ),
    "tools/testers/settings/applications.py": (
        "tests/server/test_configuration_template_authoring.py",
        "tests/testers/settings/test_registry.py",
        "tests/testers/settings/test_field_spec.py",
        "tests/server/test_configuration_editor_schema.py",
    ),
    "tools/testers/settings/resolver.py": (
        "tests/testers/settings/test_registry.py",
    ),
    "tools/testers/settings/__init__.py": (
        "tests/testers/settings/test_registry.py",
        "tests/server/test_configuration_template_authoring.py",
        "tests/testers/settings/test_field_spec.py",
        "tests/server/test_configuration_editor_schema.py",
    ),
    "server/manager/web_assets.py": (
        "tests/server/test_asset_bundles.py",
        "tests/server/test_response_compression.py",
    ),
    "tools/cli/client_navigation.py": (
        "tests/cli/test_factortester_client.py",
    ),
    "tests/cli/test_factortester_client.py": (
        "tests/cli/test_factortester_client.py",
    ),
    "tests/cli/test_order_audit_installed_e2e.py": (
        "tests/cli/test_order_audit_installed_e2e.py",
    ),
    "server/manager/http/core_get_routes.py": (
        "tests/server/test_asset_bundles.py",
        "tests/server/test_response_compression.py",
        "tests/scripts/test_worktree_manager_client_app.py::test_manager_retires_static_module_manifest",
        "tests/scripts/test_worktree_manager_client_app.py::test_manager_navigation_is_role_filtered_and_nests_profiles_under_research",
    ),
    "static/config/modules.json": (
        "tests/scripts/test_worktree_manager_client_app.py::test_manager_retires_static_module_manifest",
    ),
    "tests/server/test_server_operations_api.py": (
        "tests/server/test_server_operations_api.py",
    ),
    "tests/scripts/test_worktree_manager_client_app.py": (
        "tests/scripts/test_worktree_manager_client_app.py",
    ),
    "server/manager/http/request_security.py": (
        "tests/server/test_asset_bundles.py",
        "tests/server/test_public_client_access_policy.py",
    ),
    "server/services/nautilus_bridge/capabilities.py": (
        "tests/server/test_nautilus_source_capabilities.py",
        "tests/server/test_bundle_data_column_declarations.py",
    ),
    "server/services/nautilus_bridge/__init__.py": (
        "tests/server/test_nautilus_bridge_extension_surface.py",
        "tests/server/test_nautilus_bridge_config.py",
    ),
    "server/services/nautilus_bridge/replay/factor_planning/adjustment_inputs.py": (
        "tests/server/test_nautilus_bridge_adjustment_inputs.py",
        "tests/server/test_execution_adjustment_inputs.py",
    ),
    # Git exposes both ends of a rename to the commit hook. Keep the retired
    # path mapped to the same focused tests so a package move stays scoped.
    "server/services/nautilus_bridge/adjustment_inputs.py": (
        "tests/server/test_nautilus_bridge_adjustment_inputs.py",
        "tests/server/test_execution_adjustment_inputs.py",
    ),
    "server/services/strategy_scopes.py": (
        "tests/server/test_nautilus_catalog_plan.py",
        "tests/server/test_research_job_planning.py",
        "tests/server/test_nautilus_strategy_runspec.py",
    ),
    "server/services/nautilus_bridge/catalog_plan.py": (
        "tests/server/test_nautilus_catalog_plan.py",
        "tests/server/test_nautilus_catalog_staging.py",
        "tests/server/test_nautilus_bridge_catalog.py",
        "tests/server/test_nautilus_strategy_runspec.py",
    ),
    "server/services/nautilus_bridge/factor_execution.py": (
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/server/test_nautilus_strategy_backtest.py",
        "tests/factors/test_factor_rust_bridge.py",
        "tests/factors/test_alpha_batch_plan.py",
        "vendor/py-alpha-lib/py-binding/python/tests/factor/test_expression_runtime.py",
        "vendor/py-alpha-lib/py-binding/python/tests/factor/test_scope_runtime.py",
        "vendor/py-alpha-lib/py-binding/python/tests/factor/test_signal_runtime.py",
        "vendor/py-alpha-lib/py-binding/python/tests/factor/test_identity_and_spec.py",
    ),
    "server/jobs/dispatch/report_publication.py": ("tests/server/test_job_report_publication.py", "tests/server/test_job_dispatch_worker.py", "tests/server/test_couchdb_reports.py"),
    "server/jobs/dispatch/worker.py": ("tests/server/test_job_dispatch_worker.py", "tests/server/test_job_report_publication.py"),
    "tests/server/test_job_report_publication.py": ("tests/server/test_job_report_publication.py",),
    "tests/server/test_job_dispatch_worker.py": ("tests/server/test_job_dispatch_worker.py",),
    "server/jobs/storage/couchdb_reports.py": (
        "tests/server/test_couchdb_reports.py",
        "tests/server/test_verify_job_reports.py",
        "tests/server/test_report_document_api.py",
    ),
    "tests/server/test_couchdb_reports.py": ("tests/server/test_couchdb_reports.py",),
    "tests/server/test_verify_job_reports.py": ("tests/server/test_verify_job_reports.py",),
    "scripts/migrations/verify_job_reports_couchdb.py": ("tests/server/test_verify_job_reports.py",),
    "server/data_io/protocol.py": ("tests/server/test_data_io_socket.py",),
    "server/data_io/service.py": (
        "tests/server/test_data_io_socket.py",
        "tests/server/test_nautilus_bridge_shared_inputs.py",
    ),
    "tests/server/test_nautilus_bridge_shared_inputs.py": (
        "tests/server/test_nautilus_bridge_shared_inputs.py",
    ),
    "server/data_io/client.py": (
        "tests/server/test_data_io_socket.py",
        "tests/server/test_nautilus_bridge_shared_inputs.py",
    ),
    "tests/server/test_data_io_socket.py": (
        "tests/server/test_data_io_socket.py",
    ),
    "server/services/nautilus_bridge/replay/shared_inputs.py": (
        "tests/server/test_nautilus_bridge_shared_inputs.py",
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/server/test_data_io_socket.py",
        "tests/factors/test_alpha_plan_bundle_adjustment.py",
        "tests/factors/test_bundle_data_column_refs.py",
        "tests/server/test_native_worker_acceptance_fixture.py",
    ),
    "server/services/nautilus_bridge/shared_inputs.py": (
        "tests/server/test_nautilus_bridge_shared_inputs.py",
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/server/test_data_io_socket.py",
        "tests/factors/test_alpha_plan_bundle_adjustment.py",
        "tests/factors/test_bundle_data_column_refs.py",
    ),
    "server/services/nautilus_bridge/term_curve_data.py": (
        "tests/factors/test_generic_term_curve_batch.py",
        "tests/server/test_nautilus_bridge_data_contract.py",
    ),
    "server/services/nautilus_bridge/source_registry.py": (
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
        "tests/server/test_bundle_data_column_declarations.py",
    ),
    "web/app/src/charts/factor-result.ts": ("tests/release/test_configuration_editor_frontend.py", "tests/scripts/test_mobile_chart_expand_browser.py", "tests/server/test_asset_bundles.py", "tests/scripts/test_nonbar_factor_browser.py"),
    "web/app/src/components/factor-results.tsx": ("tests/release/test_configuration_editor_frontend.py", "tests/scripts/test_mobile_chart_expand_browser.py", "tests/server/test_asset_bundles.py", "tests/scripts/test_nonbar_factor_browser.py"),
    "web/app/src/charts/workbench/factor-chart.tsx": ("tests/release/test_configuration_editor_frontend.py", "tests/scripts/test_mobile_chart_expand_browser.py", "tests/server/test_asset_bundles.py", "tests/scripts/test_nonbar_factor_browser.py"),
    "tests/benchmarks/verify_v16_closeout.py": ("tests/benchmarks/test_v16_closeout.py", "tests/server/test_job_dispatch_executors.py", "tests/server/test_job_dispatch_planning.py"),
    "tests/benchmarks/test_v16_closeout.py": ("tests/benchmarks/test_v16_closeout.py",),
    "tests/benchmarks/verify_closeout_result_view.mjs": ("tests/benchmarks/test_v16_closeout.py",),
    "tests/benchmarks/peer_window_factors.py": ("tests/benchmarks/test_peer_window_factors.py", "tests/benchmarks/test_fund_fee_compatibility.py", "tests/server/test_research_column_jobs.py"),
    "tests/benchmarks/test_peer_window_factors.py": ("tests/benchmarks/test_peer_window_factors.py",),
    "tests/benchmarks/verify_peer_descriptive_rules.py": ("tests/benchmarks/test_peer_window_factors.py", "tests/benchmarks/test_fund_fee_compatibility.py", "tests/server/test_research_column_jobs.py"),
    "tests/benchmarks/verify_fund_fof_groups.py": ("tests/benchmarks/test_fund_fof_compatibility.py", "tests/server/test_research_column_jobs.py"),
    "tests/benchmarks/test_fund_fof_compatibility.py": ("tests/benchmarks/test_fund_fof_compatibility.py",),
    "tests/benchmarks/verify_fund_fip_groups.py": ("tests/benchmarks/test_fund_fip_compatibility.py", "tests/benchmarks/test_fund_fof_compatibility.py", "tests/server/test_research_column_jobs.py"),
    "tests/benchmarks/verify_fund_cash_clock.py": ("tests/benchmarks/test_fund_fip_compatibility.py",),
    "tests/benchmarks/test_fund_fip_compatibility.py": ("tests/benchmarks/test_fund_fip_compatibility.py",),
    "tests/benchmarks/fund_snapshot_fixture.py": ("tests/benchmarks/test_fund_contract_compatibility.py", "tests/benchmarks/test_fund_fip_compatibility.py", "tests/server/test_research_column_jobs.py"),
    "tests/benchmarks/verify_fund_contract_events.py": ("tests/benchmarks/test_fund_contract_compatibility.py", "tests/server/test_research_column_jobs.py"),
    "tests/benchmarks/test_fund_contract_compatibility.py": ("tests/benchmarks/test_fund_contract_compatibility.py",),
    "tests/benchmarks/verify_fund_result_model.mjs": ("tests/benchmarks/test_fund_contract_compatibility.py", "tests/benchmarks/test_fund_fip_compatibility.py"),
    "tests/benchmarks/verify_fund_fee_snapshot.py": ("tests/benchmarks/test_fund_fee_compatibility.py", "tests/server/test_research_column_jobs.py"),
    "tests/benchmarks/test_fund_fee_compatibility.py": ("tests/benchmarks/test_fund_fee_compatibility.py",),
    "tests/benchmarks/verify_declared_research_job.py": ("tests/server/test_research_column_jobs.py", "tests/benchmarks/test_leomax_queue_job.py", "tests/benchmarks/test_fund_fee_compatibility.py"),
    "tests/benchmarks/managed_job_containers.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py"),
    "tests/scripts/test_manager_service_publication.py": ("tests/scripts/test_manager_service_publication.py",),
    "tests/benchmarks/managed_job_probe.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py", "tests/scripts/test_manager_service_publication.py"),
    "tests/benchmarks/managed_job_realm.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py"),
    "tests/benchmarks/managed_job_snapshot.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py"),
    "tests/benchmarks/managed_job_source.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py"),
    "tests/benchmarks/preflight_managed_snapshot.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py"),
    "tests/benchmarks/fixtures/managed-image-admissions/queue.json": ("tests/benchmarks/test_managed_job_chain.py",),
    "tests/benchmarks/fixtures/managed-image-admissions/couch.json": ("tests/benchmarks/test_managed_job_chain.py",),
    "tests/benchmarks/package_leomax_managed_runner_patch.py": ("tests/benchmarks/test_managed_job_chain.py",),
    "tests/benchmarks/package_leomax_service_fix.py": ("tests/benchmarks/test_managed_job_chain.py",),
    "tests/benchmarks/fixtures/managed-image-admissions/startup-failure.json": ("tests/benchmarks/test_managed_job_chain.py",),
    "tests/benchmarks/fixtures/managed-image-admissions/run-source-failure.json": ("tests/benchmarks/test_managed_job_chain.py",),
    "tests/benchmarks/fixtures/managed-image-admissions/job-list-failure.json": ("tests/benchmarks/test_managed_job_chain.py",),
    "tests/benchmarks/run_leomax_managed_job.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py"),
    "tests/benchmarks/package_leomax_managed_job.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py"),
    "tests/benchmarks/test_managed_job_chain.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py"),
    "tests/benchmarks/test_managed_job_snapshot.py": ("tests/benchmarks/test_managed_job_chain.py", "tests/benchmarks/test_managed_job_snapshot.py"),
    "tests/benchmarks/test_leomax_queue_job.py": ("tests/benchmarks/test_leomax_queue_job.py",),
    "server/services/product_tree.py": ("tests/products/test_product_path_selection.py", "tests/benchmarks/test_leomax_queue_job.py"),
    "server/modules/products/product_path_selection.py": ("tests/products/test_product_path_selection.py", "tests/benchmarks/test_leomax_queue_job.py"),
    "server/services/data_availability.py": ("tests/data/test_data_availability.py", "tests/benchmarks/test_leomax_queue_job.py"),
    "server/services/product_liquidity.py": ("tests/data/test_product_liquidity.py", "tests/benchmarks/test_leomax_queue_job.py"),
    "tests/benchmarks/leomax_queue_job_probe.py": ("tests/benchmarks/test_leomax_queue_job.py",),
    "tests/benchmarks/run_leomax_queue_job.py": ("tests/benchmarks/test_leomax_queue_job.py",),
    "tests/benchmarks/package_leomax_queue_job.py": ("tests/benchmarks/test_leomax_queue_job.py",),
    "tests/benchmarks/run_leomax_keycloak.py": ("tests/benchmarks/test_leomax_keycloak.py",),
    "tests/benchmarks/leomax_keycloak_probe.py": ("tests/benchmarks/test_leomax_keycloak.py",),
    "tests/benchmarks/package_leomax_keycloak.py": ("tests/benchmarks/test_leomax_keycloak.py",),
    "tests/benchmarks/test_leomax_keycloak.py": ("tests/benchmarks/test_leomax_keycloak.py",),
    "tests/benchmarks/admit_leomax_couchdb.py": ("tests/benchmarks/test_leomax_couchdb.py",),
    "tests/benchmarks/package_leomax_couchdb.py": ("tests/benchmarks/test_leomax_couchdb.py",),
    "tests/benchmarks/test_leomax_couchdb.py": ("tests/benchmarks/test_leomax_couchdb.py",),
    "server/services/factor_inputs/resolver.py": ("tests/benchmarks/test_leomax_queue_job.py", "tests/server/test_run_spec_factor_resolution.py", "tests/server/test_research_column_jobs.py"),
    "server/jobs/dispatch/dispatcher.py": ("tests/server/test_job_dispatch_runner.py", "tests/server/test_job_dispatch_outbox.py", "tests/server/test_job_dispatch_planning.py"),
    "sources/research.py": ("tests/server/test_research_column_jobs.py",),
    "server/modules/research/research_column_routes.py": ("tests/server/test_research_column_jobs.py",),
    "server/modules/research/__init__.py": ("tests/server/test_research_column_jobs.py", "tests/server/test_research_job_lifecycle.py"),
    "tests/benchmarks/verify_fund_provider.py": ("tests/server/test_research_columns.py",),
    "traderesearch_data/research/__init__.py": ("tests/server/test_research_columns.py",),
    "traderesearch_data/research/columns.py": ("tests/server/test_research_columns.py",),
    "traderesearch_data/research/catalog.py": ("tests/server/test_research_columns.py",),
    "server/jobs/factor_analysis/research_columns.py": ("tests/server/test_research_columns.py", "tests/server/test_research_column_jobs.py"),
    "traderesearch_data/shared_cache.py": (
        "tests/server/test_shared_columnar_cache.py",
        "tests/server/test_shared_cache_compose.py",
        "tests/server/test_nautilus_bridge_shared_inputs.py",
    ),
    "tests/server/test_shared_columnar_cache.py": (
        "tests/server/test_shared_columnar_cache.py",
    ),
    "traderesearch_data/bundles.py": (
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/server/test_source_bundle_manifests.py",
    ),
    "traderesearch_data/__init__.py": (
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/server/test_source_bundle_manifests.py",
    ),
    "sources/Local/bundle.json": (
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/server/test_source_bundle_manifests.py",
    ),
    "tests/nautilus_source_fixture.py": (
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
    ),
    "server/services/product_catalog_projection.py": (
        "tests/products/test_product_source_projection.py",
    ),
    "server/manager/http/job_proxy_routes.py": (
        "tests/server/test_nautilus_preview_routes.py",
    ),
    "sources/LocalCNFutures/CNFutures.py": (
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
        "tests/products/test_product_source_projection.py",
    ),
    "sources/LocalCNFutures/nautilus_adapter.py": (
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
        "tests/products/test_product_source_projection.py",
    ),
    "sources/LocalCNFutures/nautilus_catalog.py": (
        "tests/products/test_local_signal_scan.py",
        "tests/server/test_local_cnfutures_series_catalog.py",
        "tests/server/test_nautilus_catalog_staging.py",
        "tests/server/test_nautilus_bridge_catalog.py",
        "tests/server/test_source_bundle_manifests.py",
        "tests/products/test_product_source_projection.py",
    ),
    "tools/data/types/__init__.py": (
        "tests/factors/test_bundle_data_column_refs.py",
        "tests/factors/test_adjusted_data_column_composition.py",
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/server/test_product_market_data_projections.py",
    ),
    "tools/data/types/product_ts_data_col.py": (
        "tests/factors/test_bundle_data_column_refs.py",
        "tests/factors/test_adjusted_data_column_composition.py",
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/server/test_product_market_data_projections.py",
        "tests/server/test_nautilus_catalog_staging.py",
    ),
    "sources/registry.py": (
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
        "tests/products/test_product_source_projection.py",
    ),
    "tools/data/source_catalog.py": (
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
        "tests/products/test_product_source_projection.py",
    ),
    "tools/data/providers/DataProviderProductTS.py": (
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
        "tests/products/test_product_source_projection.py",
    ),
    "server/jobs/dispatch/node_market.py": (
        "tests/server/test_execution_node_market.py",
        "tests/server/test_job_dispatch_preflight.py",
        "tests/server/test_job_dispatch_executors.py",
    ),
    "server/jobs/dispatch/node_service.py": (
        "tests/server/test_execution_node_transport.py",
        "tests/server/test_job_dispatch_executors.py",
    ),
    "server/jobs/dispatch/remote.py": (
        "tests/server/test_execution_node_transport.py",
        "tests/server/test_job_dispatch_executors.py",
        "tests/server/test_job_dispatch_celery.py",
    ),
    "server/manager/http/catalog_routes.py": (
        "tests/server/test_manager_catalog_installed_bundles.py",
        "tests/server/test_product_market_data_projections.py",
        "tests/server/test_product_path_selection_series.py",
        "tests/server/test_product_tree_bounded_projection.py",
        "tests/server/test_product_tree_page_index.py",
    ),
    "server/manager/http/federation/public_data.py": (
        "tests/server/test_federated_public_data.py",
        "tests/server/test_nautilus_bridge_adjustment_inputs.py",
    ),
    "server/manager/services/execution_adjustments.py": (
        "tests/server/test_execution_adjustment_inputs.py",
        "tests/server/test_nautilus_bridge_adjustment_inputs.py",
    ),
    "server/modules/nautilus_workbench/execution_nodes.py": (
        "tests/server/test_execution_node_data_columns.py",
        "tests/server/test_execution_node_market.py",
        "tests/server/test_bundle_data_column_declarations.py",
    ),
    "tools/parameters/DataColumnParam.py": (
        "tests/factors/test_bundle_data_column_refs.py",
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/server/test_nautilus_bridge_catalog.py",
    ),
    "traderesearch_data/nautilus.py": (
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
    ),
    "server/manager/http/strategy_library_routes.py": (
        "tests/server/test_strategy_library.py",
        "tests/scripts/test_worktree_manager_client_app.py::test_strategy_library_patch_uses_manager_application_route",
    ),
    "server/manager/storage/account_domain/factor_version_sync.py": (
        "tests/server/test_versioning_revisions.py",
        "tests/server/test_strategy_catalog_sync.py",
    ),
    "server/manager/storage/account_domain/local.py": (
        "tests/server/test_versioning_revisions.py",
        "tests/server/test_strategy_catalog_sync.py",
        "tests/server/test_account_domain_compact_identity.py",
    ),
    "server/manager/storage/account_domain/service.py": (
        "tests/server/test_versioning_revisions.py",
        "tests/server/test_strategy_catalog_sync.py",
        "tests/scripts/test_worktree_manager_account_domain_sync.py",
    ),
    "server/manager/storage/account_domain/strategy_sync.py": (
        "tests/server/test_strategy_catalog_sync.py",
    ),
    "server/services/factor_strategy_templates.py": (
        "tests/server/test_strategy_library.py",
        "tests/server/test_strategy_plans.py",
    ),
    "server/services/frozen_product_scope.py": (
        "tests/server/test_frozen_product_scope.py",
        "tests/server/test_strategy_plans.py",
    ),
    "server/services/strategy_bindings.py": (
        "tests/server/test_strategy_library.py",
        "tests/server/test_strategy_plans.py",
    ),
    "server/services/strategy_library/service.py": (
        "tests/server/test_strategy_library.py",
        "tests/server/test_strategy_catalog_sync.py",
    ),
    "server/services/strategy_plans.py": (
        "tests/server/test_strategy_plans.py",
    ),
    "tools/strategy_contract/spec.py": (
        "tests/cli/test_strategy_commands.py",
        "tests/server/test_strategy_plans.py",
        "tests/server/test_run_input_inspection.py",
    ),
    "tools/strategy_contract/source_inspection.py": (
        "tests/cli/test_strategy_actor.py",
        "tests/server/test_run_input_inspection.py",
        "tests/server/test_strategy_library.py",
        "tests/server/test_strategy_plans.py",
    ),
    "tools/data/sqlite/account_manager/product_group.py": (
        "tests/products/test_product_group_revisions.py",
        "tests/products/test_product_group_subjects.py",
        "tests/server/test_manager_catalog_product_group_write.py",
    ),
    "tools/data/sqlite/factor_source_versions.py": (
        "tests/server/test_versioning_revisions.py",
        "tests/data/test_factor_source_versions.py",
    ),
}
# App-only image assembly shares the full public image's admission, native
# identity and actual CLI-package contracts. Unknown release tools still use
# FULL; this explicit boundary avoids rerunning unrelated UI/data suites on
# every integration of the same already-qualified assembler change.
EXACT_PATH_TESTS["scripts/server/public_incremental_image.py"] = EXACT_PATH_TESTS[
    "deploy/docker/factortester-public/FactorTester.Dockerfile"
]

FACTOR_PLAN_TESTS = (
    "tests/factors/test_bar_search.py",
    "tests/factors/test_complex_match_rust.py",
    "tests/factors/test_shared_timeline.py",
    "tests/factors/test_panel_timeline.py",
    "tests/factors/test_signal_alignment.py",
    "tests/factors/test_groupby_scope.py",
    "tests/factors/test_groupby_scope_derived_missing.py",
    "tests/factors/test_groupby_scope_arg_extreme_edges.py",
    "tests/server/test_factor_session_rolling.py",
    "tests/factors/test_bar_counts.py",
    "tests/factors/test_runtime_boundaries.py",
    "tests/factors/test_alpha_batch_plan.py",
    "tests/factors/test_factor_rust_bridge.py",
    "tests/factors/test_groupby_scope_streaming.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_expression_runtime.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_signal_batch.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_scope_runtime.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_signal_runtime.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_identity_and_spec.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_term_structure_batch.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_factor_plan_multi_output.py",
    "vendor/py-alpha-lib/py-binding/python/tests/test_factor_semantics.py",
    "tests/server/test_factor_calendar_window.py",
    "tests/server/test_nautilus_bridge_factor_stream.py",
)
for _path in (
    "tools/factors/FactorExpr.py",
    "tools/factors/__init__.py",
    "tools/factors/__init__.py",
    "tools/factors/adapters/alpha/planning/batch.py",
    "tools/factors/evaluation/alpha_batch_plan.py",
    "tools/factors/host/scopes/groupby.py",
    "tools/factors/adapters/alpha/scopes/groupby.py",
    "tools/factors/evaluation/timeline.py",
    "vendor/py-alpha-lib/py-binding/python/alpha/factor/timeline.py",
    "vendor/py-alpha-lib/py-binding/python/alpha/factor/plan.py",
    "vendor/py-alpha-lib/py-binding/python/alpha/factor/scope.py",
    "tools/factors/host/rolling/builder.py",
    "tools/factors/adapters/alpha/rolling/builder.py",
    "vendor/py-alpha-lib/py-binding/python/alpha/factor/operators/rolling.py",
    "vendor/py-alpha-lib/py-binding/python/alpha/factor/operators/rolling.py",
    "vendor/py-alpha-lib/py-binding/python/alpha/factor/semantics.py",
    "vendor/py-alpha-lib/py-binding/python/alpha/factor/semantics.py",
    "tools/factors/factor_param_resolution.py",
    "vendor/py-alpha-lib/alpha-algo/src/algo/factor_plan.rs",
    "vendor/py-alpha-lib/alpha-algo/src/algo/panel_plan.rs",
    "vendor/py-alpha-lib/alpha-algo/src/algo/session_window.rs",
    "vendor/py-alpha-lib/py-binding/src/lib.rs",
    "native/nautilus_factor_bridge/src/lib.rs",
    "native/nautilus_factor_bridge/src/plan.rs",
    "native/nautilus_factor_bridge/src/boundary.rs",
    "native/nautilus_factor_bridge/src/family.rs",
    "native/nautilus_factor_bridge/src/runtime.rs",
    "native/nautilus_factor_bridge/src/output.rs",
    "native/factortester_nautilus_runtime/src/lib.rs",
    "native/factortester_nautilus_runtime/Cargo.toml",
    "native/factortester_nautilus_runtime/Cargo.lock",
    "native/factortester_nautilus_runtime/pyproject.toml",
    "native/factortester_nautilus_runtime/LICENSE",
    "native/factortester_nautilus_runtime/README.md",
    "vendor/py-alpha-lib/alpha-algo/src/algo/factors_ext_cross.rs",
    "vendor/py-alpha-lib/alpha-algo/src/algo/factors_ext_rolling.rs",
    "native/nautilus_factor_bridge/src/replay.rs",
    "native/nautilus_factor_bridge/examples/catalog_replay.rs",
    "tests/benchmarks/bench_native_factor_replay.py",
    "native/nautilus_factor_bridge/tests/catalog_runtime.rs",
    "native/nautilus_factor_bridge/Cargo.toml",
    "native/nautilus_factor_bridge/Cargo.lock",
    "vendor/py-alpha-lib/alpha-algo/examples/bench_panel_barrier.rs",
    "vendor/py-alpha-lib/alpha-algo/examples/bench_window_memory.rs",
):
    EXACT_PATH_TESTS[_path] = FACTOR_PLAN_TESTS
EXACT_PATH_TESTS["tools/factors/evaluation/batch.py"] = (
    "tests/factors/test_ic_batch_evaluation.py",
    "tests/factors/test_ic_batch_release.py",
    "tests/server/test_factor_evaluation_frozen_input.py",
)
INCREMENTAL_FACTOR_TESTS = (*FACTOR_PLAN_TESTS,
    "tests/factors/test_factor_incremental_compile.py",
    "tests/factors/test_factor_incremental_rolling_window.py",
    "tests/factors/test_factor_incremental_cross_sectional.py",
    "tests/factors/test_factor_batch_streaming_reconciliation.py",
    "tests/factors/test_multi_streaming_plan.py",
    "tests/factors/test_runtime_boundaries.py",
    "tests/factors/test_session_aware_shift.py",
)
EXACT_PATH_TESTS["tools/factors/evaluation/incremental.py"] = INCREMENTAL_FACTOR_TESTS
for _path in (
    "tools/factors/adapters/alpha/execution/incremental.py",
    "tools/factors/adapters/alpha/planning/incremental.py",
    "tools/factors/evaluation/alpha_incremental.py",
):
    EXACT_PATH_TESTS[_path] = INCREMENTAL_FACTOR_TESTS
ALPHA_INPUT_ADAPTER_TESTS = (
    "tests/factors/test_adjusted_data_column_composition.py",
    "tests/factors/test_alpha_batch_plan.py",
    "tests/factors/test_alpha_plan_bundle_adjustment.py",
    "tests/factors/test_bundle_data_column_refs.py",
    "tests/factors/test_data_present_mask.py",
    "tests/factors/test_factor_incremental_compile.py",
    "tests/factors/test_term_structure_expr.py",
    "tests/factors/test_expression_package_boundary.py",
    "tests/scripts/test_select_affected_tests.py",
)
for _path in (
    "tools/factors/adapters/alpha/inputs/__init__.py",
    "tools/factors/adapters/alpha/inputs/batch.py",
    "tools/factors/adapters/alpha/inputs/columns.py",
    "tools/factors/adapters/alpha/inputs/term_curve.py",
    "tools/factors/evaluation/alpha_context.py",
    "tools/factors/evaluation/column_inputs.py",
    "tools/factors/evaluation/term_curve.py",
):
    EXACT_PATH_TESTS[_path] = ALPHA_INPUT_ADAPTER_TESTS
EXACT_PATH_TESTS["tools/factors/evaluation/calendar_window.py"] = (
    "tests/server/test_factor_calendar_window.py",
    "tests/server/test_factor_session_rolling.py",
    "tests/server/test_nautilus_catalog_staging.py",
)
EXACT_PATH_TESTS["tools/factors/factor_param_resolution.py"] = (
    *FACTOR_PLAN_TESTS,
    "tests/server/test_factor_param_resolver.py",
    "tests/server/test_factor_param_dependency_ref_resolution.py",
    "tests/server/test_factor_param_resolution_caching.py",
)
# Alpha is now a gitlink. Legacy paths remain mapped only for removal diffs.
ALPHA_RUNTIME_TESTS = (*FACTOR_PLAN_TESTS, *INCREMENTAL_FACTOR_TESTS,
    "tests/scripts/test_nautilus_extension_build.py",
    "tests/server/test_nautilus_strategy_family_replay.py")
LATEX_QUERY_TESTS = (*FACTOR_PLAN_TESTS,
    "tests/server/test_alpha_formula_preview.py",
    "tests/scripts/test_factor_preview_latex_consistency.py",
    "vendor/py-alpha-lib/py-binding/python/tests/test_factor_presentation.py",
    "tests/factors/test_alpha_intermediate_queries.py",
    "tests/factors/test_latex_operator_semantics.py",
    "tests/factors/test_parameter_latex.py",
    "tests/factors/test_intermediate_latex_name.py",
    "tests/factors/test_factor_expr_contracts.py",
    "tests/factors/test_factor_family_alias.py",
    "tests/factors/test_factor_run_result.py",
    "tests/factors/test_ic_batch_evaluation.py",
    "tests/factors/test_ic_batch_release.py",
    "tests/factors/test_test_result_lifecycle.py",
    "tests/server/test_factor_series_nested_layers.py",
    "tests/server/test_factor_evaluation_frozen_input.py",
    "tests/server/test_nautilus_strategy_family_replay.py")
ALPHA_RUNTIME_TESTS = (*ALPHA_RUNTIME_TESTS, *LATEX_QUERY_TESTS,
    "vendor/py-alpha-lib/py-binding/python/tests/test_batch_category_distance.py")
for _path in (
    "tools/factors/FactorFamily.py", "tools/factors/adapters/alpha/evaluation/factor.py",
    "tools/factors/adapters/alpha/evaluation/run_result.py", "tools/factors/FactorTester.py",
    "tools/factors/evaluation/batch.py",
    "tools/analytics/factor_analysis/ic.py",
    "server/jobs/ic_analysis/execution.py", "server/jobs/factor_analysis/evaluation.py",
    "tools/factors/host/presentation.py", "tools/factors/host/expression.py",
    "tools/factors/host/bar_search.py", "tools/factors/host/composite.py",
    "tools/factors/host/cross_sectional.py", "tools/factors/host/scopes/groupby.py",
    "tools/factors/host/refs.py", "tools/factors/host/scopes/lookback.py",
    "vendor/py-alpha-lib/py-binding/python/alpha/factor/operators/search/match.py", "vendor/py-alpha-lib/py-binding/python/alpha/factor/expression/nodes/operations.py",
    "tools/factors/host/rolling/builder.py", "tools/factors/host/shift.py",
    "tools/factors/host/signal_align.py", "tools/factors/host/term_structure.py",
    "tools/factors/adapters/alpha/presentation.py",
    "tools/factors/adapters/alpha/expression.py",
    "tools/factors/adapters/alpha/bar_search.py",
    "tools/factors/adapters/alpha/composite.py",
    "tools/factors/adapters/alpha/cross_sectional.py",
    "tools/factors/adapters/alpha/scopes/groupby.py",
    "tools/factors/adapters/alpha/refs.py",
    "tools/factors/adapters/alpha/scopes/lookback.py",
    "tools/factors/adapters/alpha/rolling/builder.py",
    "tools/factors/adapters/alpha/shift.py",
    "tools/factors/adapters/alpha/signal_align.py",
    "tools/factors/adapters/alpha/term_structure.py",
):
    EXACT_PATH_TESTS[_path] = LATEX_QUERY_TESTS
EXACT_PATH_TESTS["tools/factors/host/expression.py"] = (
    *EXACT_PATH_TESTS["tools/factors/host/expression.py"],
    "tests/factors/test_factor_expr_incremental.py",
)
EXACT_PATH_TESTS["tools/factors/adapters/alpha/expression.py"] = (
    *EXACT_PATH_TESTS["tools/factors/adapters/alpha/expression.py"],
    "tests/factors/test_factor_expr_incremental.py",
)
for _path in (
    "server/modules/shared/factor_preview_latex.py", "server/modules/factors/formula.py",
    "server/modules/factors/__init__.py",
):
    EXACT_PATH_TESTS[_path] = ("tests/server/test_alpha_formula_preview.py",
        "tests/scripts/test_factor_preview_latex_consistency.py")
EXACT_PATH_TESTS["server/manager/http/job_proxy_routes.py"] = (
    *EXACT_PATH_TESTS["server/manager/http/job_proxy_routes.py"],
    "tests/server/test_alpha_formula_preview.py",
)
CLI_NAMING_TESTS = (
    "tests/cli/test_traderesearch_naming.py", "tests/cli/test_entrypoint_bootstrap.py",
    "tests/cli/test_multi_port_config.py", "tests/cli/test_http_session.py",
    "tests/cli/test_manager_commands.py", "tests/cli/test_manager_cli_subprocess.py",
    "tests/cli/test_manager_access.py", "tests/release/test_client_package_layout.py",
    "tests/release/test_bundled_runtime_activation.py",
    "tests/cli/test_manager_tls_trust.py",
)
for _path in (
    "tools/cli/app.py", "tools/cli/manager_app.py", "tools/cli/__init__.py",
    "tools/cli/manager/client.py",
    "tools/cli/core/display.py", "tools/cli/http.py", "tools/cli/pyproject.toml",
    "tools/cli/bootstrap/__init__.py", "tools/cli/manager/config.py",
    "tools/cli/manager/commands.py", "tools/cli/manager/factortester_commands.py",
    "tools/cli/commands/auth.py", "tools/cli/commands/agent.py", "tools/cli/commands/protocol.py",
    "tools/cli/commands/client_release.py", "tools/cli/commands/research.py",
    "tools/cli/release/materialize.py", "scripts/release/assets.py",
):
    EXACT_PATH_TESTS[_path] = CLI_NAMING_TESTS
EXACT_PATH_TESTS["vendor/py-alpha-lib"] = ALPHA_RUNTIME_TESTS
EXACT_PATH_TESTS["tools/cli/release/research_reporting/local_publication.py"] = (
    "tests/release/test_local_sync_baseline.py",
    "tests/release/test_local_report_attach_manager.py",
    "tests/server/test_catalog_report_client_sync.py",
    "tests/release/test_local_research_rpc.py",
    "tests/server/test_client_local_report_publication.py",
    "tests/server/test_client_server_research_import.py",
    "tests/server/test_local_report_publication.py",
)
for _path in (
    "tools/cli/release/research_reporting/local_auto_sync.py",
    "tools/cli/release/research_reporting/local_pull.py",
    "tools/cli/release/research_reporting/local_catalog_import.py",
    "tools/cli/release/research_reporting/local_server_reports.py",
    "tools/cli/release/research_reporting/local_catalog.py",
    "tools/cli/release/research_reporting/local_sync_baseline.py",
):
    EXACT_PATH_TESTS[_path] = (
        "tests/release/test_local_sync_baseline.py",
        "tests/release/test_local_report_attach_manager.py",
        "tests/release/test_local_research_rpc.py",
        "tests/server/test_catalog_report_client_sync.py",
        "tests/server/test_client_local_report_publication.py",
        "tests/release/test_local_server_reports.py",
        "tests/release/test_local_research_catalog.py",
    )
EXACT_PATH_TESTS["server/manager/services/research_couchdb_publication.py"] = (
    "tests/server/test_research_couchdb_publication.py",
    "tests/server/test_local_report_publication.py",
    "tests/server/test_client_local_report_publication.py",
    "tests/server/test_federated_local_report.py",
    "tests/server/test_couchdb_research_versions.py",
)
EXACT_PATH_TESTS["server/jobs/storage/couchdb_research_versions.py"] = (
    "tests/server/test_couchdb_research_versions.py",
    "tests/server/test_couchdb_research_publication.py",
    "tests/server/test_research_couchdb_publication.py",
    "tests/server/test_local_report_publication.py",
    "tests/server/test_client_local_report_publication.py",
    "tests/server/test_catalog_report_client_sync.py",
    "tests/server/test_federated_local_report.py",
)
EXACT_PATH_TESTS["server/manager/http/research_catalog_routes.py"] = (
    "tests/server/test_research_catalog.py",
    "tests/server/test_research_catalog_keycloak_reads.py",
    "tests/server/test_research_catalog_keycloak_session.py",
    "tests/server/test_research_branches.py",
    "tests/server/test_research_keycloak_share_links.py",
    "tests/server/test_research_couchdb_publication_routes.py",
    "tests/server/test_federated_local_report.py",
    "tests/server/test_federated_public_data.py",
)
EXACT_PATH_TESTS["server/manager/services/research_catalog.py"] = (
    "tests/server/test_research_catalog.py",
    "tests/server/test_research_catalog_keycloak_reads.py",
    "tests/server/test_research_catalog_keycloak_session.py",
    "tests/server/test_research_catalog_sync.py",
    "tests/server/test_research_branches.py",
    "tests/server/test_research_keycloak_share_links.py",
    "tests/server/test_research_principal_identity.py",
    "tests/server/test_research_profile_keycloak_branch.py",
    "tests/server/test_research_transfer_keycloak.py",
    "tests/server/test_server_research_collaboration.py",
    "tests/release/test_report_collaboration_workflow.py",
)
EXACT_PATH_TESTS["tools/cli/commands/research_report_scope_identity.py"] = (
    "tests/release/test_report_collaboration_workflow.py",
    "tests/release/test_local_research_rpc.py",
    "tests/server/test_client_local_report_publication.py",
)
EXACT_PATH_TESTS["scripts/test/keycloak_research_grant_smoke.py"] = (
    "tests/server/test_research_catalog_keycloak_reads.py",
    "tests/server/test_keycloak_research_stage.py",
)
EXACT_PATH_TESTS["scripts/test/research_publication_keycloak_couch_smoke.py"] = (
    "tests/server/test_research_couchdb_publication_routes.py",
    "tests/server/test_research_couchdb_publication.py",
    "tests/server/test_local_report_publication.py",
)
for _path in (
    "tools/cli/release/research_reporting/local_rpc.py",
    "tools/cli/release/research_reporting/local_server_research.py",
    "apple/Sources/Features/Web/LocalResearchBridge.swift",
    "apple/Tests/LocalResearchBridgeWebKitTests.swift",
):
    EXACT_PATH_TESTS[_path] = (
        "tests/release/test_local_research_rpc.py",
        "tests/server/test_client_server_research_import.py",
        "tests/server/test_client_local_report_publication.py",
    )
for _path in ("apple/Sources/Networking/ManagerSessionTokenStore.swift",
              "tests/fixtures/manager_session_token_isolation.swift"):
    EXACT_PATH_TESTS[_path] = ("tests/release/test_manager_session_token_isolation.py",)
ALPHA_PLAN_ADAPTER_TESTS = (
    "tests/factors/test_alpha_batch_plan.py",
    "tests/factors/test_alpha_plan_bundle_adjustment.py",
    "tests/factors/test_bar_counts.py",
    "tests/factors/test_category_bool_ref.py",
    "tests/factors/test_complex_match_rust.py",
    "tests/factors/test_expression_package_boundary.py",
    "tests/factors/test_factor_expr_contracts.py",
    "tests/factors/test_factor_incremental_compile.py",
    "tests/factors/test_observed_signal_alignment.py",
    "tests/scripts/test_select_affected_tests.py",
)
for _path in (
    "tools/factors/evaluation/alpha_host_lowering.py",
    "tools/factors/adapters/alpha/planning/__init__.py",
    "tools/factors/adapters/alpha/planning/context.py",
    "tools/factors/adapters/alpha/planning/eligibility.py",
    "tools/factors/adapters/alpha/planning/lowering.py",
    "tools/factors/evaluation/alpha_plan_spec.py",
    "tools/factors/adapters/alpha/planning/spec.py",
):
    EXACT_PATH_TESTS[_path] = ALPHA_PLAN_ADAPTER_TESTS
SIGNAL_ALIGNMENT_TESTS = (
    "tests/factors/test_signal_alignment.py",
    "tests/factors/test_observed_signal_alignment.py",
    "tests/factors/test_source_imports.py",
    "tests/benchmarks/test_paper_factor_values.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_signal_runtime.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_signal_batch.py",
    "vendor/py-alpha-lib/py-binding/python/tests/test_factor_signal_gap.py",
)
EXACT_PATH_TESTS["tools/factors/evaluation/signal_alignment.py"] = SIGNAL_ALIGNMENT_TESTS
EXACT_PATH_TESTS["tests/benchmarks/test_paper_factor_values.py"] = SIGNAL_ALIGNMENT_TESTS
EXACT_PATH_TESTS[".gitmodules"] = ("tests/scripts/test_nautilus_extension_build.py",)
EXACT_PATH_TESTS["scripts/test_alpha_nautilus_adapter.py"] = ("tests/scripts/test_nautilus_extension_build.py",)
EXACT_PATH_TESTS["tests/factors/test_bar_counts.py"] = ("tests/factors/test_bar_counts.py",)
EXACT_PATH_TESTS["tests/factors/test_runtime_boundaries.py"] = ("tests/factors/test_runtime_boundaries.py",)
EXACT_PATH_TESTS["tests/server/test_catalog_streaming_limits.py"] = ("tests/server/test_catalog_streaming_limits.py",)
EXACT_PATH_TESTS["tests/factors/_scope_extrema_oracle.py"] = ("tests/factors/test_groupby_scope.py", "tests/factors/test_groupby_scope_arg_extreme_edges.py")
EXACT_PATH_TESTS["tests/factors/rolling_benchmarks/extrema.py"] = ("tests/factors/test_groupby_scope_arg_extreme_edges.py",)
EXACT_PATH_TESTS["tests/factors/test_shared_timeline.py"] = ("tests/factors/test_shared_timeline.py",)

# Shared native factor execution: retain precise hook selection for new benches
# (tests/benchmarks is intentionally not a catch-all test module).
SHARED_STRATEGY_TESTS = (
    "tests/server/test_nautilus_strategy_family_replay.py",
    "tests/server/test_nautilus_strategy_runspec.py",
    "tests/server/test_strategy_plan_freeze.py",
    "tests/server/test_catalog_streaming_limits.py",
)
EXACT_PATH_TESTS["server/modules/single_factor_test/planning.py"] = (
    *SHARED_STRATEGY_TESTS,
    "tests/server/test_job_planning_import_boundary.py",
)
EXACT_PATH_TESTS["server/jobs/planning/research_execution.py"] = (
    *SHARED_STRATEGY_TESTS,
    "tests/server/test_research_job_planning.py",
    "tests/server/test_ic_grouped_production_tracer.py",
    "tests/server/test_research_job_lifecycle.py",
    "tests/server/test_job_planning_import_boundary.py",
)
EXACT_PATH_TESTS["tests/benchmarks/bench_shared_strategy_long_replay.py"] = SHARED_STRATEGY_TESTS
EXACT_PATH_TESTS["tests/benchmarks/native_worker_cgroup.py"] = (
    "tests/benchmarks/test_native_worker_cgroup.py",
)
EXACT_PATH_TESTS["tests/benchmarks/test_native_worker_cgroup.py"] = (
    "tests/benchmarks/test_native_worker_cgroup.py",
)
EXACT_PATH_TESTS["tests/benchmarks/verify_native_celery_job.py"] = (
    *SHARED_STRATEGY_TESTS, "tests/server/test_job_dispatch_celery.py",
    "tests/server/test_native_worker_acceptance_fixture.py",
    "tests/benchmarks/test_native_worker_cgroup.py",
    "tests/server/test_nautilus_job_executor.py",
)

EXACT_PATH_TESTS["tests/benchmarks/bench_public_batch_signal_term.py"] = (
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_signal_batch.py",
    "vendor/py-alpha-lib/py-binding/python/tests/factor/test_term_structure_batch.py",
    "tests/factors/test_factor_rust_bridge.py",
)
for _path in ("tests/server/test_nautilus_strategy_family_replay.py",
              "tests/server/test_nautilus_strategy_runspec.py", "tests/server/test_strategy_plan_freeze.py"):
    EXACT_PATH_TESTS[_path] = (_path,)

_NAUTILUS_FACTOR_PLANNING_TESTS = (
    "tests/server/test_nautilus_bridge_adjustment_inputs.py",
    "tests/server/test_nautilus_bridge_factor_stream.py",
    "tests/server/test_nautilus_bridge_shared_inputs.py",
    "tests/server/test_nautilus_strategy_family_replay.py",
    "tests/server/test_nautilus_strategy_runspec.py",
)
DEVICE_CONNECTOR_TESTS = (
    "tests/cli/test_tiger_data_source_probe.py",
    "tests/cli/test_tiger_paper_ledger.py",
    "tests/scripts/test_client_broker_accounts_browser.py",
)
for _path in (
    "apple/Sources/Features/Web/ClientDataSourceBridge.swift",
    "apple/Sources/Services/ClientDataSourceModels.swift",
    "apple/Sources/Services/ClientDataSourceStore.swift",
    "apple/Sources/Services/ClientExternalSource.swift",
    "apple/Tests/ClientExternalSourceTests.swift",
):
    EXACT_PATH_TESTS[_path] = DEVICE_CONNECTOR_TESTS

EXACT_PATH_TESTS["server/jobs/dispatch/supplemental_recovery.py"] = (
    "tests/server/test_supplemental_dispatch_recovery.py",
    "tests/server/test_job_supplemental_api.py",
)
EXACT_PATH_TESTS["server/jobs/dispatch/cli.py"] = (
    "tests/server/test_supplemental_dispatch_recovery.py",
    "tests/server/test_job_dispatch_outbox.py",
)

for _research_path in (
    "tools/parameters/DataColumnParam.py", "traderesearch_data/research/columns.py",
    "server/jobs/planning/research_execution.py", "server/jobs/dispatch/research_runners.py",
):
    EXACT_PATH_TESTS[_research_path] = tuple(dict.fromkeys((*EXACT_PATH_TESTS.get(_research_path, ()),
                                                         "tests/server/test_research_column_jobs.py")))

for _path in ('web/app/src/pages/jobs.tsx','web/app/src/components/source-tasks.tsx','web/app/src/source-task-messages.ts'):
    EXACT_PATH_TESTS[_path] = ('tests/scripts/test_source_tasks_browser.py',)
EXACT_PATH_TESTS['web/app/src/i18n.ts'] = tuple(dict.fromkeys((*EXACT_PATH_TESTS.get('web/app/src/i18n.ts', ('tests/release/test_configuration_editor_frontend.py',)), 'tests/scripts/test_source_tasks_browser.py')))
EXACT_PATH_TESTS['tests/benchmarks/verify_installed_closeout.py'] = ('tests/server/test_source_tasks.py',)

EXACT_PATH_TESTS['server/manager/http/job_proxy_routes.py'] = tuple(dict.fromkeys((*EXACT_PATH_TESTS.get('server/manager/http/job_proxy_routes.py', ('tests/scripts/test_worktree_manager_client_app.py',)), 'tests/server/test_manager_local_report_identity.py')))

# Installed source tasks use the ordinary planner/executor and owner API.
for _path in (
    'server/jobs/dispatch/contract.py', 'server/jobs/dispatch/executor_app.py',
    'server/jobs/dispatch/planning.py', 'server/jobs/dispatch/service.py',
    'server/jobs/dispatch/worker_app.py', 'server/jobs/planning/research_execution.py',
    'server/manager/services/test_authoring.py', 'server/modules/research/__init__.py',
    'sources/research.py',
):
    EXACT_PATH_TESTS[_path] = tuple(dict.fromkeys((*EXACT_PATH_TESTS.get(_path, ('tests/server/test_job_dispatch_celery.py',)), 'tests/server/test_source_tasks.py')))

EXACT_PATH_TESTS["deploy/docker/factortester-server/FactorTester.Dockerfile"] = (
    EXACT_PATH_TESTS["deploy/docker/factortester-public/FactorTester.Dockerfile"]
)

PREFIX_PATH_TESTS = {
    'docs/deployment-drafts/leomax-public/': ('tests/scripts/test_leomax_execution_draft.py',),
    'server/jobs/source_tasks/': ('tests/server/test_source_tasks.py',),
    'server/modules/research/source_task_routes.py': ('tests/server/test_source_tasks.py',),
    "tools/analytics/factor_analysis/": (
        "tests/factors/test_cross_section_ic_contract.py",
        "tests/factors/test_factor_type_analysis.py",
        "tests/factors/test_ic_semantic_diagnostics.py",
        "tests/factors/test_quantile_portfolio_statistics.py",
        "tests/server/test_ic_real_market_job.py",
    ),
    "server/jobs/report_outputs/strategy_analysis/": (
        "tests/server/test_backtest_retirement.py",
        "tests/server/test_job_supplemental_api.py",
    ),
    "server/jobs/report_outputs/historical_backtest/": (
        "tests/server/test_report_outputs.py",
        "tests/server/test_job_supplemental_api.py",
    ),
    "connectors/": DEVICE_CONNECTOR_TESTS,
    "tools/testers/backtest/": (
        "tests/server/test_backtest_retirement.py",
        "tests/server/test_nautilus_job_executor.py",
        "tests/server/test_research_job_lifecycle.py",
    ),
    "server/services/nautilus_bridge/replay/factor_planning/": _NAUTILUS_FACTOR_PLANNING_TESTS,
    "vendor/py-alpha-lib/": ALPHA_RUNTIME_TESTS,
    "native/traderesearch_nautilus_runtime/": ALPHA_RUNTIME_TESTS,
    "native/nautilus_factor_bridge/": ALPHA_RUNTIME_TESTS,
    "web/app/": (
        "tests/release/test_configuration_editor_frontend.py",
        "tests/scripts/test_mobile_chart_expand_browser.py",
        "tests/server/test_asset_bundles.py",
    ),
    "web/chart-workbench/": (
        "tests/scripts/test_mobile_chart_expand_browser.py",
        "tests/server/test_asset_bundles.py",
    ),
    "static/vendor/chart-workbench/": ("tests/server/test_asset_bundles.py",),
    "static/vendor/web-app/agent/chatkit/": (
        "tests/server/test_asset_bundles.py",
        "tests/server/test_response_compression.py",
        "tests/server/test_agent_skills.py",
        "tests/scripts/test_xpert_chatkit.py",
    ),
    "static/vendor/web-app/compat/": (
        "tests/server/test_asset_bundles.py",
    ),
    "static/vendor/web-app/": (
        "tests/server/test_asset_bundles.py",
        "tests/release/test_configuration_editor_frontend.py",
    ),
    "server/services/versioning/": ("tests/server/test_versioning_revisions.py",),
}
FULL_PATHS = {
    "AGENTS.md", "conftest.py", "environment.yml", "pytest.ini",
    "pyproject.toml", "setup.cfg", "requirements.txt", "scripts/test.sh",
    ".githooks/pre-commit", ".githooks/pre-push",
}


def _git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def paths_from_name_status(data: bytes) -> set[str]:
    """Parse Git's NUL-delimited name-status format, including both rename ends."""
    tokens = data.decode("utf-8", "surrogateescape").split("\0")
    paths: set[str] = set()
    pos = 0
    while pos < len(tokens) and tokens[pos]:
        status = tokens[pos]
        pos += 1
        count = 2 if status[0] in "RC" else 1
        if pos + count > len(tokens) - 1:
            raise ValueError("incomplete Git name-status output")
        paths.update(tokens[pos : pos + count])
        pos += count
    return paths


def staged_paths() -> set[str]:
    return paths_from_name_status(
        _git("diff", "--cached", "--name-status", "-z", "--find-renames")
    )


def pushed_paths(ref_lines: str) -> set[str] | None:
    """Return None when a push cannot be bounded safely (then run all tests)."""
    if not ref_lines.strip():
        return None
    paths: set[str] = set()
    for line in ref_lines.splitlines():
        fields = line.split()
        if len(fields) != 4:
            return None
        _, local_sha, _, remote_sha = fields
        if local_sha == ZERO_SHA:  # Deleting a remote ref changes no code.
            continue
        if remote_sha == ZERO_SHA:
            try:
                remote_sha = _git("merge-base", "origin/feat", local_sha).decode().strip()
            except subprocess.CalledProcessError:
                return None
        try:
            diff = _git("diff", "--name-status", "-z", "--find-renames", remote_sha, local_sha)
        except subprocess.CalledProcessError:
            return None
        paths.update(paths_from_name_status(diff))
    return paths


# Screening-only reuses the generic Job/configuration boundary; no native replay.
for _screening_path in (
    "tests/benchmarks/verify_screening_editor.py",
    "tests/fixtures/screening_editor.tsx",
    "tests/server/screening_identity_fixture.py",
    "server/services/screening_strategy_templates.py",
    "server/services/screening_strategy_source.py",
    "server/services/screening_strategy_runs.py",
    "server/services/screening_strategy_runner.py",
):
    EXACT_PATH_TESTS[_screening_path] = ("tests/server/test_screening_strategy.py",)
EXACT_PATH_TESTS["server/jobs/dispatch/artifact_events.py"] = ("tests/server/test_dispatch_artifact_bridge.py", "tests/server/test_screening_strategy.py")
EXACT_PATH_TESTS["server/jobs/dispatch/artifact_sink.py"] = ("tests/server/test_dispatch_artifact_bridge.py", "tests/server/test_screening_strategy.py", "tests/server/test_job_dispatch_executors.py")
EXACT_PATH_TESTS["server/jobs/dispatch/contract.py"] = ("tests/server/test_job_dispatch_outbox.py::test_dispatch_message_rejects_unsafe_or_unversioned_payload", "tests/server/test_job_dispatch_outbox.py::test_dispatch_message_roundtrip_is_stable", "tests/server/test_dispatch_artifact_bridge.py", "tests/server/test_job_dispatch_executors.py", "tests/server/test_screening_strategy.py")
EXACT_PATH_TESTS["server/jobs/dispatch/executors.py"] = ("tests/server/test_job_dispatch_executors.py", "tests/server/test_screening_strategy.py")
EXACT_PATH_TESTS["server/jobs/dispatch/executor_app.py"] = (
    "tests/server/test_job_dispatch_executors.py", "tests/server/test_screening_strategy.py",
)
EXACT_PATH_TESTS["server/jobs/planning/runners.py"] = (
    "tests/server/test_job_dispatch_planning.py", "tests/server/test_screening_strategy.py",
)
EXACT_PATH_TESTS["server/services/research_configurations.py"] = (
    "tests/server/test_research_configuration_factor_identity.py",
    "tests/server/test_research_job_lifecycle.py", "tests/server/test_screening_strategy.py",
)


def select(paths: set[str] | None) -> tuple[str, list[str]]:
    if paths is None:
        return "FULL", []
    modules: set[str] = set()
    for path in paths:
        parts = Path(path).parts
        if not parts:
            return "FULL", []
        if path == "scripts/select_affected_tests.py":
            modules.add("tests/scripts/test_select_affected_tests.py")
            continue
        exact_tests = EXACT_PATH_TESTS.get(path)
        if exact_tests:
            modules.update(exact_tests)
            continue
        prefix_tests = next(
            (targets for prefix, targets in PREFIX_PATH_TESTS.items() if path.startswith(prefix)),
            None,
        )
        if prefix_tests:
            modules.update(prefix_tests)
            continue
        if path in FULL_PATHS or parts[-1] == "AGENTS.md" or parts[0] in {".github", "deploy", "environments", "third_party"}:
            return "FULL", []
        if parts[0] == "docs" or (path.endswith((".md", ".rst")) and parts[0] != "skills"):
            continue
        if parts[0] == "tests":
            if len(parts) > 1 and parts[1] == "backtest":
                modules.add("tests/server/test_backtest_retirement.py")
                continue
            if len(parts) < 3 or parts[1] not in TEST_MODULES:
                return "FULL", []
            if parts[1] == "js":
                modules.add(path if parts[-1].startswith("test_") and path.endswith(".js") and (ROOT / path).exists() else "tests/js")
                continue
            if parts[-1] in {"conftest.py", "__init__.py"}:
                modules.add(f"tests/{parts[1]}")
            elif parts[-1].startswith("test_") and path.endswith(".py"):
                modules.add(path if (ROOT / path).exists() else f"tests/{parts[1]}")
            else:
                modules.add(f"tests/{parts[1]}")
            continue
        if parts[0] == "server" and len(parts) > 1:
            # Unknown server ownership is intentionally fail-closed. Do not
            # turn one Manager edit into a dozen unrelated test directories.
            return "FULL", []
        if parts[0] == "tools" and len(parts) > 2:
            name = parts[1]
            if name in IMPACT:
                modules.update(f"tests/{item}" for item in IMPACT[name])
                continue
            if name in LEAF_TEST_MODULES:
                modules.add(f"tests/{name}")
                continue
            return "FULL", []
        if parts[0] == "sources" and len(parts) > 1:
            modules.update(f"tests/{item}" for item in IMPACT["sources"])
            continue
        if parts[0] == "apple" and len(parts) > 1:
            modules.update(f"tests/{item}" for item in IMPACT["apple"])
            continue
        if parts[0] == "skills" and len(parts) > 1:
            modules.update(f"tests/{item}" for item in IMPACT["skills"])
            modules.add("tests/release/test_bundled_runtime_activation.py")
            continue
        if parts[0] == "static" and len(parts) > 1:
            modules.update(f"tests/{item}" for item in IMPACT["js"])
            continue
        return "FULL", []
    if not modules:
        return "SKIP", []
    return "SCOPED", sorted(modules)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("commit", "push"))
    args = parser.parse_args()
    try:
        paths = staged_paths() if args.phase == "commit" else pushed_paths(sys.stdin.read())
        mode, targets = select(paths)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"[test-select] Cannot classify changes: {exc}; using full suite", file=sys.stderr)
        mode, targets = "FULL", []
    print(mode)
    print(*targets, sep="\n")
    return 0


EXACT_PATH_TESTS["tools/factors/host/bar_search.py"] = FACTOR_PLAN_TESTS
EXACT_PATH_TESTS["tools/factors/adapters/alpha/bar_search.py"] = FACTOR_PLAN_TESTS
EXACT_PATH_TESTS["tests/benchmarks/bench_complex_match.py"] = ("tests/factors/test_complex_match_rust.py", "tests/factors/test_bar_search.py")


EXACT_PATH_TESTS["tests/benchmarks/freeze_paper_duration.py"] = ("tests/factors/test_alpha_intermediate_queries.py", "tests/server/test_factor_param_resolver.py", "tests/server/test_nautilus_strategy_runspec.py")

FACTOR_WARMUP_TESTS = ("tests/server/test_nautilus_factor_warmup.py", "tests/server/test_nautilus_bridge_config.py", "tests/server/test_nautilus_strategy_family_replay.py", "tests/server/test_nautilus_strategy_runspec.py", "vendor/py-alpha-lib/py-binding/python/tests/test_factor_warmup.py")
EXACT_PATH_TESTS["server/services/nautilus_bridge/warmup.py"] = FACTOR_WARMUP_TESTS
EXACT_PATH_TESTS["server/services/nautilus_bridge/replay/factor_precompute.py"] = (
    "tests/server/test_nautilus_strategy_family_replay.py",
    "tests/server/test_native_worker_acceptance_fixture.py",
)
EXACT_PATH_TESTS["server/services/nautilus_bridge/replay/strategy.py"] = (*SHARED_STRATEGY_TESTS, *FACTOR_WARMUP_TESTS)
# Keep deleted-path selection focused during the move into the package.
EXACT_PATH_TESTS["server/services/nautilus_bridge/replay/factor_plan.py"] = _NAUTILUS_FACTOR_PLANNING_TESTS
EXACT_PATH_TESTS["server/services/nautilus_bridge/replay/run_spec.py"] = (
    *_NAUTILUS_FACTOR_PLANNING_TESTS,
    "tests/server/test_nautilus_strategy_family_runspec.py",
)
EXACT_PATH_TESTS["server/services/nautilus_bridge/replay/family_policy.py"] = (
    "tests/server/test_nautilus_strategy_families.py",
    "tests/server/test_nautilus_strategy_family_replay.py",
    "tests/server/test_nautilus_strategy_runspec.py",
)
EXACT_PATH_TESTS["tools/migrations/research_configurations/snapshot_settings.py"] = (
    "tests/templates/test_legacy_group_setting_migration.py",
    "tests/templates/test_setting_snapshot_product_groups.py",
)
EXACT_PATH_TESTS["tools/migrations/research_configurations/snapshot_product_groups.py"] = (
    "tests/templates/test_setting_snapshot_product_groups.py",
)
EXACT_PATH_TESTS["server/services/research_configurations.py"] = (
    "tests/templates/test_legacy_group_setting_migration.py",
    "tests/server/test_research_configuration_factor_identity.py",
)
EXACT_PATH_TESTS["tools/migrations/research_configurations/payloads.py"] = (
    "tests/templates/test_legacy_group_setting_migration.py",
    "tests/server/test_research_job_lifecycle.py",
)
EXACT_PATH_TESTS["tools/migrations/research_configurations/storage.py"] = (
    "tests/server/test_research_job_lifecycle.py",
)
EXACT_PATH_TESTS["tools/migrations/research_configurations/legacy_group_setting_keys.py"] = (
    "tests/templates/test_legacy_group_setting_migration.py",
    "tests/server/test_settings_import_boundary.py",
)
EXACT_PATH_TESTS["vendor/py-alpha-lib"] = (*ALPHA_RUNTIME_TESTS, *FACTOR_WARMUP_TESTS)

EXACT_PATH_TESTS["tests/benchmarks/verify_paper_factor_values.py"] = ("tests/server/test_factor_session_rolling.py", "tests/factors/test_complex_match_rust.py", "tests/factors/test_alpha_intermediate_queries.py", "vendor/py-alpha-lib/py-binding/python/tests/test_factor_warmup.py")
EXACT_PATH_TESTS["tests/benchmarks/verify_historical_equity.py"] = (
    "tests/benchmarks/test_historical_equity.py",
)
EXACT_PATH_TESTS["tests/benchmarks/test_historical_equity.py"] = (
    "tests/benchmarks/test_historical_equity.py",
)
for _linux_acceptance_path in (
    "tests/benchmarks/plan_linux_execution_acceptance.py",
    "tests/benchmarks/verify_execution_io.py",
    "tests/benchmarks/test_linux_execution_plan.py",
    "tests/benchmarks/fixtures/execution-runtime.Dockerfile",
    "tests/benchmarks/fixtures/execution-runtime.Dockerfile.dockerignore",
):
    EXACT_PATH_TESTS[_linux_acceptance_path] = ("tests/benchmarks/test_linux_execution_plan.py",)
for _native_fixture_path in (
    "tests/benchmarks/audit_execution_native.py",
    "tests/benchmarks/test_execution_native_audit.py",
    "tests/benchmarks/fixtures/worker-runtime.Dockerfile",
    "tests/benchmarks/fixtures/worker-runtime.Dockerfile.dockerignore",
    "tests/benchmarks/fixtures/worker-runtime-requirements.txt",
):
    EXACT_PATH_TESTS[_native_fixture_path] = ("tests/benchmarks/test_execution_native_audit.py",)
for _identity_fixture_path in (
    "tests/benchmarks/prepare_execution_fixture.py",
    "tests/benchmarks/test_execution_fixture.py",
):
    EXACT_PATH_TESTS[_identity_fixture_path] = ("tests/benchmarks/test_execution_fixture.py",)
for _portable_phase1_path in (
    "tests/benchmarks/run_leomax_phase1.py",
    "tests/benchmarks/package_leomax_phase1.py",
    "tests/benchmarks/test_leomax_phase1.py",
):
    EXACT_PATH_TESTS[_portable_phase1_path] = ("tests/benchmarks/test_leomax_phase1.py",)
EXACT_PATH_TESTS["tests/benchmarks/verify_execution_io.py"] = (
    "tests/benchmarks/test_linux_execution_plan.py", "tests/benchmarks/test_leomax_phase1.py",
)
EXACT_PATH_TESTS["tests/benchmarks/bench_historical_duration_native.py"] = (
    "tests/benchmarks/test_historical_duration_native.py",
    "tests/benchmarks/test_nautilus_policy_benchmark.py",
)
EXACT_PATH_TESTS["tests/benchmarks/test_historical_duration_native.py"] = (
    "tests/benchmarks/test_historical_duration_native.py",
)
EXACT_PATH_TESTS["tests/benchmarks/verify_paper_batch_stream.py"] = (
    "tests/benchmarks/test_paper_factor_values.py",
    "tests/factors/test_factor_incremental_compile.py",
    "tests/factors/test_factor_incremental_signal.py",
    "tests/factors/test_alpha_batch_plan.py",
)

EXACT_PATH_TESTS["tests/server/test_nautilus_bridge_roll_route.py"] = (
    "tests/server/test_nautilus_bridge_roll_route.py",
)
EXACT_PATH_TESTS["tests/server/test_nautilus_bridge_factor_stream.py"] = (
    "tests/server/test_nautilus_bridge_factor_stream.py",
)
EXACT_PATH_TESTS["tests/benchmarks/bench_nautilus_roll_adjustment_parity.py"] = (
    "tests/server/test_nautilus_bridge_roll_route.py",
    "tests/server/test_nautilus_strategy_family_replay.py",
    "tests/server/test_nautilus_bridge_factor_stream.py",
)

# Keep the Alpha batch migration on its direct contracts. The generic factor
# impact set includes unrelated server modules,
# which makes small migration commits needlessly expensive to verify.
FACTOR_EVALUATION_TESTS = (
    "tests/factors/test_factor_evaluation_batch.py",
    "tests/factors/test_precomputed_factor_artifact.py",
    "tests/factors/test_factor_source_frequency.py",
    "tests/factors/test_alpha_intermediate_queries.py",
    "tests/factors/test_factor_evaluation_session.py",
)
for _path in (
    "tools/factors/FactorTester.py",
):
    EXACT_PATH_TESTS[_path] = FACTOR_EVALUATION_TESTS
EXACT_PATH_TESTS["tools/factors/factor_tester_tasks.py"] = FACTOR_EVALUATION_TESTS
EXACT_PATH_TESTS["tools/factors/factor_tester_state.py"] = FACTOR_EVALUATION_TESTS
EXACT_PATH_TESTS["tools/factors/evaluation/session.py"] = FACTOR_EVALUATION_TESTS
EXACT_PATH_TESTS["tools/factors/adapters/alpha/evaluation/session.py"] = FACTOR_EVALUATION_TESTS
EXACT_PATH_TESTS["tools/factors/adapters/alpha/evaluation/source_frequency.py"] = FACTOR_EVALUATION_TESTS
EXACT_PATH_TESTS["tools/factors/evaluation/time_alignment.py"] = (
    "tests/factors/test_time_alignment.py",
)
EXACT_PATH_TESTS["tools/factors/adapters/alpha/evaluation/time_alignment.py"] = (
    "tests/factors/test_time_alignment.py",
)
EXACT_PATH_TESTS["tests/factors/test_factor_tester_state.py"] = (
    "tests/factors/test_factor_evaluation_session.py",
)
EXACT_PATH_TESTS["tests/factors/test_factor_tester_dispatch.py"] = (
    "tests/factors/test_factor_evaluation_session.py",
)
EXACT_PATH_TESTS["tests/factors/test_factor_tester_batch_dispatch.py"] = (
    "tests/factors/test_factor_evaluation_batch.py",
)
EXACT_PATH_TESTS["server/jobs/ic_analysis/execution.py"] = (
    "tests/factors/test_ic_batch_evaluation.py",
    "tests/factors/test_factor_evaluation_session.py",
)
EXACT_PATH_TESTS["server/jobs/factor_inputs/session.py"] = (
    "tests/server/test_factor_evaluation_runtime.py",
    "tests/server/test_ic_real_market_job.py",
)
EXACT_PATH_TESTS["server/jobs/factor_inputs/warmup.py"] = (
    "tests/factors/test_ic_batch_evaluation.py",
    "tests/server/test_factor_evaluation_frozen_input.py",
)
EXACT_PATH_TESTS["server/jobs/planning/run_window.py"] = (
    "tests/server/test_factor_evaluation_runtime.py",
    "tests/server/test_research_job_lifecycle.py",
)
EXACT_PATH_TESTS["server/modules/shared/factor_tester_runtime.py"] = (
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/services/page_runtime.py"] = (
    "tests/server/test_backtest_retirement.py",
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/services/page_state_debug.py"] = (
    "tests/server/test_backtest_retirement.py",
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/modules/shared/submissions.py"] = (
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/modules/shared/submission_helpers.py"] = (
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/modules/factors/_common.py"] = (
    "tests/server/test_factor_series_market_series.py",
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/modules/factors/data.py"] = (
    "tests/server/test_alpha_formula_preview.py",
    "tests/server/test_factor_series_market_series.py",
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/modules/factors/candidates.py"] = (
    "tests/server/test_alpha_formula_preview.py",
)
EXACT_PATH_TESTS["server/modules/factors/formula.py"] = (
    "tests/server/test_alpha_formula_preview.py",
)
EXACT_PATH_TESTS["server/modules/factors/helpers.py"] = (
    "tests/server/test_factor_series_market_series.py",
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/modules/factors/__init__.py"] = (
    "tests/server/test_alpha_formula_preview.py",
)
EXACT_PATH_TESTS["tools/factors/runtime_context.py"] = (
    "tests/factors/test_runtime_context_boundary.py",
    "tests/factors/test_factor_family_alias.py",
)
EXACT_PATH_TESTS["tools/factors/PrecomputedFactorArtifact.py"] = (
    "tests/factors/test_precomputed_factor_artifact.py",
    "tests/factors/test_factor_evaluation_batch.py",
)
EXACT_PATH_TESTS["server/manager/http/research_object_routes.py"] = (
    "tests/server/test_direct_trial_routes.py",
    "tests/server/test_manager_run_objects.py",
    "tests/server/test_research_job_lifecycle.py",
    "tests/server/test_research_catalog.py",
    "tests/server/test_research_evidence_applicability_cas.py",
    "tests/server/test_research_evidence_routes.py",
)
EXACT_PATH_TESTS["server/modules/research/research_evidence_routes.py"] = (
    "tests/server/test_backtest_retirement.py",
    "tests/server/test_research_evidence_routes.py",
)
EXACT_PATH_TESTS["server/modules/research/workspace_routes.py"] = (
    "tests/server/test_research_job_lifecycle.py",
    "tests/server/test_research_runspec_field_contract.py",
)
EXACT_PATH_TESTS["server/modules/research/run_input_routes.py"] = (
    "tests/server/test_run_input_inspection.py",
    "tests/server/test_research_job_lifecycle.py",
)
EXACT_PATH_TESTS["server/modules/research/research_jobs.py"] = (
    "tests/server/test_research_job_lifecycle.py",
    "tests/server/test_nonbar_manager_transient_sources.py",
)
EXACT_PATH_TESTS["server/jobs/factor_analysis/evaluation.py"] = (
    "tests/factors/test_factor_evaluation_batch.py",
    "tests/factors/test_alpha_intermediate_queries.py",
    "tests/server/test_factor_series_nested_layers.py",
    "tests/server/test_factor_evaluation_frozen_input.py",
    "tests/server/test_factor_evaluation_runtime.py",
    "tests/factors/test_data_present_mask.py",
)
EXACT_PATH_TESTS["server/jobs/ic_analysis/execution.py"] = (
    "tests/factors/test_ic_batch_evaluation.py",
    "tests/factors/test_factor_evaluation_session.py",
    "tests/server/test_ic_multi_family_execution.py",
)
EXACT_PATH_TESTS["server/jobs/ic_analysis/response.py"] = (
    "tests/server/test_ic_multi_family_execution.py",
)
EXACT_PATH_TESTS["server/jobs/ic_analysis/params.py"] = (
    "tests/testers/settings/test_registry.py",
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/jobs/factor_analysis/evaluation_support.py"] = (
    "tests/server/test_factor_series_market_series.py",
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS["server/jobs/factor_analysis/factor_type_analysis.py"] = (
    "tests/factors/test_factor_type_analysis.py",
)
EXACT_PATH_TESTS["server/jobs/factor_inputs/coverage.py"] = (
    "tests/server/test_factor_data_coverage.py",
    "tests/factors/test_factor_type_analysis.py",
    "tests/server/test_ic_multi_family_execution.py",
)
EXACT_PATH_TESTS["tests/server/test_research_publication_sync_owner.py"] = (
    "tests/server/test_current_research_identity_fixture.py",
    "tests/server/test_report_document_api.py",
    "tests/server/test_research_publication_sync_owner.py",
)
EXACT_PATH_TESTS["tests/manager_keycloak_fixture.py"] = (
    "tests/scripts/test_worktree_manager_federation_sync.py",
    "tests/server/test_server_research.py",
    "tests/server/test_agent_flow_authorization.py",
    "tests/server/test_job_report_publication.py",
    "tests/server/test_client_release_upload.py",
    "tests/server/test_local_run_transfer.py",
    "tests/server/test_manager_server_access.py",
    "tests/server/test_protocol_manifest.py",
    "tests/scripts/test_worktree_manager_artifact_transfer_access.py",
    "tests/server/test_server_admission.py",
)
EXACT_PATH_TESTS["tests/keycloak_research_fixture.py"] = (
    "tests/scripts/test_worktree_manager_federation_sync.py",
    "tests/server/test_server_research.py",
    "tests/server/test_agent_flow_authorization.py",
    "tests/server/test_job_report_publication.py",
    "tests/server/test_dispatch_overview.py",
    "tests/server/test_research_export.py",
    "tests/scripts/test_worktree_manager_artifact_transfer_access.py",
    "tests/server/test_current_research_identity_fixture.py",
    "tests/server/test_keycloak_research_authorization.py",
    "tests/server/test_server_research_collaboration.py",
)
EXACT_PATH_TESTS["tests/directory_projection_fixture.py"] = (
    "tests/scripts/test_worktree_manager_catalog_offline.py",
    "tests/server/test_factor_detail_http.py",
)
EXACT_PATH_TESTS["tests/calc/ic_audit.py"] = (
    "tests/factors/test_ic_audit_batch.py",
    "tests/factors/test_ic_batch_evaluation.py",
    "tests/factors/test_test_result_lifecycle.py",
)
EXACT_PATH_TESTS["tools/analytics/factor_analysis/ic.py"] = (
    "tests/factors/test_ic_batch_evaluation.py",
    "tests/factors/test_factor_evaluation_session.py",
)
EXACT_PATH_TESTS["tools/analytics/factor_analysis/__init__.py"] = (
    "tests/factors/test_factor_evaluation_session.py",
)
# The deleted registry has no runtime consumers; retain a narrow guard so it
# cannot quietly return as an unused branch of the old framework.
EXACT_PATH_TESTS["tools/factors/backtest_progress.py"] = (
    "tests/factors/test_factor_evaluation_session.py",
)
EXACT_PATH_TESTS["tools/factors/adapters/alpha/evaluation/run_result.py"] = (
    "tests/factors/test_factor_run_result.py",
    "tests/factors/test_factor_evaluation_session.py",
)
EXACT_PATH_TESTS["tools/factors/evaluation/batch.py"] = (
    "tests/factors/test_factor_evaluation_batch.py",
    "tests/factors/test_precomputed_factor_artifact.py",
)
EXACT_PATH_TESTS["tools/factors/evaluation/timeline.py"] = (
    "tests/factors/test_panel_timeline.py",
    "tests/factors/test_shared_timeline.py",
)
EXACT_PATH_TESTS["tools/factors/adapters/alpha/evaluation/factor.py"] = (
    "tests/factors/test_factor_evaluation_batch.py",
    "tests/factors/test_factor_evaluation_session.py",
    "tests/factors/test_factor_run_result.py",
    "tests/factors/test_runtime_context_boundary.py",
    "tests/factors/test_factor_source_frequency.py",
    "tests/factors/test_alpha_intermediate_queries.py",
    "tests/factors/test_bundle_data_column_refs.py",
    "tests/factors/test_factor_expr_contracts.py",
    "tests/server/test_factor_evaluation_frozen_input.py",
)
EXACT_PATH_TESTS["tools/factors/adapters/alpha/evaluation/batch.py"] = (
    "tests/factors/test_factor_evaluation_batch.py",
    "tests/factors/test_factor_evaluation_session.py",
    "tests/factors/test_alpha_intermediate_queries.py",
    "tests/factors/test_factor_source_frequency.py",
    "tests/factors/test_bundle_data_column_refs.py",
    "tests/server/test_factor_evaluation_frozen_input.py",
)
EXACT_PATH_TESTS["server/services/backtest_runs.py"] = (
    "tests/server/test_backtest_retirement.py",
    "tests/server/test_factor_evaluation_runtime.py",
)
EXACT_PATH_TESTS[
    "server/modules/single_factor_test/backtest_research_artifacts.py"
] = ("tests/server/test_backtest_retirement.py",)
EXACT_PATH_TESTS["tests/server/test_backtest_research_artifacts.py"] = (
    "tests/server/test_backtest_retirement.py",
)
for _path in (
    "tests/scripts/fixtures/backtest_group_form.js",
    "tests/scripts/fixtures/backtest_group_model.js",
    "tests/scripts/fixtures/backtest_group_overrides.js",
    "tests/scripts/fixtures/backtest_group_surfaces.js",
    "tests/scripts/fixtures/backtest_results/analysis_api.js",
    "tests/scripts/fixtures/backtest_results/group_detail_parts.js",
    "tests/scripts/fixtures/backtest_results/result_model.js",
    "tests/scripts/fixtures/backtest_results/result_view.js",
    "tests/scripts/fixtures/backtest_results/strategy_selection.js",
):
    EXACT_PATH_TESTS[_path] = ("tests/server/test_backtest_retirement.py",)
# Current React replacements retain the retired behavior suite's public test IDs.
for _path in (
    "web/app/src/report-live-index.ts", "web/app/src/report-live-index.test.ts",
    "web/app/src/components/report-branch-reader.tsx", "web/app/src/assisted-page-documents.ts",
    "web/app/src/assisted-page-documents.test.ts", "web/app/src/assistance-applications.ts",
    "web/app/src/assistant-context-publisher.ts", "web/app/src/assistant-workspace.ts",
    "web/app/src/configuration/use-assisted-plan.ts", "web/app/src/configuration/assisted-plan.ts",
    "web/app/src/configuration/assisted-plan.test.ts", "tests/scripts/react_page_assistance.py",
    "tests/scripts/react_report_live_updates.py", "tests/scripts/test_workspace_assistance_behavior.py",
):
    EXACT_PATH_TESTS[_path] = tuple(dict.fromkeys((
        *EXACT_PATH_TESTS.get(_path, ("tests/release/test_configuration_editor_frontend.py",)),
        "tests/scripts/test_workspace_assistance_behavior.py",
    )))

for _path in LEGACY_FRONTEND_FIXTURE_PATHS:
    EXACT_PATH_TESTS[_path] = ("tests/scripts/test_legacy_frontend_retirement.py",)
for _path in RETIRED_LEGACY_FRONTEND_TEST_PATHS:
    EXACT_PATH_TESTS[_path] = ("tests/scripts/test_legacy_frontend_retirement.py",)
EXACT_PATH_TESTS["tests/server/test_legacy_frontend_retirement.py"] = (
    "tests/scripts/test_legacy_frontend_retirement.py",
)
for _path in (
    "tests/calc/test_3b_ic_returns.py",
    "tests/calc/test_3c_ic_excel.py",
    "tests/calc/test_4a_shift.py",
    "tests/calc/test_4b_rolling_mean.py",
):
    EXACT_PATH_TESTS[_path] = ("tests/factors/test_factor_evaluation_session.py",)

# Private phase-2 initialization has no production/service startup side effects.
for _phase2_path in ("tests/benchmarks/prepare_leomax_phase2.py", "tests/benchmarks/test_leomax_phase2.py",
                     "tests/benchmarks/fixtures/initialize-leomax-phase2.ps1"):
    EXACT_PATH_TESTS[_phase2_path] = ("tests/benchmarks/test_leomax_phase2.py", "tests/benchmarks/test_execution_fixture.py")

for _resume_path in ("tests/benchmarks/resume_leomax_phase1.py", "tests/benchmarks/test_leomax_phase1_resume.py"):
    EXACT_PATH_TESTS[_resume_path] = ("tests/benchmarks/test_leomax_phase1_resume.py", "tests/benchmarks/test_leomax_phase1.py", "tests/benchmarks/test_linux_execution_plan.py")

for _market_path in ("tests/benchmarks/audit_leomax_market_snapshot.py", "tests/benchmarks/test_leomax_market_snapshot.py"):
    EXACT_PATH_TESTS[_market_path] = ("tests/benchmarks/test_leomax_market_snapshot.py", "tests/benchmarks/test_leomax_phase1_resume.py", "tests/products/test_local_execution_inventory.py")

EXACT_PATH_TESTS["tests/products/test_local_signal_scan.py"] = ("tests/products/test_local_signal_scan.py",)

for _factor_probe_path in ("tests/benchmarks/export_leomax_metadata.py", "tests/benchmarks/verify_leomax_factor_inputs.py", "tests/benchmarks/test_leomax_factor_inputs.py"):
    EXACT_PATH_TESTS[_factor_probe_path] = ("tests/benchmarks/test_leomax_factor_inputs.py", "tests/benchmarks/test_leomax_phase1_resume.py")

for _minute_compat_path in ("sources/LocalCNFutures/minute_compat.py", "tests/products/test_local_minute_compat.py"):
    EXACT_PATH_TESTS[_minute_compat_path] = ("tests/products/test_local_minute_compat.py", "tests/benchmarks/test_leomax_factor_inputs.py")

for _receipt_path in ("tests/benchmarks/verify_leomax_factor_receipt.py", "tests/benchmarks/test_leomax_factor_receipt.py"):
    EXACT_PATH_TESTS[_receipt_path] = ("tests/benchmarks/test_leomax_factor_receipt.py",)

for _queue_images_path in ("tests/benchmarks/admit_leomax_queue_images.py", "tests/benchmarks/test_leomax_queue_images.py"):
    EXACT_PATH_TESTS[_queue_images_path] = ("tests/benchmarks/test_leomax_queue_images.py", "tests/benchmarks/test_leomax_couchdb.py")

for _execution_compose in ('deploy/docker/execution-node/compose.yaml','deploy/docker/execution-node/compose.market.yaml','deploy/docker/execution-node/compose.source.yaml','deploy/docker/execution-node/runtime.settings.example.json','deploy/docker/execution-node/README.md'):
    EXACT_PATH_TESTS[_execution_compose] = ('tests/scripts/test_public_container_deployment.py','tests/scripts/test_execution_only_compose_render.py')
for _source_inventory in ('scripts/server/prepare_execution_node.py','sources/LocalCNFutures/execution_inventory.py','sources/LocalCNFutures/minute_compat.py'):
    EXACT_PATH_TESTS[_source_inventory] = tuple(dict.fromkeys((*EXACT_PATH_TESTS.get(_source_inventory,()),'tests/products/test_local_execution_inventory.py','tests/products/test_local_minute_compat.py','tests/scripts/test_execution_node_inventory.py')))
EXACT_PATH_TESTS['sources/LocalCNFutures/metadata_snapshot.py'] = (
    'tests/products/test_local_metadata_snapshot.py',
    'tests/data/test_sqlite_connection_lifecycle.py',
)

# Retiring relation-derived picker ACLs must keep explicit scoped sharing usable.
EXACT_PATH_TESTS["tests/server/test_research_catalog_keycloak_session.py"] = (
    "tests/server/test_research_catalog_keycloak_session.py",
    "tests/server/test_current_research_identity_fixture.py",
    "tests/server/test_keycloak_research_authorization.py",
)

# Private creation and explicit claim confirmation require backend scope coverage.
EXACT_PATH_TESTS["tests/scripts/test_research_sharing_browser.py"] = (
    "tests/scripts/test_research_sharing_browser.py",
    "tests/server/test_current_research_identity_fixture.py",
    "tests/server/test_research_keycloak_share_links.py",
)

EXACT_PATH_TESTS["tests/server/test_keycloak_visitor.py"] = (
    "tests/server/test_keycloak_visitor.py",
    "tests/scripts/test_worktree_manager_public_catalog.py",
)

# SQLite lifecycle migration: actual affected callers plus shared compatibility.
_SQLITE_LIFECYCLE_TARGETS = (
    "tests/data/test_sqlite_connection_lifecycle.py",
    "tests/data/test_data_source_sqlite.py",
    "tests/data/test_factor_source_sqlite.py",
    "tests/data/test_factor_metadata_sqlite.py",
    "tests/data/test_unified_sqlite.py",
    "tests/server/test_job_repository.py",
    "tests/server/test_product_tree_page_index.py",
    "tests/server/test_dispatch_audit.py",
    "tests/server/test_keycloak_research_authorization.py",
    "tests/server/test_keycloak_research_cutover.py",
    "tests/server/test_permission_migration_inventory.py",
    "tests/release/test_local_research_catalog.py",
    "tests/server/test_catalog_report_client_sync.py",
    "tests/release/test_local_server_reports.py",
    "tests/release/test_local_shared_discovery.py",
)
for _sqlite_caller in (
    "tools/data/sqlite/db.py",
    "server/identity/keycloak_research.py",
    "server/identity/keycloak_research_cutover.py",
    "server/jobs/dispatch/audit.py",
    "server/permissions/migration_inventory.py",
    "server/services/product_tree_pages.py",
    "tools/cli/release/research_reporting/local_catalog.py",
):
    EXACT_PATH_TESTS[_sqlite_caller] = tuple(dict.fromkeys((*EXACT_PATH_TESTS.get(_sqlite_caller, ()), *_SQLITE_LIFECYCLE_TARGETS)))

# Client-owned storage must also remain importable from the standalone wheel.
_client_catalog = "tools/cli/release/research_reporting/local_catalog.py"
EXACT_PATH_TESTS[_client_catalog] += ("tests/release/test_client_wheel.py",)

# The registered-branch adapter composes current authorization, immutable
# history, packaged CLI and the existing durable client queue.
_COLLABORATION_TARGETS = (
    "tests/server/test_report_collaboration_http.py",
    "tests/release/test_report_collaboration_workflow.py",
    "tests/release/test_public_research_outbox.py",
    "tests/cli/test_research_catalog_commands.py",
    "tests/release/test_client_wheel.py",
    "tests/server/test_research_branches.py",
    "tests/server/test_research_profile_keycloak_branch.py",
    "tests/server/test_research_couchdb_publication.py",
    "tests/server/test_research_couchdb_publication_routes.py",
    "tests/server/test_federated_local_report.py",
    "tests/server/test_federated_public_data.py",
    "tests/server/test_local_report_publication.py",
    "tests/server/test_client_local_report_publication.py",
)
for _branch_caller in (
    "tools/cli/release/research_reporting/couchdb_branch_publication.py",
    "tools/cli/release/research_reporting/collaboration.py",
    "tools/cli/release/research_reporting/public_research/client.py",
    "tools/cli/release/research_reporting/public_research/outbox.py",
    "tools/cli/client_research.py",
    "tools/cli/commands/research_report_branch.py",
    "server/manager/services/research_branches.py",
    "server/manager/services/research_couchdb_publication.py",
    "server/manager/http/research_branch_routes.py",
    "server/manager/http/research_catalog_routes.py",
    "server/manager/http/federation/public_data.py",
):
    EXACT_PATH_TESTS[_branch_caller] = tuple(dict.fromkeys(
        (*EXACT_PATH_TESTS.get(_branch_caller, ()), *_COLLABORATION_TARGETS)))
EXACT_PATH_TESTS["tests/report_collaboration_fixture.py"] = (
    "tests/server/test_report_collaboration_http.py", "tests/release/test_report_collaboration_workflow.py")
EXACT_PATH_TESTS["tests/manager_browser_fixture.py"] = ("tests/scripts/test_worktree_flask_manager.py",)
EXACT_PATH_TESTS["server/manager/services/research_object_transfer.py"] = (
    "tests/server/test_research_object_transfer_tls.py",
    "tests/scripts/test_worktree_flask_manager.py",
    "tests/scripts/test_worktree_manager_object_transfer.py",
    "tests/server/test_research_transfer_keycloak.py",
    "tests/server/test_federated_public_data.py",
)

EXACT_PATH_TESTS["server/manager/data_plane/lifecycle.py"] = (
    "tests/server/test_transfer_lifecycle_terminal_race.py",
    "tests/scripts/test_worktree_manager_data_plane_local_download.py",
    "tests/scripts/test_worktree_manager_data_plane_resume.py",
    "tests/scripts/test_worktree_manager_data_plane_integrity.py",
    "tests/scripts/test_worktree_manager_object_transfer.py",
    "tests/server/test_research_transfer_keycloak.py",
)


# Integration boundaries discovered by the combined #443/#454 full gate.
for _path, _checks in {
    "tools/testers/settings/json_schema.py": ("tests/server/test_screening_authoring_contract.py",),
    "web/app/src/pages/test-configuration.tsx": ("tests/scripts/test_screening_workbench_browser.py",),
    "server/jobs/dispatch/executor_app.py": ("tests/server/test_nautilus_job_executor.py",),
    "server/manager/http/job_proxy_routes.py": ("tests/scripts/test_worktree_manager_client_app.py", "tests/server/test_screening_manager_target.py"),
}.items():
    EXACT_PATH_TESTS[_path] = tuple(dict.fromkeys((*EXACT_PATH_TESTS.get(_path, ()), *_checks)))
EXACT_PATH_TESTS["scripts/test/verify_screening_legacy_client.js"] = (
    "tests/scripts/test_legacy_frontend_retirement.py", "tests/scripts/test_screening_workbench_browser.py",
)

# Retained source hydration must survive the exact dispatched attempt's runners.
for _source_scope_caller in (
    "server/jobs/dispatch/retained_sources.py", "server/jobs/dispatch/celery_app.py",
    "server/jobs/dispatch/worker.py", "server/jobs/dispatch/research_runners.py",
    "server/jobs/planning/runners.py",
):
    EXACT_PATH_TESTS[_source_scope_caller] = tuple(dict.fromkeys((
        *EXACT_PATH_TESTS.get(_source_scope_caller, ()),
        "tests/server/test_job_retained_source_scope.py",
        "tests/server/test_job_dispatch_planning.py",
        "tests/server/test_job_dispatch_worker.py",
    )))

# The source gitlink and standalone assets form one chart dependency.
for _chart_release_path in (
    "vendor/lightweight-charts",
    "static/vendor/lightweight-charts/lightweight-charts.standalone.production.js",
    "static/vendor/lightweight-charts/LICENSE", "static/vendor/lightweight-charts/NOTICE",
    "static/vendor/lightweight-charts/UPSTREAM",
):
    EXACT_PATH_TESTS[_chart_release_path] = (
        "tests/scripts/test_lightweight_charts_vendor.py",
        "tests/scripts/test_lightweight_charts_browser.py",
        "tests/scripts/test_mobile_chart_expand_browser.py",
        "tests/scripts/test_nautilus_job_results_browser.py",
        "tests/scripts/test_nonbar_factor_browser.py",
        "tests/server/test_asset_bundles.py",
    )

if __name__ == "__main__":
    raise SystemExit(main())
