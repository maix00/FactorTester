import subprocess
from pathlib import Path

from scripts import select_affected_tests as selector


def test_incremental_assembler_keeps_complete_public_build_and_cli_gate():
    assert selector.select({"scripts/server/public_incremental_image.py"}) == selector.select({
        "deploy/docker/factortester-public/FactorTester.Dockerfile",
    })
    assert selector.select({"scripts/server/unmapped_release_tool.py"}) == ("FULL", [])


def test_container_images_select_real_package_and_build_admission_contracts():
    required = {
        "tests/scripts/test_container_cli_package.py",
        "tests/scripts/test_public_python_dependencies.py",
        "tests/scripts/test_public_container_deployment.py",
        "tests/scripts/test_local_container_deployment.py",
        "tests/scripts/test_public_build_capacity.py",
        "tests/scripts/test_public_prebuilt_image.py",
        "tests/release/test_frozen_cli_smoke.py",
        "tests/cli/test_strategy_commands.py",
    }
    for deployment in ("factortester-public", "factortester-server"):
        mode, targets = selector.select({
            f"deploy/docker/{deployment}/FactorTester.Dockerfile",
        })
        assert mode == "SCOPED"
        assert required <= set(targets)
    # Other deployment changes retain the conservative default.
    assert selector.select({"deploy/docker/job-dispatch/Dockerfile.worker"}) == ("FULL", [])


def test_configuration_editor_selects_schema_and_real_frontend_checks():
    assert selector.select({"tools/testers/settings/json_schema.py"}) == (
        "SCOPED", ["tests/server/test_configuration_editor_schema.py", "tests/server/test_screening_authoring_contract.py"],
    )
    assert selector.select({"web/app/src/pages/test-configuration.tsx"}) == (
        "SCOPED", ["tests/release/test_configuration_editor_frontend.py", "tests/scripts/test_screening_workbench_browser.py"],
    )
    assert selector.select({"static/vendor/web-app/configuration-code.js"}) == (
        "SCOPED", [
            "tests/release/test_configuration_editor_frontend.py",
            "tests/server/test_asset_bundles.py",
        ],
    )


def test_real_t_tl_shared_factor_benchmark_selects_its_replay_contract():
    assert selector.select(
        {"tests/benchmarks/bench_nautilus_real_t_tl_shared_factors.py"}
    ) == ("SCOPED", ["tests/server/test_nautilus_strategy_family_replay.py"])


def test_historical_replay_tools_select_their_comparison_and_report_contracts():
    assert selector.select({
        "tests/benchmarks/verify_historical_equity.py",
        "tests/benchmarks/test_historical_equity.py",
    }) == (
        "SCOPED", ["tests/benchmarks/test_historical_equity.py"],
    )
    assert selector.select({
        "tests/benchmarks/bench_historical_duration_native.py",
        "tests/benchmarks/test_historical_duration_native.py",
    }) == (
        "SCOPED", [
            "tests/benchmarks/test_historical_duration_native.py",
            "tests/benchmarks/test_nautilus_policy_benchmark.py",
        ],
    )


def test_job_configuration_restore_selects_its_focused_contract_tests():
    assert selector.select({"server/services/job_configuration_restore.py"}) == (
        "SCOPED", ["tests/server/test_job_configuration_restore.py"],
    )
    mode, targets = selector.select({"server/manager/services/test_authoring.py"})
    assert mode == "SCOPED"
    assert "tests/server/test_job_configuration_restore.py" in targets


def test_worker_app_changes_select_celery_dispatch_contract():
    assert selector.select({"server/jobs/dispatch/worker_app.py"}) == (
        "SCOPED", ["tests/server/test_job_dispatch_celery.py", "tests/server/test_source_tasks.py"],
    )
    assert selector.select({"deploy/docker/execution-node/compose.yaml"}) == (
        "SCOPED", ["tests/scripts/test_execution_only_compose_render.py", "tests/scripts/test_public_container_deployment.py"],
    )
    assert selector.select({"deploy/docker/execution-node/README.md"}) == (
        "SCOPED", ["tests/scripts/test_execution_only_compose_render.py", "tests/scripts/test_public_container_deployment.py"],
    )


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def test_known_module_selects_cross_module_consumers():
    mode, targets = selector.select({"tools/cli/release/research_reporting/tree.py"})
    assert mode == "SCOPED"
    assert "tests/cli" in targets
    assert "tests/release" in targets
    assert "tests/server" in targets


def test_local_research_publication_selects_focused_client_and_server_contracts():
    mode, targets = selector.select({"tools/cli/release/research_reporting/local_publication.py"})
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/release/test_local_sync_baseline.py",
        "tests/release/test_local_report_attach_manager.py",
        "tests/server/test_catalog_report_client_sync.py",
        "tests/release/test_local_research_rpc.py",
        "tests/server/test_client_local_report_publication.py",
        "tests/server/test_client_server_research_import.py",
        "tests/server/test_local_report_publication.py",
    }
    mode, targets = selector.select({"server/manager/http/research_catalog_routes.py",
                                     "server/manager/services/research_couchdb_publication.py"})
    assert mode == "SCOPED"
    assert "tests/server/test_federated_local_report.py" in targets
    assert "tests/server/test_research_catalog_keycloak_session.py" in targets
    assert "tests/server/test_client_local_report_publication.py" in targets
    assert "tests/server" not in targets
    mode, targets = selector.select({"server/manager/services/research_catalog.py",
                                     "tools/cli/release/research_reporting/local_rpc.py",
                                     "apple/Sources/Features/Web/LocalResearchBridge.swift"})
    assert mode == "SCOPED"
    assert "tests/server/test_research_catalog_keycloak_reads.py" in targets
    assert "tests/server/test_client_server_research_import.py" in targets
    assert "tests/server" not in targets and "tests/cli" not in targets
    assert selector.select({"scripts/test/keycloak_research_grant_smoke.py"}) == (
        "SCOPED", ["tests/server/test_keycloak_research_stage.py", "tests/server/test_research_catalog_keycloak_reads.py"])


def test_skill_change_checks_activation_and_skill_tests():
    assert selector.select({"skills/traderesearch-research-skill/SKILL.md"}) == (
        "SCOPED",
        ["tests/release/test_bundled_runtime_activation.py", "tests/skills"],
    )


def test_shared_and_unclassified_paths_fail_closed():
    assert selector.select({"environment.yml"}) == (
        "SCOPED", ["tests/scripts/test_nautilus_extension_build.py"],
    )
    assert selector.select({"tools/parameters/base.py"}) == ("FULL", [])


def test_factor_plan_changes_select_concrete_consumers_without_full_suite():
    mode, targets = selector.select({
        "tools/factors/FactorExpr.py",
        "vendor/py-alpha-lib/py-binding/python/alpha/factor/operators/rolling.py",
        "tools/factors/factor_param_resolution.py",
        "vendor/py-alpha-lib/alpha-algo/src/algo/panel_plan.rs",
    })
    assert mode == "SCOPED"
    assert set(targets) == set(selector.FACTOR_PLAN_TESTS) | {
        "tests/server/test_factor_param_resolver.py",
        "tests/server/test_factor_param_dependency_ref_resolution.py",
        "tests/server/test_factor_param_resolution_caching.py",
    }
    assert selector.select({"tools/cli/app.py", "mystery/new.py"}) == ("FULL", [])


def test_retired_python_signal_alignment_selects_rust_replacement_contracts():
    paths = {
        "tools/factors/evaluation/signal_alignment.py",
        "tests/benchmarks/test_paper_factor_values.py",
    }
    mode, targets = selector.select(paths)

    assert mode == "SCOPED"
    assert set(targets) == set(selector.SIGNAL_ALIGNMENT_TESTS)


def test_alpha_batch_migration_and_retirement_select_only_direct_contracts():
    for path in (
        "tools/factors/FactorTester.py",
        "tools/factors/factor_tester_tasks.py",
        "tools/factors/factor_tester_state.py",
    ):
        assert selector.select({path}) == (
            "SCOPED", sorted(selector.FACTOR_EVALUATION_TESTS),
        )
    assert selector.select({"tests/factors/test_factor_tester_dispatch.py"}) == (
        "SCOPED", ["tests/factors/test_factor_evaluation_session.py"],
    )
    assert selector.select({"tests/factors/test_factor_tester_state.py"}) == (
        "SCOPED", ["tests/factors/test_factor_evaluation_session.py"],
    )
    assert selector.select({"tests/factors/test_factor_tester_batch_dispatch.py"}) == (
        "SCOPED", ["tests/factors/test_factor_evaluation_batch.py"],
    )
    assert selector.select({"server/jobs/ic_analysis/execution.py"}) == (
        "SCOPED", [
            "tests/factors/test_factor_evaluation_session.py",
            "tests/factors/test_ic_batch_evaluation.py",
            "tests/server/test_ic_multi_family_execution.py",
        ],
    )
    assert selector.select({"tools/factors/evaluation/time_alignment.py"}) == (
        "SCOPED", ["tests/factors/test_time_alignment.py"],
    )
    assert selector.select({"tools/factors/adapters/alpha/evaluation/time_alignment.py"}) == (
        "SCOPED", ["tests/factors/test_time_alignment.py"],
    )
    assert selector.select({"server/modules/shared/factor_tester_runtime.py"}) == (
        "SCOPED", ["tests/server/test_factor_evaluation_runtime.py"],
    )
    assert selector.select({"server/jobs/factor_analysis/evaluation_support.py"}) == (
        "SCOPED", [
            "tests/server/test_factor_evaluation_runtime.py",
            "tests/server/test_factor_series_market_series.py",
        ],
    )
    assert selector.select({"server/jobs/factor_inputs/coverage.py"}) == (
        "SCOPED", [
            "tests/factors/test_factor_type_analysis.py",
            "tests/server/test_factor_data_coverage.py",
            "tests/server/test_ic_multi_family_execution.py",
        ],
    )
    assert selector.select({"server/jobs/factor_analysis/evaluation.py"}) == (
        "SCOPED", [
            "tests/factors/test_alpha_intermediate_queries.py",
            "tests/factors/test_data_present_mask.py",
            "tests/factors/test_factor_evaluation_batch.py",
            "tests/server/test_factor_evaluation_frozen_input.py",
            "tests/server/test_factor_evaluation_runtime.py",
            "tests/server/test_factor_series_nested_layers.py",
        ],
    )
    assert selector.select({"server/jobs/ic_analysis/params.py"}) == (
        "SCOPED", [
            "tests/server/test_factor_evaluation_runtime.py",
            "tests/testers/settings/test_registry.py",
        ],
    )
    assert selector.select({"tools/analytics/factor_analysis/__init__.py"}) == (
        "SCOPED", ["tests/factors/test_factor_evaluation_session.py"],
    )
    assert selector.select({"tools/factors/adapters/alpha/evaluation/run_result.py"}) == (
        "SCOPED", [
            "tests/factors/test_factor_evaluation_session.py",
            "tests/factors/test_factor_run_result.py",
        ],
    )
    assert selector.select({"tools/factors/evaluation/batch.py"}) == (
        "SCOPED", [
            "tests/factors/test_factor_evaluation_batch.py",
            "tests/factors/test_precomputed_factor_artifact.py",
        ],
    )
    assert selector.select({"tests/calc/test_4a_shift.py"}) == (
        "SCOPED", ["tests/factors/test_factor_evaluation_session.py"],
    )
    assert selector.select({"tools/factors/PrecomputedFactorArtifact.py"}) == (
        "SCOPED", [
            "tests/factors/test_factor_evaluation_batch.py",
            "tests/factors/test_precomputed_factor_artifact.py",
        ],
    )
    assert selector.select({"tools/factors/adapters/alpha/evaluation/factor.py"}) == (
        "SCOPED", sorted([
            "tests/factors/test_factor_evaluation_batch.py",
            "tests/factors/test_factor_evaluation_session.py",
            "tests/factors/test_factor_run_result.py",
            "tests/factors/test_runtime_context_boundary.py",
            "tests/factors/test_factor_source_frequency.py",
            "tests/factors/test_alpha_intermediate_queries.py",
            "tests/factors/test_bundle_data_column_refs.py",
            "tests/factors/test_factor_expr_contracts.py",
            "tests/server/test_factor_evaluation_frozen_input.py",
        ]),
    )
    assert selector.select({"tools/factors/adapters/alpha/evaluation/batch.py"}) == (
        "SCOPED", sorted([
            "tests/factors/test_factor_evaluation_batch.py",
            "tests/factors/test_factor_evaluation_session.py",
            "tests/factors/test_alpha_intermediate_queries.py",
            "tests/factors/test_factor_source_frequency.py",
            "tests/factors/test_bundle_data_column_refs.py",
            "tests/server/test_factor_evaluation_frozen_input.py",
        ]),
    )
    assert selector.select({"tools/factors/backtest_progress.py"}) == (
        "SCOPED", ["tests/factors/test_factor_evaluation_session.py"],
    )
    mode, targets = selector.select({
        "server/jobs/factor_analysis/evaluation.py",
        "server/jobs/factor_analysis/factor_type_analysis.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/factors/test_factor_evaluation_batch.py",
        "tests/factors/test_data_present_mask.py",
        "tests/factors/test_alpha_intermediate_queries.py",
        "tests/factors/test_factor_type_analysis.py",
        "tests/server/test_factor_series_nested_layers.py",
        "tests/server/test_factor_evaluation_runtime.py",
        "tests/server/test_factor_evaluation_frozen_input.py",
    }
    assert all((selector.ROOT / target).is_file() for target in targets)


def test_factor_evaluation_modules_select_runtime_contracts():
    mode, targets = selector.select({
        "tools/factors/adapters/alpha/planning/batch.py",
        "tools/factors/adapters/alpha/planning/context.py",
        "tools/factors/adapters/alpha/planning/eligibility.py",
        "tools/factors/adapters/alpha/planning/lowering.py",
        "tools/factors/evaluation/incremental.py",
        "tools/factors/adapters/alpha/planning/incremental.py",
        "tools/factors/adapters/alpha/execution/incremental.py",
        "tools/factors/adapters/alpha/inputs/batch.py",
        "tools/factors/adapters/alpha/inputs/columns.py",
        "tools/factors/adapters/alpha/inputs/term_curve.py",
        "tools/factors/evaluation/calendar_window.py",
    })
    assert mode == "SCOPED"
    assert {
        "tests/factors/test_alpha_batch_plan.py",
        "tests/factors/test_factor_incremental_compile.py",
        "tests/server/test_factor_calendar_window.py",
    }.issubset(targets)
    assert all((selector.ROOT / path).is_file() for path in targets)


def test_alpha_input_adapter_paths_select_source_binding_contracts():
    current = {
        "tools/factors/adapters/alpha/inputs/batch.py",
        "tools/factors/adapters/alpha/inputs/columns.py",
        "tools/factors/adapters/alpha/inputs/term_curve.py",
    }
    mode, targets = selector.select(current)
    assert mode == "SCOPED"
    assert set(targets) == set(selector.ALPHA_INPUT_ADAPTER_TESTS)

    mode, retired_targets = selector.select({
        "tools/factors/evaluation/alpha_context.py",
        "tools/factors/evaluation/column_inputs.py",
        "tools/factors/evaluation/term_curve.py",
    })
    assert mode == "SCOPED"
    assert set(retired_targets) == set(selector.ALPHA_INPUT_ADAPTER_TESTS)


def test_retired_alpha_plan_paths_keep_selecting_replacement_contracts():
    mode, targets = selector.select({
        "tools/factors/evaluation/alpha_batch_plan.py",
        "tools/factors/evaluation/alpha_incremental.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == set(selector.INCREMENTAL_FACTOR_TESTS)


def test_alpha_adapter_path_moves_use_direct_plan_contracts():
    mode, targets = selector.select({
        "tools/factors/evaluation/alpha_host_lowering.py",
        "tools/factors/adapters/alpha/planning/lowering.py",
        "tools/factors/evaluation/alpha_plan_spec.py",
        "tools/factors/adapters/alpha/planning/spec.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == set(selector.ALPHA_PLAN_ADAPTER_TESTS)
    assert not any(path.startswith("tests/server/test_nautilus_") for path in targets)


def test_docs_only_skips_and_deleted_test_falls_back_to_module():
    assert selector.select({"docs/adr/new.md"}) == ("SKIP", [])
    assert selector.select({"CONTEXT.md", "docs/adr/new.md"}) == ("SKIP", [])
    assert selector.select({"CONTEXT.md", "scripts/build_nautilus_extension.sh"}) == (
        "SCOPED", ["tests/scripts/test_nautilus_extension_build.py"],
    )
    assert selector.select({"tests/scripts/support.py"}) == ("SCOPED", ["tests/scripts"])
    assert selector.select({"tests/server/test_nonexistent_deleted.py"}) == (
        "SCOPED", ["tests/server"],
    )


def test_alpha_gitlink_and_adapter_extraction_stay_scoped():
    mode, targets = selector.select({"vendor/py-alpha-lib", ".gitmodules",
        "vendor/py-alpha-lib/py-binding/tests/usage.py",
        "native/nautilus_factor_bridge/examples/bench.rs",
        "native/traderesearch_nautilus_runtime/Cargo.toml"})
    assert mode == "SCOPED"
    assert set(targets) == set(selector.ALPHA_RUNTIME_TESTS) | set(selector.FACTOR_WARMUP_TESTS)


def test_rename_considers_both_paths():
    paths = selector.paths_from_name_status(
        b"R100\0tools/cli/old.py\0tools/parameters/new.py\0"
    )
    assert paths == {"tools/cli/old.py", "tools/parameters/new.py"}
    assert selector.select(paths) == ("FULL", [])


def test_js_only_change_has_no_python_target():
    assert selector.select({"tests/js/test_profile_agent_view_switch.js"}) == (
        "SCOPED", ["tests/js/test_profile_agent_view_switch.js"],
    )


def test_mixed_python_and_js_change_selects_both_runners():
    mode, targets = selector.select({"tools/cli/app.py", "tests/js/test_profile_agent_view_switch.js"})
    assert mode == "SCOPED"
    assert set(selector.CLI_NAMING_TESTS).issubset(targets)
    assert "tests/js/test_profile_agent_view_switch.js" in targets
    assert all((selector.ROOT / path).exists() for path in targets)


def test_unmapped_server_change_fails_closed_instead_of_expanding_to_many_suites():
    assert selector.select({"server/manager/unclassified/report.py"}) == ("FULL", [])


def test_versioning_and_strategy_change_selects_only_direct_domain_tests():
    paths = {
        "server/services/versioning/revisions.py",
        "server/manager/storage/account_domain/strategy_sync.py",
        "server/services/strategy_plans.py",
        "tools/data/sqlite/account_manager/product_group.py",
    }
    mode, targets = selector.select(paths)
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_versioning_revisions.py",
        "tests/server/test_strategy_catalog_sync.py",
        "tests/server/test_strategy_plans.py",
        "tests/products/test_product_group_revisions.py",
        "tests/products/test_product_group_subjects.py",
        "tests/server/test_manager_catalog_product_group_write.py",
    }
    assert len(targets) == 6
    assert all((selector.ROOT / path.split("::", 1)[0]).is_file() for path in targets)


def test_js_runner_change_checks_conda_playwright_module_resolution():
    assert selector.select({"scripts/test_js.sh"}) == (
        "SCOPED", ["tests/js/test_playwright_runtime.js"],
    )


def test_retired_legacy_contracts_and_fixtures_map_to_replacements():
    expected = {
        "tests/js/test_compat_module_loader.js": {
            "tests/server/test_asset_bundles.py",
            "tests/scripts/test_xpert_chatkit.py",
        },
        "tests/js/test_help_launcher.js": {
            "tests/scripts/test_select_affected_tests.py",
        },
        "tests/js/test_page_state_registry.js": {
            "tests/scripts/test_select_affected_tests.py",
        },
        "tests/js/test_profile_agent_readonly.js": {
            "tests/server/test_agent_skills.py",
            "tests/scripts/test_xpert_chatkit.py",
        },
        "tests/scripts/fixtures/module_loader_retry.js": {
            "tests/scripts/test_select_affected_tests.py",
        },
        "tests/scripts/fixtures/report_route_source_hint.js": {
            "tests/scripts/test_select_affected_tests.py",
        },
    }
    for path, tests in expected.items():
        mode, targets = selector.select({path})
        assert mode == "SCOPED"
        assert set(targets) == tests


def test_react_and_agent_bridge_changes_select_migration_contract_tests():
    mode, targets = selector.select({
        "server/manager/web_assets.py",
        "server/manager/http/core_get_routes.py",
        "server/manager/http/request_security.py",
        "static/vendor/web-app/agent/chatkit/mount.js",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_asset_bundles.py",
        "tests/server/test_response_compression.py",
        "tests/server/test_public_client_access_policy.py",
        "tests/server/test_agent_skills.py",
        "tests/scripts/test_xpert_chatkit.py",
        "tests/scripts/test_worktree_manager_client_app.py::test_manager_retires_static_module_manifest",
        "tests/scripts/test_worktree_manager_client_app.py::test_manager_navigation_is_role_filtered_and_nests_profiles_under_research",
    }


def test_chart_workbench_migration_selects_focused_checks():
    mode, targets = selector.select({
        "web/app/src/charts/workbench/price-chart.tsx",
        "web/chart-workbench/src/price-chart.tsx",
        "static/vendor/chart-workbench/chart-workbench.js",
        "server/manager/web_assets.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/release/test_configuration_editor_frontend.py",
        "tests/scripts/test_mobile_chart_expand_browser.py",
        "tests/server/test_asset_bundles.py",
        "tests/server/test_response_compression.py",
    }


def test_retired_compat_asset_removals_select_asset_delivery_contracts():
    assert selector.select({
        "static/vendor/web-app/compat/core/module-loader.js",
    }) == (
        "SCOPED",
        ["tests/server/test_asset_bundles.py"],
    )


def test_nautilus_run_spec_and_bundle_source_select_focused_tests():
    mode, targets = selector.select({
        "server/services/nautilus_bridge/config.py",
        "server/services/nautilus_bridge/native_configuration.py",
        "server/services/nautilus_bridge/engine_factory.py",
        "server/services/nautilus_bridge/source_registry.py",
        "server/services/nautilus_bridge/capabilities.py",
        "server/services/product_catalog_projection.py",
        "server/manager/http/job_proxy_routes.py",
        "tests/nautilus_source_fixture.py",
        "sources/LocalCNFutures/CNFutures.py",
        "sources/LocalCNFutures/nautilus_adapter.py",
        "sources/registry.py",
        "tools/data/source_catalog.py",
        "tools/data/providers/DataProviderProductTS.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_nautilus_bridge_config.py",
        "tests/server/test_nautilus_native_configuration_contract.py",
        "tests/server/test_nautilus_bridge_engine_factory.py",
        "tests/server/test_nautilus_source_capabilities.py",
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/products/test_product_source_projection.py",
        "tests/server/test_nautilus_preview_routes.py",
        "tests/server/test_alpha_formula_preview.py",
        "tests/server/test_manager_local_report_identity.py",
        "tests/scripts/test_worktree_manager_client_app.py",
        "tests/server/test_screening_manager_target.py",
    }
    assert all((selector.ROOT / path).is_file() for path in targets)


def test_bundle_column_declaration_changes_select_metadata_contract_tests():
    mode, targets = selector.select({
        "traderesearch_data/bundles.py",
        "traderesearch_data/__init__.py",
        "sources/Local/bundle.json",
        "server/services/nautilus_bridge/source_registry.py",
        "server/services/nautilus_bridge/capabilities.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/server/test_source_bundle_manifests.py",
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
        "tests/server/test_nautilus_source_capabilities.py",
    }
    assert all((selector.ROOT / path).is_file() for path in targets)


def test_nautilus_adjustment_and_node_routes_select_contract_tests():
    mode, targets = selector.select({
        "server/jobs/dispatch/node_market.py",
        "server/jobs/dispatch/node_service.py",
        "server/jobs/dispatch/remote.py",
        "server/manager/http/catalog_routes.py",
        "server/manager/http/federation/public_data.py",
        "server/manager/services/execution_adjustments.py",
        "server/modules/nautilus_workbench/execution_nodes.py",
        "server/services/nautilus_bridge/__init__.py",
        "server/services/nautilus_bridge/adjustment_inputs.py",
        "server/services/nautilus_bridge/replay/factor_planning/adjustment_inputs.py",
        "server/services/nautilus_bridge/catalog_plan.py",
        "server/services/nautilus_bridge/factor_execution.py",
        "server/services/nautilus_bridge/shared_inputs.py",
        "server/services/nautilus_bridge/replay/shared_inputs.py",
        "server/services/nautilus_bridge/term_curve_data.py",
        "tools/parameters/DataColumnParam.py",
        "traderesearch_data/nautilus.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_research_column_jobs.py",
        "tests/server/test_execution_node_market.py",
        "tests/server/test_job_dispatch_preflight.py",
        "tests/server/test_job_dispatch_executors.py",
        "tests/server/test_execution_node_transport.py",
        "tests/server/test_job_dispatch_celery.py",
        "tests/server/test_manager_catalog_installed_bundles.py",
        "tests/server/test_product_market_data_projections.py",
        "tests/server/test_product_path_selection_series.py",
        "tests/server/test_product_tree_bounded_projection.py",
        "tests/server/test_product_tree_page_index.py",
        "tests/server/test_federated_public_data.py",
        "tests/server/test_nautilus_bridge_adjustment_inputs.py",
        "tests/server/test_data_io_socket.py",
        "tests/server/test_execution_adjustment_inputs.py",
        "tests/server/test_execution_node_data_columns.py",
        "tests/server/test_nautilus_bridge_extension_surface.py",
        "tests/server/test_nautilus_bridge_config.py",
        "tests/server/test_nautilus_catalog_plan.py",
        "tests/server/test_nautilus_catalog_staging.py",
        "tests/server/test_nautilus_bridge_catalog.py",
        "tests/server/test_nautilus_strategy_runspec.py",
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/server/test_nautilus_strategy_backtest.py",
        "tests/factors/test_factor_rust_bridge.py",
        "tests/factors/test_alpha_batch_plan.py",
        "vendor/py-alpha-lib/py-binding/python/tests/factor/test_expression_runtime.py",
        "vendor/py-alpha-lib/py-binding/python/tests/factor/test_scope_runtime.py",
        "vendor/py-alpha-lib/py-binding/python/tests/factor/test_signal_runtime.py",
        "vendor/py-alpha-lib/py-binding/python/tests/factor/test_identity_and_spec.py",
        "tests/server/test_nautilus_bridge_shared_inputs.py",
        "tests/server/test_native_worker_acceptance_fixture.py",
        "tests/factors/test_alpha_plan_bundle_adjustment.py",
        "tests/factors/test_bundle_data_column_refs.py",
        "tests/factors/test_generic_term_curve_batch.py",
        "tests/server/test_nautilus_bridge_data_contract.py",
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/server/test_nautilus_source_registry.py",
        "tests/server/test_nautilus_source_declarations.py",
    } | set(selector._COLLABORATION_TARGETS)
    assert all((selector.ROOT / path).is_file() for path in targets)


def test_celery_worker_budget_changes_select_focused_contract_tests():
    mode, targets = selector.select({
        "server/jobs/dispatch/celery_app.py",
        "deploy/docker/factortester-public/compose.yaml",
        "deploy/docker/factortester-public/public.env.example",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_job_dispatch_celery.py",
        "tests/server/test_job_dispatch_worker.py",
        "tests/server/test_job_dispatch_planning.py",
        "tests/server/test_job_retained_source_scope.py",
        "tests/scripts/test_public_container_deployment.py",
    }


def test_nautilus_execution_bridge_selects_only_its_focused_tests():
    paths = {
        "server/services/nautilus_bridge/market_data.py",
        "server/services/nautilus_bridge/catalog.py",
        "tests/benchmarks/bench_nautilus_catalog_staging.py",
        "server/services/nautilus_bridge/replay/catalog_replay.py",
        "server/services/nautilus_bridge/factor_stream.py",
        "server/services/nautilus_bridge/rule_transition.py",
        "server/services/nautilus_bridge/reports.py",
        "server/services/nautilus_bridge/historical_fees.py",
        "server/services/nautilus_bridge/trading_fields.py",
        "server/services/nautilus_bridge/run_spec.py",
        "server/services/nautilus_bridge/venues.py",
        "server/services/research_run_identity.py",
        "server/services/research_runs.py",
        "server/modules/research/research_jobs.py",
        "server/modules/single_factor_test/backtest_jobs.py",
        "server/jobs/dispatch/research_runners.py",
        "server/jobs/planning/research_execution.py",
        "server/modules/single_factor_test/group.py",
        "server/jobs/repository/queries.py",
        "server/jobs/planning/daemon.py",
        "server/services/nautilus_bridge/position_offsets.py",
    }
    mode, targets = selector.select(paths)
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_research_column_jobs.py",
        "tests/server/test_source_tasks.py",
        "tests/server/test_nautilus_bridge_data_contract.py",
        "tests/server/test_nautilus_bridge_historical_rule_events.py",
        "tests/server/test_nautilus_bridge_catalog.py",
        "tests/server/test_nautilus_catalog_replay.py",
        "tests/server/test_nautilus_bridge_dmtm.py",
        "tests/server/test_nautilus_catalog_staging.py",
        "tests/server/test_catalog_streaming_limits.py",
        "tests/server/test_nautilus_bridge_reports.py",
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/server/test_nautilus_strategy_backtest.py",
        "tests/server/test_nautilus_strategy_family_replay.py",
        "tests/server/test_nautilus_strategy_runspec.py",
        "tests/server/test_nautilus_bridge_rule_transition.py",
        "tests/server/test_nautilus_bridge_historical_fees.py",
        "tests/server/test_nautilus_bridge_trading_fields.py",
        "tests/server/test_nautilus_bridge_run_spec.py",
        "tests/server/test_research_runspec_field_contract.py",
        "tests/server/test_nautilus_bridge_engine_factory.py",
        "tests/server/test_research_run_sample_use.py",
        "tests/server/test_research_job_lifecycle.py",
        "tests/server/test_nonbar_manager_transient_sources.py",
        "tests/server/test_strategy_plan_freeze.py",
        "tests/server/test_nautilus_bridge_position_offsets.py",
        "tests/server/test_job_repository.py",
        "tests/server/test_job_dispatch_planning.py",
        "tests/server/test_job_dispatch_worker.py",
        "tests/server/test_job_retained_source_scope.py",
        "tests/server/test_run_spec_factor_resolution.py",
        "tests/server/test_factor_evaluation_frozen_input.py",
        "tests/server/test_ic_grouped_production_tracer.py",
        "tests/server/test_job_runner_import_boundary.py",
        "tests/server/test_research_job_planning.py",
        "tests/server/test_job_planning_import_boundary.py",
        "tests/server/test_backtest_retirement.py",
    }
    assert all((selector.ROOT / path).is_file() for path in targets)


def test_retired_page_backtest_registry_selects_retirement_and_cleanup_tests():
    mode, targets = selector.select({"server/services/backtest_runs.py"})

    assert mode == "SCOPED"
    assert targets == [
        "tests/server/test_backtest_retirement.py",
        "tests/server/test_factor_evaluation_runtime.py",
    ]


def test_unwired_backtest_artifact_projector_selects_retirement_test():
    assert selector.select({
        "server/modules/single_factor_test/backtest_research_artifacts.py"
    }) == ("SCOPED", ["tests/server/test_backtest_retirement.py"])


def test_research_job_support_rename_selects_job_api_tests():
    mode, targets = selector.select({
        "server/modules/single_factor_test/backtest_job_support.py",
        "server/modules/research/job_api/support.py",
        "server/modules/research/job_api/__init__.py",
    })

    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_backtest_retirement.py",
    }


def test_research_job_route_support_moves_select_retirement_guard():
    mode, targets = selector.select({
        "server/modules/single_factor_test/backtest_job_reads.py",
        "server/modules/research/job_api/read_routes.py",
        "server/modules/research/supplemental_routes.py",
    })

    assert mode == "SCOPED"
    assert targets == ["tests/server/test_backtest_retirement.py"]


def test_research_job_write_routes_move_select_lifecycle_and_retirement():
    mode, targets = selector.select({
        "server/modules/single_factor_test/backtest_jobs.py",
        "server/modules/research/job_api/write_routes.py",
    })

    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_backtest_retirement.py",
        "tests/server/test_research_job_lifecycle.py",
    }


def test_research_backtest_artifact_test_selection_remains_retirement_scoped():
    assert selector.select({
        "tests/server/test_backtest_research_artifacts.py"
    }) == ("SCOPED", ["tests/server/test_backtest_retirement.py"])


def test_nautilus_runspec_freezing_and_preview_select_focused_tests():
    mode, targets = selector.select({
        "server/services/run_spec_resolution/freezing.py",
        "server/modules/nautilus_workbench/__init__.py",
        "server/services/nautilus_bridge/run_spec.py",
        "server/services/nautilus_bridge/venues.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_nautilus_bridge_run_spec.py",
        "tests/server/test_research_runspec_field_contract.py",
        "tests/server/test_strategy_plans.py",
        "tests/server/test_nautilus_manager_preview.py",
        "tests/server/test_nautilus_bridge_engine_factory.py",
    }
    assert all((selector.ROOT / path).is_file() for path in targets)


def test_nautilus_factor_plan_selects_only_its_input_and_replay_tests():
    mode, targets = selector.select({
        "server/services/nautilus_bridge/replay/factor_planning/__init__.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_nautilus_bridge_adjustment_inputs.py",
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/server/test_nautilus_bridge_shared_inputs.py",
        "tests/server/test_nautilus_strategy_family_replay.py",
        "tests/server/test_nautilus_strategy_runspec.py",
    }
    assert selector.select({
        "server/services/nautilus_bridge/replay/factor_plan.py",
        "server/services/nautilus_bridge/replay/factor_planning/compiler.py",
        "server/services/nautilus_bridge/replay/run_spec.py",
    }) == ("SCOPED", sorted(targets + [
        "tests/server/test_nautilus_strategy_family_runspec.py",
    ]))
    assert all((selector.ROOT / path).is_file() for path in targets)


def test_nautilus_family_policy_selects_native_strategy_contracts():
    mode, targets = selector.select({
        "server/services/nautilus_bridge/replay/family_policy.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_nautilus_strategy_families.py",
        "tests/server/test_nautilus_strategy_family_replay.py",
        "tests/server/test_nautilus_strategy_runspec.py",
    }
    assert all((selector.ROOT / path).is_file() for path in targets)


def test_legacy_group_migration_selects_only_snapshot_and_schema_tests():
    mode, targets = selector.select({
        "tools/migrations/research_configurations/snapshot_settings.py",
        "tools/migrations/research_configurations/snapshot_product_groups.py",
        "server/services/research_configurations.py",
        "tools/migrations/research_configurations/legacy_group_setting_keys.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/templates/test_legacy_group_setting_migration.py",
        "tests/templates/test_setting_snapshot_product_groups.py",
        "tests/server/test_research_configuration_factor_identity.py",
        "tests/server/test_settings_import_boundary.py",
    }
    assert all((selector.ROOT / path).is_file() for path in targets)


def test_selector_change_runs_its_own_contract_test_not_full_suite():
    assert selector.select({"scripts/select_affected_tests.py"}) == (
        "SCOPED", ["tests/scripts/test_select_affected_tests.py"],
    )


def test_paper_batch_stream_helper_uses_factor_contract_tests():
    mode, targets = selector.select({
        "tests/benchmarks/verify_paper_batch_stream.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/benchmarks/test_paper_factor_values.py",
        "tests/factors/test_factor_incremental_compile.py",
        "tests/factors/test_factor_incremental_signal.py",
        "tests/factors/test_alpha_batch_plan.py",
    }


def test_manager_cli_http_client_selects_its_boundary_tests():
    mode, targets = selector.select({"tools/cli/manager/client.py"})
    assert mode == "SCOPED"
    assert "tests/cli/test_manager_tls_trust.py" in targets
    assert "tests/server" not in targets


def test_isolated_nautilus_report_routes_select_their_boundary_test():
    mode, targets = selector.select({
        "server/manager/http/job_list_routes.py",
        "server/manager/http/job_transfer_routes.py",
        "server/manager/http/write_routes.py",
    })
    assert mode == "SCOPED"
    assert targets == ["tests/server/test_nautilus_report_route.py"]


def test_strategy_group_setting_registry_selects_its_contract_test():
    mode, targets = selector.select({
        "tools/testers/settings/applications.py",
        "tools/testers/settings/resolver.py",
        "tools/testers/settings/__init__.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/server/test_configuration_template_authoring.py",
        "tests/testers/settings/test_registry.py",
        "tests/testers/settings/test_field_spec.py",
        "tests/server/test_configuration_editor_schema.py",
    }


def test_data_column_and_series_catalog_changes_select_typed_contracts():
    mode, targets = selector.select({
        "tools/data/types/__init__.py",
        "tools/data/types/product_ts_data_col.py",
        "sources/LocalCNFutures/nautilus_catalog.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == {
        "tests/products/test_local_signal_scan.py",
        "tests/factors/test_bundle_data_column_refs.py",
        "tests/factors/test_adjusted_data_column_composition.py",
        "tests/server/test_bundle_data_column_declarations.py",
        "tests/server/test_product_market_data_projections.py",
        "tests/server/test_nautilus_catalog_staging.py",
        "tests/server/test_local_cnfutures_series_catalog.py",
        "tests/server/test_nautilus_bridge_catalog.py",
        "tests/server/test_source_bundle_manifests.py",
        "tests/products/test_product_source_projection.py",
    }


def test_factor_batch_and_parameter_resolution_select_direct_consumers():
    mode, targets = selector.select({
        "tools/factors/evaluation/batch.py",
        "tools/factors/factor_param_resolution.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == set(selector.FACTOR_PLAN_TESTS) | {
        "tests/factors/test_factor_evaluation_batch.py",
        "tests/factors/test_precomputed_factor_artifact.py",
        "tests/server/test_factor_param_resolver.py",
        "tests/server/test_factor_param_dependency_ref_resolution.py",
        "tests/server/test_factor_param_resolution_caching.py",
    }


def test_research_job_route_run_window_uses_the_shared_evaluation_contract():
    assert selector.select({"server/modules/research/research_jobs.py"}) == (
        "SCOPED", ["tests/server/test_nonbar_manager_transient_sources.py", "tests/server/test_research_job_lifecycle.py"],
    )


def test_factor_incremental_changes_select_current_contract_tests():
    mode, targets = selector.select({
        "tools/factors/adapters/alpha/expression.py",
        "tools/factors/evaluation/incremental.py",
        "tools/factors/adapters/alpha/planning/incremental.py",
    })
    assert mode == "SCOPED"
    assert set(targets) == (
        set(selector.INCREMENTAL_FACTOR_TESTS)
        | set(selector.LATEX_QUERY_TESTS)
        | {
        "tests/factors/test_factor_expr_incremental.py",
        }
    )
    mode, retired_targets = selector.select({
        "tools/factors/evaluation/alpha_incremental.py",
    })
    assert mode == "SCOPED"
    assert set(retired_targets) == set((
        *selector.FACTOR_PLAN_TESTS,
        "tests/factors/test_factor_incremental_compile.py",
        "tests/factors/test_factor_incremental_rolling_window.py",
        "tests/factors/test_factor_incremental_cross_sectional.py",
        "tests/factors/test_factor_batch_streaming_reconciliation.py",
        "tests/factors/test_multi_streaming_plan.py",
        "tests/factors/test_runtime_boundaries.py",
        "tests/factors/test_session_aware_shift.py",
    ))
    mode, targets = selector.select({"tools/factors/host/expression.py"})
    assert mode == "SCOPED"
    assert set(targets) == set(selector.LATEX_QUERY_TESTS) | {
        "tests/factors/test_factor_expr_incremental.py",
    }


def test_retired_backtest_paths_select_runtime_and_history_guards():
    expected = [
        "tests/server/test_backtest_retirement.py",
        "tests/server/test_nautilus_job_executor.py",
        "tests/server/test_research_job_lifecycle.py",
    ]
    assert selector.select({"tools/testers/backtest/modules/legacy.py"}) == (
        "SCOPED", expected,
    )
    assert selector.select({"tests/backtest/native/test_ledger.py"}) == (
        "SCOPED", ["tests/server/test_backtest_retirement.py"],
    )
    assert selector.select({"tests/strategies/test_actor_contract.py"}) == (
        "SCOPED", ["tests/strategies/test_actor_contract.py"],
    )


def test_retired_backtest_frontend_fixtures_select_retirement_guard():
    paths = {
        "tests/scripts/fixtures/backtest_group_form.js",
        "tests/scripts/fixtures/backtest_group_model.js",
        "tests/scripts/fixtures/backtest_group_overrides.js",
        "tests/scripts/fixtures/backtest_group_surfaces.js",
        "tests/scripts/fixtures/backtest_results/analysis_api.js",
        "tests/scripts/fixtures/backtest_results/group_detail_parts.js",
        "tests/scripts/fixtures/backtest_results/result_model.js",
        "tests/scripts/fixtures/backtest_results/result_view.js",
        "tests/scripts/fixtures/backtest_results/strategy_selection.js",
    }

    assert selector.select(paths) == (
        "SCOPED", ["tests/server/test_backtest_retirement.py"],
    )


def test_retired_legacy_frontend_fixtures_select_frontend_retirement_guard():
    assert selector.select(set(selector.LEGACY_FRONTEND_FIXTURE_PATHS)) == (
        "SCOPED", ["tests/scripts/test_legacy_frontend_retirement.py"],
    )
    assert selector.select({
        "tests/scripts/research_sharing_keycloak_smoke.py",
        "tests/scripts/research_sharing_keycloak_smoke.tsx",
        "tests/scripts/fixtures/research_sharing_keycloak_smoke.tsx",
    }) == ("SCOPED", ["tests/scripts/test_research_sharing_smoke_fixture.py"])


def test_retired_legacy_frontend_contract_tests_select_retirement_guard():
    assert selector.select(set(selector.RETIRED_LEGACY_FRONTEND_TEST_PATHS)) == (
        "SCOPED", ["tests/scripts/test_legacy_frontend_retirement.py"],
    )
    assert selector.select({"tests/server/test_legacy_frontend_retirement.py"}) == (
        "SCOPED", ["tests/scripts/test_legacy_frontend_retirement.py"],
    )


def test_real_t_tl_policy_benchmark_selects_its_window_contract_test():
    assert selector.select({
        "tests/benchmarks/bench_nautilus_real_t_tl_policy_matrix.py"
    }) == ("SCOPED", ["tests/benchmarks/test_nautilus_policy_benchmark.py"])
    assert selector.select({
        "tests/server/bench_nautilus_real_t_tl_policy_matrix.py",
        "tests/benchmarks/bench_nautilus_real_t_tl_policy_matrix.py",
    }) == ("SCOPED", ["tests/benchmarks/test_nautilus_policy_benchmark.py"])


def test_alpha_rolling_adapter_selects_its_contract_tests():
    assert selector.select({"tools/factors/adapters/alpha/rolling/op.py"}) == (
        "SCOPED", ["tests/factors/test_rolling_builder_adapter.py"],
    )
    assert selector.select({"tools/factors/host/rolling/op.py"}) == (
        "SCOPED", ["tests/factors/test_rolling_builder_adapter.py"],
    )


def test_nautilus_fee_benchmark_edit_selects_fee_contract_tests():
    assert selector.select({"tests/benchmarks/bench_nautilus_historical_fees.py"}) == (
        "SCOPED", ["tests/server/test_nautilus_bridge_historical_fees.py"],
    )


def test_nautilus_extension_build_inputs_select_bounded_contract_tests():
    for path in (
        "environment.yml",
        "scripts/test.sh",
        "scripts/build_nautilus_extension.sh",
        "vendor/nautilus_trader",
    ):
        assert selector.select({path}) == (
            "SCOPED", ["tests/scripts/test_nautilus_extension_build.py"],
        )
    assert selector.select({"tests/nautilus_runtime.py"}) == (
        "SCOPED", [
            "tests/server/test_nautilus_bridge_bar_timing.py",
            "tests/server/test_nautilus_bridge_catalog.py",
            "tests/server/test_nautilus_bridge_data_contract.py",
            "tests/server/test_nautilus_bridge_factor_stream.py",
            "tests/server/test_nautilus_bridge_historical_fees.py",
            "tests/server/test_nautilus_bridge_historical_rule_events.py",
            "tests/server/test_nautilus_bridge_integration.py",
            "tests/server/test_nautilus_bridge_rule_transition.py",
            "tests/server/test_nautilus_catalog_replay.py",
        ],
    )


def test_all_declared_module_targets_exist():
    assert all((selector.ROOT / "tests" / name).is_dir()
               for group in selector.IMPACT.values() for name in group)
    assert all((selector.ROOT / path.split("::", 1)[0]).is_file()
               for group in selector.EXACT_PATH_TESTS.values() for path in group)
    assert all((selector.ROOT / path.split("::", 1)[0]).is_file()
               for group in selector.PREFIX_PATH_TESTS.values() for path in group)


def test_staged_and_push_ranges_are_separate(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "tools/cli").mkdir(parents=True)
    (repo / "tools/cli/app.py").write_text("original\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "branch", "-f", "origin/feat", base)
    (repo / "tools/cli/app.py").write_text("pushed\n")
    _git(repo, "commit", "-qam", "outgoing")
    head = _git(repo, "rev-parse", "HEAD")
    (repo / "tools/factors").mkdir(parents=True)
    (repo / "tools/factors/new.py").write_text("staged\n")
    _git(repo, "add", ".")
    monkeypatch.setattr(selector, "ROOT", repo)

    assert selector.staged_paths() == {"tools/factors/new.py"}
    assert selector.pushed_paths(f"refs/heads/feat {head} refs/heads/feat {base}\n") == {
        "tools/cli/app.py"
    }
    assert selector.pushed_paths(f"refs/heads/new {head} refs/heads/new {selector.ZERO_SHA}\n") == {
        "tools/cli/app.py"
    }
    assert selector.pushed_paths(f"refs/heads/feat {base} refs/heads/feat {base}\n") == set()


def test_native_catalog_runtime_changes_keep_python_hook_scoped():
    mode, targets = selector.select({"native/nautilus_factor_bridge/src/replay.rs",
                                     "native/nautilus_factor_bridge/tests/catalog_runtime.rs",
                                     "native/nautilus_factor_bridge/Cargo.toml",
                                     "native/nautilus_factor_bridge/Cargo.lock"})
    assert mode == "SCOPED"
    assert set(targets) == set(selector.FACTOR_PLAN_TESTS)


def test_latex_and_intermediate_migration_selects_shared_public_contracts():
    mode,targets=selector.select({'tools/factors/adapters/alpha/presentation.py',
        'tools/factors/adapters/alpha/evaluation/run_result.py','server/jobs/factor_analysis/evaluation.py'})
    assert mode=='SCOPED'
    assert set(targets)==set(selector.LATEX_QUERY_TESTS) | {
        "tests/factors/test_factor_evaluation_batch.py",
        "tests/factors/test_factor_evaluation_session.py",
        "tests/factors/test_data_present_mask.py",
        "tests/server/test_factor_evaluation_runtime.py",
    }
    assert 'vendor/py-alpha-lib/py-binding/python/tests/test_factor_presentation.py' in targets


def test_cli_naming_migration_stays_scoped_to_install_config_help_contracts():
    mode, targets = selector.select({"tools/cli/pyproject.toml", "tools/cli/http.py",
        "tools/cli/bootstrap/__init__.py", "tools/cli/manager/config.py",
        "tools/cli/release/materialize.py", "scripts/release/assets.py"})
    assert mode == "SCOPED"
    assert set(targets) == set(selector.CLI_NAMING_TESTS)


def test_shared_factor_benchmarks_and_planning_remain_scoped():
    for path in ("tests/benchmarks/bench_shared_strategy_long_replay.py",
                 "tests/benchmarks/bench_public_batch_signal_term.py",
                 "server/modules/single_factor_test/planning.py"):
        mode, targets = selector.select({path})
        assert mode == "SCOPED"
        assert targets and all((selector.ROOT / target).is_file() for target in targets)
        assert "tests/server" not in targets and "tests/factors" not in targets

    mode, targets = selector.select({"server/modules/single_factor_test/planning.py"})
    assert mode == "SCOPED"
    assert set(targets) == {
        *selector.SHARED_STRATEGY_TESTS,
        "tests/server/test_job_planning_import_boundary.py",
    }


def test_nautilus_roll_acceptance_selects_focused_contracts():
    for path in (
        "tests/server/test_nautilus_bridge_roll_route.py",
        "tests/server/test_nautilus_bridge_factor_stream.py",
        "tests/benchmarks/bench_nautilus_roll_adjustment_parity.py",
    ):
        mode, targets = selector.select({path})
        assert mode == "SCOPED"
        assert "tests/server" not in targets
        assert all((selector.ROOT / target).is_file() for target in targets)


def test_linux_acceptance_plan_and_real_io_probe_select_their_contracts():
    for path in ("tests/benchmarks/plan_linux_execution_acceptance.py",
                 "tests/benchmarks/verify_execution_io.py",
                 "tests/benchmarks/test_linux_execution_plan.py",
                 "tests/benchmarks/fixtures/execution-runtime.Dockerfile",
                 "tests/benchmarks/fixtures/execution-runtime.Dockerfile.dockerignore"):
        expected = ["tests/benchmarks/test_linux_execution_plan.py"]
        if path == "tests/benchmarks/verify_execution_io.py":
            expected = sorted([*expected, "tests/benchmarks/test_leomax_phase1.py"])
        assert selector.select({path}) == ("SCOPED", expected)


def test_linux_native_audit_and_identity_fixture_select_only_local_contracts():
    for path, test in [
        ("tests/benchmarks/audit_execution_native.py", "tests/benchmarks/test_execution_native_audit.py"),
        ("tests/benchmarks/fixtures/worker-runtime.Dockerfile", "tests/benchmarks/test_execution_native_audit.py"),
        ("tests/benchmarks/fixtures/worker-runtime.Dockerfile.dockerignore", "tests/benchmarks/test_execution_native_audit.py"),
        ("tests/benchmarks/fixtures/worker-runtime-requirements.txt", "tests/benchmarks/test_execution_native_audit.py"),
        ("tests/benchmarks/prepare_execution_fixture.py", "tests/benchmarks/test_execution_fixture.py"),
    ]:
        assert selector.select({path}) == ("SCOPED", [test])


def test_portable_phase1_tools_select_the_budget_and_integrity_contracts():
    for path in ("tests/benchmarks/run_leomax_phase1.py", "tests/benchmarks/package_leomax_phase1.py",
                 "tests/benchmarks/test_leomax_phase1.py"):
        assert selector.select({path}) == ("SCOPED", ["tests/benchmarks/test_leomax_phase1.py"])
    assert selector.select({"tests/benchmarks/test_native_worker_cgroup.py"}) == (
        "SCOPED", ["tests/benchmarks/test_native_worker_cgroup.py"],
    )


def test_report_sync_helpers_select_only_relevant_contracts():
    for path in ("tools/cli/release/research_reporting/local_auto_sync.py",
                 "tools/cli/release/research_reporting/local_pull.py",
                 "tools/cli/release/research_reporting/local_catalog_import.py",
                 "tools/cli/release/research_reporting/local_server_reports.py",
                 "tools/cli/release/research_reporting/local_catalog.py",
                 "tools/cli/release/research_reporting/local_sync_baseline.py"):
        mode, targets = selector.select({path})
        assert mode == "SCOPED"
        expected = {"tests/release/test_local_sync_baseline.py",
                    "tests/release/test_local_report_attach_manager.py",
                    "tests/release/test_local_research_rpc.py",
                    "tests/server/test_catalog_report_client_sync.py",
                    "tests/server/test_client_local_report_publication.py",
                    "tests/release/test_local_server_reports.py",
                    "tests/release/test_local_research_catalog.py"}
        if path.endswith("/local_catalog.py"):
            expected.update(selector._SQLITE_LIFECYCLE_TARGETS)
            expected.add("tests/release/test_client_wheel.py")
        assert set(targets) == expected


def test_manager_token_migration_avoids_unrelated_test_directories():
    for path in ("apple/Sources/Networking/ManagerSessionTokenStore.swift",
                 "tests/fixtures/manager_session_token_isolation.swift"):
        mode, targets = selector.select({path})
        assert mode == "SCOPED"
        assert targets == ["tests/release/test_manager_session_token_isolation.py"]


def test_non_bar_research_boundary_selects_actual_alpha_and_source_contracts():
    for path in ("tests/benchmarks/verify_fund_provider.py",
                 "traderesearch_data/research/__init__.py",
                 "traderesearch_data/research/columns.py",
                 "traderesearch_data/research/catalog.py",
                 "server/jobs/factor_analysis/research_columns.py"):
        expected = ["tests/server/test_research_columns.py"]
        if path in {"traderesearch_data/research/columns.py", "server/jobs/factor_analysis/research_columns.py"}:
            expected.insert(0, "tests/server/test_research_column_jobs.py")
        assert selector.select({path}) == ("SCOPED", expected)


def test_non_bar_job_wiring_keeps_existing_and_new_regression_suites():
    for path in ('sources/research.py', 'server/modules/research/research_column_routes.py',
                 'server/jobs/planning/research_execution.py', 'server/jobs/dispatch/research_runners.py',
                 'tools/parameters/DataColumnParam.py', 'traderesearch_data/research/columns.py'):
        mode, targets = selector.select({path})
        assert mode == 'SCOPED'
        assert 'tests/server/test_research_column_jobs.py' in targets


def test_queue_probe_and_clean_resolver_select_offline_native_boundary_checks():
    for path in ('tests/benchmarks/package_leomax_queue_job.py', 'tests/benchmarks/run_leomax_queue_job.py',
                 'tests/benchmarks/leomax_queue_job_probe.py', 'tests/benchmarks/verify_declared_research_job.py',
                 'server/services/factor_inputs/resolver.py'):
        mode,targets=selector.select({path})
        assert mode=='SCOPED'
        assert 'tests/benchmarks/test_leomax_queue_job.py' in targets


def test_amqp_publisher_change_selects_confirmation_outbox_and_planning_checks():
    mode,targets=selector.select({'server/jobs/dispatch/dispatcher.py'})
    assert mode=='SCOPED'
    assert set(targets)=={'tests/server/test_job_dispatch_runner.py',
                          'tests/server/test_job_dispatch_outbox.py',
                          'tests/server/test_job_dispatch_planning.py'}


def test_managed_run_failure_receipt_selects_its_reader_contract():
    assert selector.select({"tests/benchmarks/fixtures/managed-image-admissions/run-source-failure.json"}) == (
        "SCOPED", ["tests/benchmarks/test_managed_job_chain.py"],
    )


def test_excel_ic_audit_helper_selects_native_batch_and_lifecycle_contracts():
    assert selector.select({"tests/calc/ic_audit.py"}) == (
        "SCOPED", [
            "tests/factors/test_ic_audit_batch.py",
            "tests/factors/test_ic_batch_evaluation.py",
            "tests/factors/test_test_result_lifecycle.py",
        ],
    )


def test_current_keycloak_directory_fixture_selects_catalog_and_detail_boundaries():
    assert selector.select({"tests/directory_projection_fixture.py"}) == (
        "SCOPED", [
            "tests/scripts/test_worktree_manager_catalog_offline.py",
            "tests/server/test_factor_detail_http.py",
        ],
    )


def test_synthetic_research_transport_selects_real_creator_grant_and_read_contracts():
    assert selector.select({"tests/keycloak_research_fixture.py"}) == (
        "SCOPED", [
            "tests/scripts/test_worktree_manager_artifact_transfer_access.py",
            "tests/scripts/test_worktree_manager_federation_sync.py",
            "tests/server/test_agent_flow_authorization.py",
            "tests/server/test_current_research_identity_fixture.py",
            "tests/server/test_dispatch_overview.py",
            "tests/server/test_job_report_publication.py",
            "tests/server/test_keycloak_research_authorization.py",
            "tests/server/test_research_export.py",
            "tests/server/test_server_research.py",
            "tests/server/test_server_research_collaboration.py",
        ],
    )

def test_manager_session_fixture_selects_live_admission_and_capability_boundaries():
    assert selector.select({"tests/manager_keycloak_fixture.py"}) == (
        "SCOPED", [
            "tests/scripts/test_worktree_manager_artifact_transfer_access.py",
            "tests/scripts/test_worktree_manager_federation_sync.py",
            "tests/server/test_agent_flow_authorization.py",
            "tests/server/test_client_release_upload.py",
            "tests/server/test_job_report_publication.py",
            "tests/server/test_local_run_transfer.py",
            "tests/server/test_manager_server_access.py",
            "tests/server/test_protocol_manifest.py",
            "tests/server/test_server_admission.py",
            "tests/server/test_server_research.py",
        ],
    )

def test_retired_publication_checks_keep_current_report_and_grant_replacement_tests():
    assert selector.select({"tests/server/test_research_publication_sync_owner.py"}) == (
        "SCOPED", [
            "tests/server/test_current_research_identity_fixture.py",
            "tests/server/test_report_document_api.py",
            "tests/server/test_research_publication_sync_owner.py",
        ],
    )


def test_current_principal_picker_keeps_real_explicit_sharing_contract():
    assert selector.select({"tests/server/test_research_catalog_keycloak_session.py"}) == (
        "SCOPED", [
            "tests/server/test_current_research_identity_fixture.py",
            "tests/server/test_keycloak_research_authorization.py",
            "tests/server/test_research_catalog_keycloak_session.py",
        ],
    )


def test_react_sharing_retirement_keeps_private_creation_and_claim_contracts():
    assert selector.select({"tests/scripts/test_research_sharing_browser.py"}) == (
        "SCOPED", [
            "tests/scripts/test_research_sharing_browser.py",
            "tests/server/test_current_research_identity_fixture.py",
            "tests/server/test_research_keycloak_share_links.py",
        ],
    )


def test_visitor_provider_fixture_keeps_http_policy_boundary():
    assert selector.select({"tests/server/test_keycloak_visitor.py"}) == (
        "SCOPED", ["tests/scripts/test_worktree_manager_public_catalog.py", "tests/server/test_keycloak_visitor.py"],
    )


def test_sqlite_factory_and_migrated_callers_keep_real_lifecycle_and_scope_consumers():
    required = {
        "tests/data/test_sqlite_connection_lifecycle.py", "tests/server/test_product_tree_page_index.py",
        "tests/server/test_dispatch_audit.py", "tests/server/test_keycloak_research_cutover.py",
        "tests/server/test_permission_migration_inventory.py", "tests/server/test_catalog_report_client_sync.py",
        "tests/release/test_local_research_catalog.py", "tests/server/test_job_repository.py",
    }
    for path in ("tools/data/sqlite/db.py", "server/identity/keycloak_research.py",
                 "server/identity/keycloak_research_cutover.py", "server/jobs/dispatch/audit.py",
                 "server/permissions/migration_inventory.py", "server/services/product_tree_pages.py",
                 "tools/cli/release/research_reporting/local_catalog.py"):
        mode, targets = selector.select({path})
        assert mode == "SCOPED"
        assert required <= set(targets)


def test_strategy_web_edits_select_individual_contract_tests():
    assert not (selector.ROOT / "server/manager/web/catalog/strategy-library-list.js").exists()
    mode, targets = selector.select({"web/app/src/configuration/strategy-editor.tsx", "server/manager/http/strategy_library_routes.py"})
    assert mode == "SCOPED"
    assert {"tests/server/test_strategy_library.py", "tests/release/test_configuration_editor_frontend.py",
            "tests/scripts/test_worktree_manager_client_app.py::test_strategy_library_patch_uses_manager_application_route"} <= set(targets)


def test_nautilus_run_spec_and_source_ui_select_focused_tests():
    assert not (selector.ROOT / "server/manager/web/catalog/source-list.js").exists()
    mode, targets = selector.select({"server/services/nautilus_bridge/native_configuration.py",
        "server/services/nautilus_bridge/source_registry.py", "server/services/nautilus_bridge/capabilities.py",
        "web/app/src/pages/source-detail.tsx"})
    assert mode == "SCOPED"
    assert {"tests/server/test_nautilus_native_configuration_contract.py",
            "tests/server/test_nautilus_source_capabilities.py", "tests/server/test_nautilus_source_declarations.py",
            "tests/release/test_configuration_editor_frontend.py"} <= set(targets)
    assert all((selector.ROOT / path.split("::")[0]).exists() for path in targets)


def test_nautilus_strategy_review_report_and_trading_ui_select_focused_tests():
    assert not (selector.ROOT / "server/manager/web/trading/workbench.js").exists()
    mode, targets = selector.select({"web/app/src/pages/trading.tsx", "web/app/src/pages/test-configuration.tsx",
                                    "web/app/src/components/report-branch-reader.tsx"})
    assert mode == "SCOPED"
    assert {"tests/release/test_configuration_editor_frontend.py", "tests/scripts/test_mobile_chart_expand_browser.py",
            "tests/scripts/test_workspace_assistance_behavior.py"} <= set(targets)
    assert all((selector.ROOT / path.split("::")[0]).exists() for path in targets)


def test_factor_expr_streaming_changes_select_bounded_contract_tests():
    assert not (selector.ROOT / "tools/factors/expr.py").exists()
    mode, targets = selector.select({"tools/factors/expr.py"})
    assert mode == "SCOPED" and "tests" not in targets
    # A retired shared core path must still cover the current native replacement,
    # whether selected as individual modules or their containing test directory.
    for path in selector.INCREMENTAL_FACTOR_TESTS:
        if not path.startswith("vendor/"):
            assert any(path == target or path.startswith(target + "/") for target in targets)
    assert not any(path.startswith("tests/backtest/native/") for path in targets)
    # Operator source now belongs to Alpha; its own changes retain vendor gates.
    vendor_mode, vendor_targets = selector.select({"vendor/py-alpha-lib/"})
    assert vendor_mode == "SCOPED"
    for path in selector.INCREMENTAL_FACTOR_TESTS:
        assert any(path == target or path.startswith(target + "/") for target in vendor_targets)


def test_screening_adapter_has_focused_existing_job_and_configuration_tests():
    mode, targets = selector.select({
        'server/services/screening_strategy_runs.py',
        'server/jobs/dispatch/executor_app.py',
        'server/jobs/planning/runners.py',
        'server/services/research_configurations.py',
    })
    assert mode == 'SCOPED'
    assert 'tests/server/test_screening_strategy.py' in targets
    assert 'tests/server/test_job_dispatch_executors.py' in targets
    assert 'tests/server/test_job_dispatch_planning.py' in targets
    assert 'tests/server/test_research_configuration_factor_identity.py' in targets
    assert 'tests/server' not in targets


def test_screening_integration_keeps_actual_dispatch_identity_and_ui_coverage():
    for path, required in {
        "server/jobs/dispatch/executor_app.py": {"tests/server/test_nautilus_job_executor.py", "tests/server/test_screening_strategy.py"},
        "server/manager/http/job_proxy_routes.py": {"tests/scripts/test_worktree_manager_client_app.py", "tests/server/test_screening_manager_target.py"},
        "scripts/test/verify_screening_legacy_client.js": {"tests/scripts/test_legacy_frontend_retirement.py", "tests/scripts/test_screening_workbench_browser.py"},
    }.items():
        mode, targets = selector.select({path})
        assert mode == "SCOPED" and required <= set(targets)


def test_retired_group_suite_keeps_current_server_coverage_on_fresh_checkout():
    for name in ("factors", "testers", "analytics"):
        assert "group" not in selector.IMPACT[name]
        assert "server" in selector.IMPACT[name]
