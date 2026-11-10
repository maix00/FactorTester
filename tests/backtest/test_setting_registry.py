from __future__ import annotations

import pandas as pd
import pytest
from flask import Flask

from server.manager.http.page_assistance_routes import validate_document
from server.modules.single_factor_test import sft_bp
from tools.testers.backtest.modules.catalog import BACKTEST_MODULE_CLASSES
from tools.testers.settings import backtest_setting_registry, resolve_group_settings
from tests.backtest.setting_applications import (
    nautilus_configuration_application,
    setting_application,
)


def test_retired_single_factor_html_entry_is_not_registered() -> None:
    app = Flask(__name__)
    app.register_blueprint(sft_bp)

    response = app.test_client().get("/single_factor_test")

    assert response.status_code == 404


def test_backtest_settings_are_owned_by_the_run_spec_registry() -> None:
    application = nautilus_configuration_application()
    assert application.application == "group_test"
    assert application.settings["factor_mode"].default == "precomputed"
    assert application.settings["warmup_mode"].default == "auto"
    assert application.settings["venues"].serialization["kind"] == "nautilus_venue_configs"
    assert "engine_mode" not in application.settings
    assert "strategy_editor" not in application.manifest()


def test_ic_configuration_group_contract_teaches_canonical_creation() -> None:
    contract = backtest_setting_registry.get("ic_test").manifest()[
        "configuration_item_contract"
    ]

    assert contract["create_template"]["entry_delay_bars"] == 0
    assert contract["create_template"]["horizon"] == {"sampling": "scale_aware"}
    assert contract["create_template"]["methods"] == ["rank"]
    assert contract["create_template"]["return_price_basis"] == (
        "next_open_to_open_adjusted"
    )
    assert contract["field_sources"] == {
        "factor_ref": "field:factor_candidates",
        "product_scope_ref": "field:product_path_selection",
    }
    assert "batch_contract" not in contract
    item = {
        **contract["create_template"],
        "config_group_id": "icg-agent-1",
        "batch_id": "icb-agent-1",
        "name": "Agent IC configuration",
        "factor_ref": f"factor:v2:{'a' * 43}",
        "product_scope_ref": "product-group:agent-1",
    }
    validate_document(contract["schema"], item)
    for mode in ("none", "fixed", "auto"):
        validate_document(contract["schema"], {**item, "warmup_mode": mode})
    with pytest.raises(ValueError, match="not an allowed value"):
        validate_document(contract["schema"], {**item, "warmup_mode": "unknown"})



def test_run_fields_are_backend_registered_outside_reusable_templates() -> None:
    ic_fields = {
        item["key"]: item
        for item in backtest_setting_registry.get("ic_test").manifest()["run_fields"]
    }
    backtest_fields = {
        item["key"]: item
        for item in nautilus_configuration_application().manifest()["run_fields"]
    }

    assert list(ic_fields) == [
        "task_name", "acting_profile_ref", "service_port", "retention_mode",
        "output_requests",
    ]
    assert list(backtest_fields) == [
        "task_name", "acting_profile_ref", "service_port", "retention_mode",
        "output_requests",
    ]
    for fields in (ic_fields, backtest_fields):
        assert all("chip_group" not in field for field in fields.values())
        assert fields["task_name"]["default"] == ""
        assert fields["task_name"]["placement"] == "run_identity"
        assert fields["acting_profile_ref"]["default"] == ""
        assert fields["acting_profile_ref"]["value_descriptor"]["editor"] == "profile"
        assert fields["acting_profile_ref"]["placement"] == "run_identity"
    assert backtest_setting_registry.get("ic_test").manifest()["run_settings"] == {
        "key": "run_context",
        "label": "任务提交",
        "description": "本次任务的名称、提交身份、结果保留和生成物选择",
        "order": 0,
        "default_mounted": True,
    }
    assert ic_fields["service_port"] == {
        "key": "service_port",
        "label": "服务端口",
        "default": "",
        "request_location": "query",
        "freeze_target": "job.server_context.port",
        "placement": "global_settings",
        "template_policy": "exclude",
        "order": 10,
        "help_text": "可填写固定端口；留空时由 Manager 自动选择可用服务端口",
        "enabled_payload": None,
        "rules": {
            "visible_if": {},
            "editable_if": {},
            "default_if": {},
            "disabled_values": {},
            "engine_defaults": {},
        },
        "value_descriptor": {
            "value_type": "reference",
            "cardinality": "one",
            "editor": "service_port",
            "format": "",
            "unit": "",
            "option_source": "",
            "resolver": "",
            "item_type": "",
            "ref_kind": "service_port",
            "schema": {},
            "options": [],
            "minimum": None,
            "maximum": None,
            "step": None,
        },
    }
    swift_fields = {
        item["key"]: item
        for item in backtest_setting_registry.get("ic_test").manifest(client="swift")["run_fields"]
    }
    assert swift_fields["execution_target"]["value_descriptor"]["editor"] == "select"
    assert swift_fields["execution_target"]["client_targets"] == ["swift"]
    assert swift_fields["local_runtime_server_ref"]["value_descriptor"]["editor"] == "server_picker"
    assert swift_fields["local_runtime_bundle_ref"]["value_descriptor"]["editor"] == "runtime_bundle_picker"
    assert swift_fields["local_runtime_server_ref"]["rules"]["visible_if"] == {
        "execution_target": ["local"],
    }
    assert ic_fields["retention_mode"]["freeze_target"] == "run_spec.retention_mode"
    assert ic_fields["retention_mode"]["template_policy"] == "exclude"
    assert ic_fields["output_requests"]["freeze_target"] == "run_spec.output_requests"
    assert ic_fields["output_requests"]["template_policy"] == "include"
    assert ic_fields["output_requests"]["value_descriptor"]["editor"] == "output_picker"
    assert ic_fields["output_requests"]["value_descriptor"]["cardinality"] == "many"
    assert ic_fields["output_requests"]["placement"] == "outputs"
    assert backtest_fields["retention_mode"]["freeze_target"] == "run_spec.retention_mode"
    assert backtest_fields["output_requests"]["freeze_target"] == "run_spec.output_requests"
    assert all(
        field["template_policy"] == "exclude"
        for key, field in backtest_fields.items()
        if key != "output_requests"
    )


@pytest.mark.parametrize(
    ("application", "expected"),
    (
        ("group_test", ["factor", "data_source", "time", "frequency", "execution"]),
        (
            "ic_test",
            ["test_template", "time"],
        ),
        (
            "factor_evaluation",
            ["product_path_selection", "time", "factor"],
        ),
        (
            "factor_type_analysis",
            ["product_path_selection", "time", "factor", "method"],
        ),
    ),
)
def test_time_range_is_always_mounted_by_default(
    application: str,
    expected: list[str],
) -> None:
    manifest = setting_application(application).manifest()

    assert manifest["default_mounted_tabs"]["local-settings"] == expected


def test_every_mountable_tab_audits_every_registered_field() -> None:
    """Do not let a lazy tab or adapter-managed field bypass the contract."""
    for client in ("web", "swift"):
        errors = backtest_setting_registry.audit_mounts(client=client)
        assert errors == [], "\n".join(errors)

    single = backtest_setting_registry.get("factor_evaluation").manifest()
    tabs = {
        tab["key"]: tab
        for tab in single["tab_lists"]["local-settings"]
    }
    assert tabs["factor"]["content_adapter"] == "factor_selection"
    assert tabs["product_path_selection"]["content_adapter"] == (
        "product_path_selection"
    )


def test_ic_setting_manifest_is_registered_and_lazy_loaded() -> None:
    application = backtest_setting_registry.get("ic_test")

    index = application.manifest()
    time_tab = application.tab_manifest("time")
    product_tab = application.tab_manifest("product_path_selection")

    assert "settings" not in index
    assert [tab["key"] for tab in index["tab_lists"]["local-settings"]] == [
        "test_template", "factor", "category", "product_path_selection", "time", "data_source", "frequency",
        "summary", "quantile_portfolio_statistics",
    ]
    assert [tab["key"] for tab in index["tab_lists"]["group-settings"]] == [
        "return_frequency", "delay", "ic_method",
    ]
    assert index["configuration_item_contract"]["owned_tabs"] == [
        "return_frequency", "delay", "ic_method",
    ]
    assert index["defaults"]["setting_template"]["serialization"] == {
        "kind": "setting_template",
        "template_scope": "ic_test",
    }
    for key in (
        "setting_template",
        "factor_candidates",
        "factor_source_selections",
        "category_candidates",
        "product_path_candidates",
        "product_path_selections",
    ):
        assert index["defaults"][key]["execution_policy"] == "authoring_only"
    assert index["defaults"]["category"]["execution_policy"] == "include"
    assert index["defaults"]["ic_lags"]["execution_policy"] == "include"
    assert [
        key for key in (
            "factor_owner_ref", "factor_git_commit", "factor_family_ref",
            "factor_params", "factor_candidates", "factor_selections",
            "factor_source_selections",
        ) if key in index["defaults"]
        ] == ["factor_candidates", "factor_selections", "factor_source_selections"]
    assert index["defaults"]["factor_selections"]["execution_policy"] == "authoring_only"
    assert index["defaults"]["factor_selections"]["serialization"] == {
        "kind": "factor_selection_list", "display_order": 30,
        "item_kind": "factor", "multi": True,
        "candidate_field": "factor_candidates", "fallback": "candidates",
        "id_keys": ("ref",),
        "label_keys": ("alias",),
        "item_fields": (
            "schema_version", "ref", "alias", "owner_ref", "identity",
            "source_kind", "transient_factor_id",
        ),
    }
    item_fields = index["defaults"]["factor_candidates"]["serialization"]["item_fields"]
    assert {"schema_version", "ref", "alias", "owner_ref", "identity"}.issubset(
        item_fields
    )
    assert not {
        "factor_git_commit", "git_commit", "git_blob", "relative_path",
        "factor_family_ref", "family_ref",
    }.intersection(item_fields)
    assert index["default_mounted_tabs"] == {
        "local-settings": ["test_template", "time"],
        "group-settings": [],
    }
    tabs = {tab["key"]: tab for tab in index["tab_lists"]["local-settings"]}
    assert tabs["test_template"]["content_adapter"] == "test_templates"
    assert tabs["factor"]["content_adapter"] == "factor_selection"
    assert tabs["category"]["content_adapter"] == "category_selection"
    assert tabs["product_path_selection"]["content_adapter"] == (
        "product_path_selection"
    )
    assert tabs["factor"].get("content_options") == {}
    chips = {chip["key"]: chip for chip in index["chip_fields"]}
    assert chips["factor_candidates"]["source_adapter"] == "selected_factor_candidates"
    assert chips["product_path_selection"]["source_keys"] == ("product_group",)
    assert chips["factor_candidates"]["detail_overlay"] == {
        "kind_source_key": "factorCandidateDetailKind", "mode": "view",
        "source_key": "factor_candidate_detail", "ref_key": "target_ref",
    }
    assert chips["product_path_selection"]["source_adapter"] == (
        "selected_product_paths"
    )
    assert chips["product_path_selection"]["label"] == "产品组"
    assert chips["product_path_selection"]["detail_overlay"] == {
        "kind": "product_group", "mode": "view", "source_key": "product_group",
    }
    assert index["defaults"]["product_path_selections"]["module"] == "product_selection"
    horizon_field = index["defaults"]["forward_return_horizons"]
    assert horizon_field["value"] == {"sampling": "scale_aware"}
    assert horizon_field["value_descriptor"]["editor"] == "ic_horizon_grid"
    assert horizon_field["module"] == "return_frequency"
    assert index["defaults"]["return_price_basis"]["value"] == "next_open_to_open_adjusted"
    assert index["defaults"]["ic_lags"]["value"] == [0]
    assert index["defaults"]["ic_lags"]["value_descriptor"]["editor"] == "ic_delay_grid"
    assert index["defaults"]["ic_lags"]["tab_key"] == "delay"
    assert [section["key"] for section in index["settings_sections"]] == [
        "authoring", "scope", "data", "core", "analysis",
    ]
    assert {
        tab["key"]: tab["section_key"]
        for tab in index["tab_lists"]["group-settings"]
    }["delay"] == "core"
    assert "信号 bar" in index["defaults"]["ic_lags"]["help_text"]
    assert index["defaults"]["ic_decay_lags"]["value"] == [5]
    assert index["defaults"]["ic_decay_lags"]["value_descriptor"]["editor"] == "ic_decay_grid"
    assert index["defaults"]["ic_decay_lags"]["label"] == "IC 重采样间隔"
    assert "重采样" in index["defaults"]["ic_decay_lags"]["help_text"]
    assert "自相关阶数" in index["defaults"]["ic_decay_lags"]["help_text"]
    assert index["defaults"]["ic_correlation"]["value"] == "rank"
    assert {
        "group_adjust", "by_group", "min_cross_section_count",
    }.isdisjoint(index["defaults"])
    assert index["defaults"]["start_time"]["rules"]["visible_if"] == {
        "time_precision": ["exact"],
    }
    assert {chip["key"] for chip in index["chip_fields"]} >= {
        "factor_candidates",
        "product_path_selection",
    }
    assert [tab["key"] for tab in index["result_tabs"]][:3] == [
        "cross_sectional_rank_ic",
        "cross_sectional_pearson_ic",
        "ic_summary",
    ]
    assert index["result_tabs"][0]["default"] is True
    assert index["result_tabs"][0]["requires"] == {"ic_correlation": ["rank", "both"]}
    assert {"by_group_ic", "coverage_missing"}.isdisjoint(
        tab["key"] for tab in index["result_tabs"]
    )
    assert [setting["key"] for setting in product_tab["settings"]] == [
        "product_path_candidates", "product_path_selections",
    ]
    assert [setting["key"] for setting in time_tab["settings"]] == [
        "start_date", "end_date", "start_time", "end_time", "time_precision", "timezone",
        "evaluation_split",
    ]


def test_ic_prepare_uses_registered_settings_for_both_methods() -> None:
    from server.modules.single_factor_test.ic import _parse_ic_params, _prepare_ic_compute
    from tools.factors.Parameters import FactorNextPeriodReturns

    from tools.data.types import DataFreq

    class FakeFreq:
        _real = DataFreq("1m")
        name = _real.name
        value = _real.value

        def is_day_multiple(self):
            return False

    class FakeFactor:
        alias = "F1"
        name = "F1"
        freq = FakeFreq()

        def _structural_key(self):
            return ("fake-factor", self.alias)

    class FakeFamily:
        def __init__(self, factor):
            self.factor = factor

        def get_factor_by_alias(self, alias):
            return self.factor if alias == self.factor.alias else None

    class FakeTester:
        products = ["RB.SHF", "HC.SHF"]

    data = {
        "product_path_selection": {
            "product_path_selection_id": "manual-black",
            "paths": ["Product/Futures/CNFutures/黑色/RB.SHF"],
        },
        "factor_family_alias": "Family",
        "factors": [{"alias": "F1", "return_freq": ""}],
        "ic_correlation": "both",
        "return_price_basis": "next_close_to_close_adjusted",
    }

    parsed = _parse_ic_params(data)
    assert parsed[-4] == "both"
    assert parsed[-3] is FactorNextPeriodReturns.THIS_CLOSE_TO_CLOSE_ADJUSTED
    assert parsed[-2:] == (["__scale_aware__"], [1])

    display_columns, _paths_hash, _products, ic_param_map, payloads, *_rest = _prepare_ic_compute(
        data,
        FakeTester(),
        FakeFamily(FakeFactor()),
    )

    assert display_columns == ["F1 · Rank IC", "F1 · Pearson IC"]
    assert {key[-2] for key in ic_param_map} == {"rank", "pearson"}
    assert {key[3] for key in ic_param_map} == {"CLOSE_ADJUSTED"}
    assert {payload["_ic_method"] for payload in payloads.values()} == {"rank", "pearson"}
    resolved_horizons = _rest[-2]
    assert resolved_horizons[0] == "MIN1"
    assert "HOUR1" in resolved_horizons
    assert "DAY1" in resolved_horizons


def test_ic_registered_decay_default_reaches_execution_as_a_lag_list() -> None:
    from server.modules.single_factor_test.ic import _parse_ic_params

    defaults = backtest_setting_registry.get("ic_test").manifest()["defaults"]
    parsed = _parse_ic_params({
        "product_path_selection_id": "manual",
        "factors": [{"alias": "F1"}],
        "ic_decay_lags": defaults["ic_decay_lags"]["value"],
    })

    assert parsed[4] == [5]


def test_ic_prepare_expands_signal_and_explicit_forward_horizons_once() -> None:
    from server.modules.single_factor_test.ic import _prepare_ic_compute
    from tools.data.types import DataFreq

    class FakeFactor:
        alias = "F1"
        name = "F1"
        freq = DataFreq("5m")

        def _structural_key(self):
            return ("fake-factor", self.alias)

    class FakeFamily:
        def get_factor_by_alias(self, alias):
            return FakeFactor() if alias == "F1" else None

    class FakeTester:
        products = []

    data = {
        "product_path_selection_id": "manual",
        "factor_family_alias": "Family",
        "factors": [{"alias": "F1"}],
        "forward_return_horizons": {
            "bases": ["signal", "1m"],
            "multipliers": [1, 5],
        },
    }

    *_prefix, param_map, payloads, _decay, _rolling, _lags, _primary_lag, horizons, primary = _prepare_ic_compute(
        data, FakeTester(), FakeFamily(),
    )

    # signal×1 and explicit 1m×5 coincide at 5m and must not run twice.
    assert horizons == ["MIN5", "MIN25", "MIN1"]
    assert primary == {"F1": "MIN5"}
    assert {key[4] for key in param_map} == {"MIN1", "MIN5", "MIN25"}
    return_aliases = {payload["RE"].alias for payload in payloads.values()}
    assert {"RF:1m", "RF:5m", "RF:25m"} == {
        next(token for token in ("RF:1m", "RF:5m", "RF:25m") if token in alias)
        for alias in return_aliases
    }


def test_scale_aware_horizons_scale_with_signal_frequency() -> None:
    from server.modules.single_factor_test.ic_params import (
        SCALE_AWARE_HORIZON_BASE,
        resolve_forward_horizons,
    )
    from tools.data.types import DataFreq

    one_minute = resolve_forward_horizons(
        DataFreq.MIN1, [SCALE_AWARE_HORIZON_BASE], [1],
    )
    five_minute = resolve_forward_horizons(
        DataFreq.MIN5, [SCALE_AWARE_HORIZON_BASE], [1],
    )

    assert one_minute[0].name == "MIN1"
    assert five_minute[0].name == "MIN5"
    assert "DAY1" in {item.name for item in one_minute}
    assert "DAY1" in {item.name for item in five_minute}
    assert all(
        left.value < right.value
        for left, right in zip(one_minute, one_minute[1:])
    )
    assert all(
        left.value < right.value
        for left, right in zip(five_minute, five_minute[1:])
    )
    assert five_minute[0].value == one_minute[0].value * 5


def test_horizon_sampling_policy_is_explicitly_described() -> None:
    from server.modules.single_factor_test.ic_params import describe_forward_horizon_sampling

    assert describe_forward_horizon_sampling({}) == {
        "mode": "scale_aware", "source": "default_direct_request",
    }
    assert describe_forward_horizon_sampling({
        "forward_return_horizons": {"sampling": "scale_aware"},
    }) == {"mode": "scale_aware", "source": "request"}
    assert describe_forward_horizon_sampling({
        "return_frequency_mode": "factor_frequency",
    }) == {
        "mode": "legacy", "source": "return_frequency_mode",
        "return_frequency_mode": "factor_frequency",
    }


def test_forward_ic_half_life_uses_first_half_amplitude_crossing() -> None:
    from server.modules.single_factor_test.ic_response import _forward_ic_half_life

    stats = {
        "MIN1": {0: pd.Series({"mean": 0.04})},
        "MIN5": {0: pd.Series({"mean": 0.03})},
        "MIN10": {0: pd.Series({"mean": 0.01})},
    }

    result = _forward_ic_half_life(stats, entry_delay_bars=0)

    assert result["status"] == "estimated"
    assert result["duration"] == "MIN7SECOND30"
    assert result["seconds"] == 450.0
    assert result["curve_monotonic_nonincreasing"] is True


def test_factor_type_analysis_reuses_product_path_selection_setting() -> None:
    application = backtest_setting_registry.get("factor_type_analysis")

    index = application.manifest()
    product_tab = application.tab_manifest("product_path_selection")
    method_tab = application.tab_manifest("method")

    assert [tab["key"] for tab in index["tab_lists"]["local-settings"]] == [
        "product_path_selection", "time", "data_source", "frequency", "factor", "method",
    ]
    assert [setting["key"] for setting in product_tab["settings"]] == [
        "product_path_candidates", "product_path_selection",
    ]
    assert index["defaults"]["product_path_selection"]["serialization"]["kind"] == "product_path_selection"
    assert list(index["defaults"]["product_path_selection"]["serialization"]["manual_fields"]) == [
        "product_path_selection_id",
        "paths",
    ]
    assert [setting["key"] for setting in method_tab["settings"]] == [
        "correlation_method",
        "min_periods",
    ]
    assert [tab["key"] for tab in index["result_tabs"]] == [
        "type_overview",
        "reference_factors",
        "product_profiles",
    ]


def test_factor_evaluation_reuses_product_path_selection_setting() -> None:
    application = backtest_setting_registry.get("factor_evaluation")

    index = application.manifest()
    product_tab = application.tab_manifest("product_path_selection")

    assert [tab["key"] for tab in index["tab_lists"]["local-settings"]] == [
        "product_path_selection", "category", "time", "data_source",
        "frequency", "price_type", "factor",
    ]
    category_tab = application.tab_manifest("category")
    assert category_tab["tab"]["content_adapter"] == "category_selection"
    assert [setting["key"] for setting in product_tab["settings"]] == [
        "product_path_candidates", "product_path_selection",
    ]
    assert index["defaults"]["product_path_selection"]["serialization"]["kind"] == "product_path_selection"
    assert list(index["defaults"]["product_path_selection"]["serialization"]["manual_fields"]) == [
        "product_path_selection_id",
        "paths",
    ]
    assert "product" not in index["defaults"]
    assert index["defaults"]["warmup_mode"]["value"] == "none"
    assert index["defaults"]["warmup_window"]["rules"]["visible_if"] == {
        "warmup_mode": ["fixed"],
    }


def test_group_settings_override_local_values_for_each_combination() -> None:
    application = nautilus_configuration_application()

    resolved = resolve_group_settings(
        application,
        local_values={
            "factor_mode": "incremental",
            "initial_capital_major": 1_000_000.0,
        },
        group_values={
            "run-1": {},
            "run-2": {},
        },
        group_ids=("run-1", "run-2"),
    )

    assert resolved["run-1"]["factor_mode"] == "incremental"
    assert resolved["run-2"]["factor_mode"] == "incremental"
    assert resolved["run-1"]["initial_capital_major"] == 1_000_000.0


def test_numeric_setting_strings_are_normalized() -> None:
    application = nautilus_configuration_application()

    resolved = resolve_group_settings(
        application,
        local_values={"initial_capital_major": "123456.5"},
        group_values={"group-1": {}},
        group_ids=("group-1",),
    )

    assert resolved["group-1"]["initial_capital_major"] == 123456.5
    assert "_setting_fallbacks" not in resolved["group-1"]


def test_invalid_explicit_numeric_setting_is_rejected() -> None:
    application = nautilus_configuration_application()

    with pytest.raises(
        ValueError,
        match="setting initial_capital_major requires a number",
    ):
        resolve_group_settings(
            application,
            local_values={"initial_capital_major": ""},
            group_values={"group-1": {}},
            group_ids=("group-1",),
        )


# money_unit_policy's per-engine override behavior (qlib keeps default,
# rqalpha forces engine_native) was specific to that old field's
# engine_defaults/disabled_values mechanism. MinorUnitModule.
# use_minor_units (its replacement) is a plain per-strategy boolean scoped
# to the native engine only -- other engines' money-precision handling
# isn't modeled here, so there's no equivalent cross-engine fallback to test.


def test_execution_price_basis_is_declared_by_the_run_spec() -> None:
    setting = nautilus_configuration_application().settings["execution_price_basis"]
    assert setting.default == "open"
    assert [(option.value, option.label) for option in setting.options] == [
        ("open", "下一 Bar 开盘价"),
    ]


def test_setting_summary_preserves_defaults_but_defers_tab_control_metadata() -> None:
    application = nautilus_configuration_application()
    summary = application.summary()
    full = application.manifest()

    assert summary["manifest_mode"] == "summary"
    assert summary["full_manifest_url"] == "/api/test-authoring/modules/group_test"
    assert set(summary["defaults"]) == set(full["defaults"])
    for key, field in summary["defaults"].items():
        assert field["value"] == full["defaults"][key]["value"]
        assert field["tab_key"] == full["defaults"][key]["tab_key"]
        if "value_descriptor" in full["defaults"][key]:
            assert field["value_descriptor"] == full["defaults"][key]["value_descriptor"]
        assert "help_text" not in field

    tab = application.tab_manifest("execution")
    assert tab["defaults"]
    assert any(
        field.get("value_descriptor", {}).get("options")
        for field in tab["defaults"].values()
    )


def test_ic_strategy_editor_contract_is_registered() -> None:
    application = setting_application("ic_test")
    manifest = application.manifest()
    ic_manifest = manifest
    contract = manifest["strategy_editor"]
    expected = ["__configuration__", "factor", "product_path_selection"]
    assert [item["key"] for item in contract["inner_default_tabs"]] == expected
    assert [item["key"] for item in contract["outer_pre_mounted_tabs"]] == expected
    assert [item["key"] for item in contract["pre_mounted_tabs"]] == expected
    labels = {item["key"]: item["label"] for item in contract["inner_default_tabs"]}
    assert labels["factor"] == "因子"
    assert not set(expected).intersection(contract["outer_only_tabs"])
    assert [item["key"] for item in contract["inner_manual_tabs"]] == ["delay"]
    delay = contract["inner_manual_tabs"][0]
    assert delay["field"] == "ic_lags"
    assert delay["cardinality"] == "one"
    assert delay["minimum"] == 0
    assert delay["item_field"] == "entry_delay_bars"
    assert delay["item_default"] == 0
    assert delay["registration_source"] == {"tab": "delay", "field": "ic_lags"}

    assert contract["outer_scope_tabs"]["factor"]["selection_fields"] == [
        "factor_candidates",
    ]
    assert contract["factor_scope"]["strategy_selection_field"] == "factor_candidate_refs"
    assert contract["outer_scope_tabs"]["factor"]["scope_fields"] == [
        "factor_candidates",
    ]
    assert contract["factor_candidate_sources"]["inner"] == {
        "source_when_outer_mounted": "factor_candidates",
        "selection_mode_when_outer_mounted": "filter",
        "sources_when_outer_unmounted": [
            "factor_set_selections", "factor_source_selections",
        ],
        "selection_mode_when_outer_unmounted": "build_candidate_pool",
        "editor": "shared_object_multi_select",
    }
    inner = contract["inner_factor_fields"]
    assert inner["candidate_selection"]["cardinality"] == "many"
    assert inner["candidate_selection"]["filter_only_when_outer_mounted"] is True
    assert inner["combination_mode"]["key"] == "factor_combination_mode"
    assert inner["combination_mode"]["required_when"] == {
        "min_items": {"factor_candidates": 2},
    }
    assert inner["shared_overridable_fields"] == [
        "factor_role_bindings", "factor_mode", "warmup_mode", "warmup_window",
    ]

    scoped = contract["scoped_fields"]
    assert scoped["factor_candidates"]["outer"]["selection_mode"] == (
        "build_candidate_pool"
    )
    assert scoped["factor_candidates"]["inner"]["selection_mode"] == (
        "filter_or_build_candidates"
    )
    assert scoped["factor_candidates"]["inner"]["source_when_outer_mounted"] == (
        "outer_candidate_pool"
    )
    assert scoped["factor_role_bindings"]["outer"]["visible_when"] == {
        "min_items": {"factor_candidates": 2},
    }
    assert scoped["factor_role_bindings"]["inner"]["visible_when"] == {
        "min_items": {"factor_candidates": 2},
    }
    assert scoped["warmup_window"]["inner"]["visible_when"] == {
        "field_values": {"warmup_mode": ["fixed"]},
    }
    for key in ("factor_mode", "warmup_mode", "warmup_window"):
        assert scoped[key]["inner"]["override_control"] == "direct"
    assert scoped["product_path_candidates"]["inner"][
        "source_when_outer_unmounted"
    ] == "visible_product_group_catalog"
    assert scoped["category_candidates"]["inner"] == {
        "source_when_outer_mounted": "outer_category_pool",
        "source_when_outer_unmounted": "visible_category_catalog",
        "cardinality": "many",
        "selection_mode": "filter_or_build_candidates",
        "filter_only_when_outer_mounted": True,
        "allow_inline_create_when_outer_unmounted": True,
        "editable": True,
    }
    assert contract["outer_scope_tabs"]["category"]["candidate_kind"] == "category"

    assert "time" in contract["outer_only_tabs"]
    assert "data_source" in contract["outer_only_tabs"]
    data_source = manifest["defaults"]["data_source"]
    assert data_source["value"] == "auto"
    assert data_source["value_descriptor"]["cardinality"] == "one"
    assert data_source["value_descriptor"]["editor"] == "select"
    assert contract["candidate_constraints"]["category_candidates"] == {
        "source_field": "data_source",
        "mode_field": "data_source_mode",
        "automatic_mode": "auto",
        "coverage": "complete_path_coverage",
        "side": "outer",
    }
    assert contract["candidate_constraints"]["product_path_candidates"] == {
        "source_field": "data_source",
        "mode_field": "data_source_mode",
        "automatic_mode": "auto",
        "coverage": "complete_product_coverage",
        "side": "outer",
    }

    ic_chips = {item["key"]: item for item in manifest["chip_fields"]}
    assert ic_chips["configuration_name"] == {
        "key": "configuration_name",
        "label": "配置",
        "category": "identity",
        "chip_template": "配置: {configurationName}",
        "source_keys": ("configurationName",),
        "module": "ic_configuration_group",
        "target_tab": "__configuration__",
        "order": 5,
        "inherit_from_root": False,
        "value_resolvers": {},
        "clickable": False,
        "batch_owned": False,
        "source_adapter": "primary_ic_configuration_group",
        "display_scope": "strategy",
        "detail_overlay": None,
    }
    category_chip = next(
        item for item in ic_manifest["chip_fields"] if item["key"] == "category"
    )
    assert category_chip["source_adapter"] == "selected_category"
    assert category_chip["detail_overlay"]["kind"] == "category"
    assert ic_manifest["defaults"]["category"]["show_chip"] is False
