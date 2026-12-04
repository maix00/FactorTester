"""The editor projects registry metadata; it does not become an execution API."""
from copy import deepcopy
from uuid import uuid4

import pytest

from server.manager.services.test_authoring import TestAuthoringService as AuthoringService
from server.manager.services.test_authoring import TestAuthoringError as AuthoringError
from tools.testers.settings.applications import nautilus_configuration_registry
from tools.testers.settings.json_schema import configuration_editor_contract


def test_registry_projection_preserves_each_registered_execution_field():
    contract = configuration_editor_contract()
    fields = contract["schema"]["properties"]["analyses"]["properties"]["backtest"]["properties"]["execution"]["properties"]["settings"]["properties"]
    app = nautilus_configuration_registry.get("group_test")
    expected = {key for key, setting in app.settings.items()
                if setting.execution_policy == "include" and not setting.adapter_managed}
    assert set(fields) == expected
    assert fields["factor_mode"]["default"] == "precomputed"
    assert "generate_backtest_report" not in fields
    assert "allow_bundle_adjusted_data" not in fields
    for row in contract["catalog"]:
        if row["analysis"] == "backtest":
            assert row["scope_policy"] == app.settings[row["key"]].scope_policy.value
            assert row["group_title"] == app.tabs[row["group"]].label
    assert contract["schema"]["additionalProperties"] is True
    assert len({tuple(row["path"]) for row in contract["catalog"]}) == len(contract["catalog"])


def test_schema_is_metadata_only_independent_and_localized():
    first = configuration_editor_contract()
    second = configuration_editor_contract(locale="en")
    assert first["catalog"][0]["title"] != second["catalog"][0]["title"]
    expected = deepcopy(second)
    first["catalog"][0]["value"] = "changed"
    assert configuration_editor_contract(locale="en") == expected


def test_authenticated_authoring_dispatch_exposes_schema_without_workspace_reads():
    path = "/api/test-authoring/configuration-schema"
    assert AuthoringService.handles(path, "GET")
    assert not AuthoringService.handles(path, "PUT")
    value = AuthoringService().get(path, owner="alice", query={"locale": ["en"]}).payload
    assert value["success"] is True
    assert value["schema"]["properties"]["schema_version"]["const"] == 3
    backtest = value["schema"]["properties"]["analyses"]["properties"]["backtest"]["properties"]
    settings = backtest["execution"]["properties"]["settings"]["properties"]
    venue = settings["venues"]["items"]["properties"]
    assert backtest["venues"]["items"]["properties"] == venue
    assert venue["base_currency"]["readOnly"] is True
    native = venue["native_config"]["properties"]
    assert [item["const"] for item in native["book_type"]["oneOf"]] == ["L1_MBP", "L2_MBP", "L3_MBO"]
    assert native["fee_model"]["properties"]["commission"]["anyOf"][0]["type"] == "string"
    assert any(item["visible_if"] == {"fill_model.type": ["volume_participation"]}
               for item in value["venue_editor"]["fields"])
    assert settings["strategy_venue_bindings"]["items"]["properties"]["venue_ids"]["uniqueItems"] is True
    assert {"initial_capital_major", "base_currency"} <= set(settings)
    assert {"initial_capital_major", "base_currency"}.isdisjoint(
        row["key"] for row in value["catalog"] if row["analysis"] == "backtest"
    )
    assert {item["name"] for item in value["outputs"] if "backtest" in item["analyses"]} == {
        "backtest_report", "backtest_orders", "backtest_fills", "backtest_order_events", "backtest_positions",
        "backtest_market_bars", "backtest_resting_prices",
        "backtest_account", "backtest_turnover", "backtest_factor_series", "backtest_portfolio_equity",
    }


def test_suggested_defaults_are_copies_of_the_registered_values():
    contract = configuration_editor_contract()
    app = nautilus_configuration_registry.get("group_test")
    for item in contract["catalog"]:
        if item["analysis"] == "backtest":
            assert item["value"] == app.settings[item["key"]].default


def test_existing_save_api_preserves_extensions_owner_scope_and_revision():
    service = AuthoringService()
    owner = f"schema-editor-{uuid4().hex}"
    created = service.write("POST", "/api/test-authoring/workspaces", owner=owner,
                            payload={"title": "Schema editor test", "factors": []}).payload
    path = f'/api/test-authoring/workspaces/{created["workspace"]["workspace_id"]}/configuration'
    original = service.get(path, owner=owner).payload["configuration"]
    candidate = deepcopy(original["payload"])
    candidate["extension"] = {"unknown": [0, False, None]}
    saved = service.write("PUT", path, owner=owner, payload={
        "expected_revision": original["revision"], "payload": candidate,
    }).payload["configuration"]
    assert saved["payload"]["extension"] == candidate["extension"]
    assert saved["revision"] > original["revision"]
    with pytest.raises(AuthoringError) as conflict:
        service.write("PUT", path, owner=owner, payload={
            "expected_revision": original["revision"], "payload": candidate,
        })
    assert conflict.value.status == 409
    with pytest.raises(AuthoringError) as forbidden:
        service.get(path, owner=owner + "-other")
    assert forbidden.value.status == 404


def test_ic_input_defaults_match_the_typed_group_authoring_contract():
    from tools.cli.identities.factor import freeze_factor_identity
    from tools.testers.ic_test.configuration.authoring.configuration import ICRunAuthoringConfiguration
    factor = freeze_factor_identity(owner_ref="principal:test", family_alias="F", factor_alias="F|N:1", family_formula_fingerprint="a" * 64, self_formula_fingerprint="b" * 64)
    contract = configuration_editor_contract()
    defaults = contract["input_defaults"]["ic"]
    group = {"config_group_id": "ic-1", "product_scope_ref": "group:test", "factor_ref": factor["ref"], **defaults}
    request = ICRunAuthoringConfiguration.from_dict({"schema_version": 2, "configuration_groups": [group]}).core_tests[0]
    assert request.horizon.mode == "scale_aware"
    group["horizon"] = {"sampling": "explicit", "bases": ["signal"], "multipliers": [1, 5]}
    request = ICRunAuthoringConfiguration.from_dict({"schema_version": 2, "configuration_groups": [group]}).core_tests[0]
    assert request.horizon.multipliers == (1, 5)
    schema = contract["input_schemas"]["ic"]
    assert schema["properties"]["entry_delay_bars"]["minimum"] == 0
    assert schema["properties"]["horizon"]["required"] == ["sampling"]


def test_editable_plan_round_trips_explicit_outputs_for_its_test_type():
    from server.services.execution_plans import document, encode

    configuration = {"schema_version": 3, "shared": {}, "analyses": {"backtest": {}}, "ui": {}}
    plan = document(configuration)
    assert plan["run_spec"]["output_requests"] == []
    plan["run_spec"]["output_requests"] = ["backtest_orders", "backtest_factor_series"]
    assert document(encode(plan))["run_spec"]["output_requests"] == [
        "backtest_orders", "backtest_factor_series",
    ]
    plan["run_spec"]["output_requests"] = ["ic_series"]
    with pytest.raises(ValueError, match="requires one of analyses"):
        encode(plan)


def test_saved_factor_series_group_expands_to_explicit_outputs():
    from server.services.execution_plans import document, selection

    payload = {"ui": {"_execution_plan": {
        "analyses": ["ic"], "output_requests": ["ic_series", "factor_series"],
    }}}
    expected = ["ic_series", "factor_series_values", "factor_series_overview", "factor_series_summary"]
    assert document(payload)["run_spec"]["output_requests"] == expected
    assert selection(payload)["output_requests"] == expected
    assert payload["ui"]["_execution_plan"]["output_requests"] == ["ic_series", "factor_series"]
