from __future__ import annotations

from tests.testers.settings.application_registry import setting_application


def test_backtest_run_fields_are_frozen_by_the_current_run_contract() -> None:
    manifest = setting_application("group_test").manifest()
    fields = {item["key"]: item for item in manifest["run_fields"]}
    assert list(fields) == [
        "task_name", "acting_profile_ref", "service_port", "retention_mode",
        "output_requests",
    ]
    assert fields["retention_mode"]["freeze_target"] == "run_spec.retention_mode"
    assert fields["output_requests"]["freeze_target"] == "run_spec.output_requests"


def test_factor_upload_control_is_declared_for_every_factor_test() -> None:
    for application in (
        "ic_test", "factor_evaluation", "factor_type_analysis",
    ):
        manifest = setting_application(application).manifest()
        factor_tab = next(
            item
            for item in manifest["tab_lists"]["local-settings"]
            if item["content_adapter"] == "factor_selection"
        )
        assert factor_tab["content_options"] == {}
        contracts = manifest["field_contracts"]["settings"]
        assert {
            "factor_candidates",
            "factor_source_selections",
            "factor_set_selections",
        }.issubset(contracts)
        assert contracts["factor_source_selections"]["value"]["ref_kind"] == (
            "factor_source_selection_list"
        )
