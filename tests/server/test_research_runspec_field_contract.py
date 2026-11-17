from __future__ import annotations

from flask import Flask
import pytest

import settings as Settings
from server.modules.research import research_jobs, research_bp
import server.modules.products.product_path_selection  # noqa: F401 - product resolver
from server.modules.shared.factor_preview_latex import RESOLVED_MATH_EXPR_VERSION
from server.services import factor_registry
from tools.factors.formula_identity import freeze_factor_identity
from tools.factors import FactorFamily
from tools.parameters import DataColumnParam, WindowParam
from server.services.run_input_inspection import instantiate_factor_metadata


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # Exercise RunSpec compilation with the explicit local session contract;
    # production Keycloak enforcement is covered by the identity route tests.
    monkeypatch.setattr("server.identity.auth_mode.keycloak_enabled", lambda: False)
    # These lifecycle fixtures use synthetic product identities. Real category
    # expansion and membership drift are covered by test_product_scope_snapshot.
    monkeypatch.setattr(
        "server.modules.products.product_category_paths.resolve_product_scope_paths",
        lambda paths, **kwargs: sorted(set(paths)),
    )
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", tmp_path / "research-jobs.sqlite")
    factor_sources = {
        family: f"""
from tools.data.types import DataColumn
from tools.factors import FactorFamily
from tools.factors import ColumnRef

class {family}(FactorFamily):
    @staticmethod
    def factor_expr():
        return ColumnRef(DataColumn.CLOSE)
"""
        for family in ("MmRet", "MmMADevRat")
    }
    monkeypatch.setattr(
        factor_registry,
        "load_public_factor_source",
        lambda factor_id: factor_sources.get(str(factor_id)),
    )
    monkeypatch.setattr(
        factor_registry, "factor_from_alias", lambda alias, **_kwargs: alias,
    )
    monkeypatch.setattr(
        research_jobs,
        "_capability_plans",
        lambda prepared, owner: [
            {"kind": kind, "resolved": {"data_requirements": []}}
            for kind in prepared["analyses"]
        ],
    )
    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(research_bp)
    test_client = app.test_client()
    with test_client.session_transaction() as session:
        session["username"] = "alice"
    return test_client


def _create_workspace(client):
    factors = []
    for family in ("MmRet", "MmMADevRat"):
        metadata = instantiate_factor_metadata(
            factor_registry.get_factor_family_instance(f"public:{family}"), {},
        )
        factors.append(freeze_factor_identity(
            owner_ref="public",
            family_alias=family,
            factor_alias=metadata["factor_alias"],
            family_formula_fingerprint=metadata["family_formula_fingerprint"],
            self_formula_fingerprint=metadata["self_formula_fingerprint"],
            params=metadata["normalized_params"],
        ))
    response = client.post("/api/test-authoring/workspaces", json={
        "title": "RunSpec field contract",
        "factors": factors,
    })
    assert response.status_code == 201
    return response.get_json()["workspace"]


def test_factor_metadata_uses_template_latex_and_keeps_resolved_formula_separate():
    class AroonMetadataFamily(FactorFamily):
        @staticmethod
        def factor_expr():
            high = DataColumnParam("H", default_value="HA")
            window = WindowParam("N", default_value="25d")
            rolling = high.rolling(window)
            highest = rolling.argmax_raw().as_intermediate("最高价位置")
            bars = rolling.bars
            days_since_high = (bars - 1.0 - highest).as_intermediate("距最高价天数")
            return ((bars - days_since_high) / bars * 100.0).as_intermediate("Aroon上轨")

    metadata = instantiate_factor_metadata(AroonMetadataFamily(), {"N": "25d"})

    assert r"\textcolor{red}{N}" in metadata["math_expr"]
    assert r"\mathrm{Bars}\left(\textcolor{red}{N}\right)" in metadata["math_expr"]
    assert "25 days 00:00:00" not in metadata["math_expr"]
    assert r"25\,\mathrm{d}" in metadata["resolved_math_expr"]
    assert metadata["resolved_math_expr_version"] == RESOLVED_MATH_EXPR_VERSION


def _update(client, workspace) -> None:
    shared = dict(workspace["configuration"]["payload"]["shared"])
    factor_ref = shared["factors"][0]["ref"]
    payload = {
        "schema_version": 3,
        "shared": shared,
        "analyses": {
            "ic": {
                "execution": {"settings": {}},
                "factor_configs": [{"N": "10d"}],
                "product_paths": ["core8_path"],
            },
            "backtest": {
                "execution": {"settings": {
                    "start_date": "2024-01-02",
                    "end_date": "2024-02-02",
                    "account_currency": "USD",
                    "base_currency": "CNY",
                }},
                "groups": [{
                    "id": "A1", "name": "A1", "splitCount": 5, "groupIndex": 1,
                    "factor_candidate_refs": [factor_ref],
                    "product_path_selection_id": "core8",
                }],
                "product_selections": {
                    "core8": {"id": "core8", "selected_paths": ["core8_path"]},
                },
            },
            "factor_evaluation": {"factor_alias": "MmRet|P:CA|N:10d|$F:1d"},
            "factor_type_analysis": {"factor_alias": "MmRet|P:CA|N:10d|$F:1d"},
        },
        "ui": {"selected_tab": "ic"},
    }
    response = client.put(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/configuration",
        json={
            "expected_revision": workspace["configuration"]["revision"],
            "payload": payload,
        },
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    workspace["configuration"] = response.get_json()["configuration"]


def _run_control_keys(application_name: str) -> set[str]:
    from tools.testers.settings import analysis_settings_registry
    from tools.testers.settings.applications import nautilus_configuration_registry

    registry = (
        nautilus_configuration_registry
        if application_name == "group_test"
        else analysis_settings_registry
    )

    return {
        field["freeze_target"].removeprefix("run_spec.").split(".", 1)[0]
        for field in registry.get(application_name).manifest()["run_fields"]
        if field["freeze_target"].startswith("run_spec.")
    }


def test_ic_runspec_contains_exactly_its_registered_run_controls(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace)
    response = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    })

    assert response.status_code == 202, response.get_data(as_text=True)
    run_spec = response.get_json()["run"]["run_spec"]
    controls = {"retention_mode", "output_requests"}
    assert {key for key in run_spec if key in controls} == _run_control_keys("ic_test")
    assert "step_mode" not in run_spec


def test_backtest_runspec_contains_exactly_its_registered_run_controls(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace)
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
    }
    # Unwrapped historical configurations remain read-only. The current
    # ExecutionPlan path is covered separately below.
    prepared = research_jobs._prepare_local_research_run_request(
        request_payload, owner="alice",
    )
    run_spec = prepared["run_spec"]
    controls = {"retention_mode", "output_requests"}
    assert {key for key in run_spec if key in controls} == _run_control_keys("group_test")
    assert "step_mode" not in run_spec
    assert "continuous_adjustment_policy" not in run_spec
    assert run_spec["run_spec_version"] == 4
    assert "factor_families" not in run_spec["configuration"]["shared"]
    group = run_spec["configuration"]["analyses"]["backtest"]["groups"][0]
    assert group["factor_candidate_refs"] == [
        workspace["configuration"]["payload"]["shared"]["factors"][0]["ref"],
    ]
    assert {"factorAlias", "factorAliases", "factor_alias", "factor_aliases"}.isdisjoint(group)
    execution_settings = run_spec["configuration"]["analyses"]["backtest"]["execution"]["settings"]
    assert execution_settings["account_currency"] == "USD"
    assert execution_settings["base_currency"] == "CNY"
    response = client.post("/api/runs", json=request_payload)
    assert response.status_code == 400
    assert response.get_json()["code"] == "legacy_backtest_unavailable"


def test_execution_plan_freezes_and_submits_current_nautilus_contract(client, monkeypatch) -> None:
    from server.services.execution_plans import encode

    workspace = _create_workspace(client)
    _update(client, workspace)
    configuration = workspace["configuration"]["payload"]
    settings = configuration["analyses"]["backtest"]["execution"]["settings"]
    settings.update({
        "venues": [{
            "name": "CFFEX",
            "account_type": "MARGIN",
            "oms_type": "NETTING",
            "starting_balances": ["1000000 CNY"],
            "native_config": {"fee_model": {"type": "per_contract", "commission": "3.5 CNY"}},
        }],
        "strategy_venue_bindings": [{"strategy_id": "A1", "venue_ids": ["CFFEX"]}],
        "data_source_mode": "list",
        "data_source": ["Local"],
        "freq_mode": "fixed",
        "freq_fixed": "MIN1",
        "start_time": "09:00",
        "end_time": "15:00",
        "time_precision": "exact",
        "timezone": "Asia/Shanghai",
        "order_type": "market",
        "account_currency": "CNY",
    })
    settings.pop("base_currency", None)
    settings.pop("initial_capital_major", None)
    from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
    configuration["analyses"]["backtest"]["execution"]["settings"][
        "instrument_execution_policy"
    ] = freeze_instrument_execution_policy(preset="basic").manifest()
    payload = encode({
        "plan_version": 2,
        "run_spec": {
            "analyses": ["backtest"],
            "retention_mode": "full",
            "output_requests": ["backtest_orders"],
            "configuration": configuration,
        },
        "execution": {
            "mode": "manual",
            "manager_id": "local-manager",
            "bundles": [],
        },
    })
    saved = client.put(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/configuration",
        json={
            "expected_revision": workspace["configuration"]["revision"],
            "payload": payload,
        },
    )
    assert saved.status_code == 200, saved.get_data(as_text=True)
    workspace["configuration"] = saved.get_json()["configuration"]

    prepared = research_jobs._prepare_local_research_run_request({
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
    }, owner="alice")

    run_spec = prepared["run_spec"]
    assert run_spec["output_requests"] == ["backtest_orders"]

    request = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
        "output_requests": [],
    }
    cleared = research_jobs._prepare_local_research_run_request(request, owner="alice")
    assert cleared["run_spec"]["output_requests"] == []
    execution = run_spec["configuration"]["analyses"]["backtest"]["execution"]
    from server.services.nautilus_bridge.version import (
        NAUTILUS_BACKTEST_CONTRACT_VERSION,
        NAUTILUS_BRIDGE_CONTRACT_VERSION,
    )
    assert run_spec["run_spec_version"] == 10
    assert execution["backend"] == "nautilus_trader"
    assert execution["contract_version"] == NAUTILUS_BACKTEST_CONTRACT_VERSION
    assert execution["nautilus_contract"]["contract_version"] == (
        NAUTILUS_BRIDGE_CONTRACT_VERSION
    )
    assert execution["nautilus_contract"]["blockers"] == []
    effective = execution["nautilus_contract"]["settings"]
    assert effective["initial_capital_major"] == "1000000"
    assert effective["base_currency"] == "CNY"
    assert effective["strategy_venue_bindings"][0]["venue_ids"] == ["CFFEX"]
    assert effective["venues"][0]["native_config"]["fee_model"] == {
        "type": "per_contract", "commission": "3.5 CNY",
    }
    assert {"initial_capital_major", "base_currency"}.isdisjoint(execution["settings"])

    monkeypatch.setattr(
        "server.modules.nautilus_workbench.execution_nodes.bind_prepared_execution",
        lambda _prepared, _selection: {"route_id": "local-route"},
    )
    monkeypatch.setattr(
        research_jobs,
        "_execution_plans_or_error",
        lambda _prepared, owner: ([{
            "kind": "backtest",
            "resolved": {"data_requirements": []},
        }], None),
    )
    submitted = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
        "output_requests": ["backtest_fills"],
    })
    assert submitted.status_code == 202, submitted.get_data(as_text=True)
    result = submitted.get_json()
    assert result["run"]["run_spec_version"] == 10
    assert result["run"]["run_spec"]["output_requests"] == ["backtest_fills"]
    assert result["jobs"][0]["kind"] == "backtest"
    from server.jobs.repository import JobRepository
    job = JobRepository().list(
        owner="alice", run_id=result["run_id"], limit=5,
    )[0]
    assert job.job_spec["run_spec"]["output_requests"] == ["backtest_fills"]
    assert "output_requests" not in job.job_spec
    assert result["jobs"][0]["output_requests"] == ["backtest_fills"]
    assert job.job_spec["run_spec"]["configuration"]["analyses"][
        "backtest"]["execution"]["nautilus_contract"]["contract_version"] == (
            NAUTILUS_BRIDGE_CONTRACT_VERSION
        )


def test_nautilus_runspec_freezes_compact_defaults_groups_and_sparse_contract_exceptions():
    from server.modules.shared.run_spec_resolution.freezing import (
        freeze_nautilus_execution_policy,
    )
    from server.services.nautilus_bridge.version import (
        NAUTILUS_BACKTEST_CONTRACT_VERSION,
    )

    configuration = {"payload": {
        "shared": {"product_selections": {
            "selection-a": {"selected_paths": ["rates"]},
            "selection-b": {"selected_paths": ["metals"]},
        }},
        "analyses": {"backtest": {
            "execution": {"backend": "nautilus_trader",
                "contract_version": NAUTILUS_BACKTEST_CONTRACT_VERSION,
                "settings": {
                    "engine_mode": "custom",
                    "generate_backtest_report": True,
                    "signal_freq": "20m",
                    "basepoint": "first",
                    "end_session_skip": True,
                    "end_session_gap": "2h",
                    "fee_mode": "per_contract",
                    "fee_per_contract": "2",
                    "fee_currency": "CNY",
                    "matching_model": "bar_volume_limited",
                    "liquidity_mode": "infinite",
                    "nt_capacity_policy": "bar_volume",
                    "nt_price_protection_points": 3,
                    "accounting_mode": "Custom",
                    "initial_capital_major": "1000000",
                    "base_currency": "CNY",
                    "daily_mark_to_market_enabled": "auto",
                    "cost_basis_method": "auto",
                    "instrument_execution_policy_overrides": {
                        "daily_settlement_instrument_overrides": {
                            "T2506.CFFEX": True,
                        },
                    },
                    "custom_product_fields": [
                        {"product": "TL2506.CFFEX", "field": "DailyMarkToMarketEnabled",
                         "value": False},
                        {"product": "T2506.CFFEX", "field": "CostBasisMethod",
                         "value": "HIFO"},
                        {"product": "T2506.CFFEX", "field": "LongMarginRatioByMoney",
                         "value": "0.03"},
                    ],
                }},
            "groups": [
                    {"id": "account-a", "name": "Rates",
                     "product_path_selection_id": "selection-a",
                 "execution_policy_overrides": {
                     "daily_settlement_enabled": False,
                     "position_cost_basis": "FIFO",
                 }},
                    {"id": "account-b", "name": "Metals",
                     "product_path_selection_id": "selection-b"},
            ],
                "venues": [
                    {"name": "CFFEX", "account_type": "MARGIN",
                     "starting_balances": ["700000 CNY"]},
                    {"name": "SHFE", "account_type": "MARGIN",
                     "starting_balances": ["300000 CNY"]},
                ],
                "strategy_venue_bindings": [
                    {"strategy_id": "account-a", "venue_ids": ["CFFEX"]},
                    {"strategy_id": "account-b", "venue_ids": ["SHFE"]},
                ],
        }},
    }}

    frozen = freeze_nautilus_execution_policy(configuration)
    backtest = frozen["payload"]["analyses"]["backtest"]
    settings = backtest["execution"]["settings"]
    policy = settings["instrument_execution_policy"]

    assert "venues" not in backtest
    assert "strategy_venue_bindings" not in backtest
    assert {"matching_model", "liquidity_mode", "nt_capacity_policy",
            "nt_price_protection_points"}.isdisjoint(settings)
    assert all(venue["native_config"]["liquidity_consumption"] is True
               and venue["native_config"]["price_protection_points"] == 3
               for venue in settings["venues"])
    refrozen = freeze_nautilus_execution_policy(frozen)
    assert refrozen["payload"]["analyses"]["backtest"]["execution"]["nautilus_contract"]["settings"] == (
        backtest["execution"]["nautilus_contract"]["settings"]
    )
    assert settings["product_scope_refs"] == ["selection-a", "selection-b"]
    assert "instrument_ids" not in settings
    assert "engine_mode" not in settings
    assert "generate_backtest_report" not in settings
    assert "nautilus_venue" not in settings
    assert {"signal_freq", "basepoint", "end_session_skip", "end_session_gap"}.isdisjoint(settings)
    assert settings["signal_schedule"] == {
        "frequency": "20m", "basepoint": "first", "daily_basepoint": None,
        "end_session_skip": True, "end_session_gap_ns": 7_200_000_000_000,
        "scope_anchor": "start",
    }
    assert settings["signal_schedule"] == backtest["execution"]["nautilus_contract"]["settings"]["signal_schedule"]
    assert {"fee_mode", "fee_per_contract", "fee_currency", "fee_schedule_ref"}.isdisjoint(settings)
    assert [venue["native_config"]["fee_model"] for venue in settings["venues"]] == [
        {"type": "per_contract", "commission": "2 CNY"},
        {"type": "per_contract", "commission": "2 CNY"},
    ]
    assert "accounting_mode" not in settings
    assert "daily_mark_to_market_enabled" not in settings
    assert "cost_basis_method" not in settings
    assert policy["settlement_rule_set_ref"] is None
    assert policy["daily_settlement"] == {
        "default": "eligible_products",
        "scope_overrides": {"selection-a": False},
        "instrument_overrides": {
            "TL2506.CFFEX": False, "T2506.CFFEX": True,
        },
        "eligible_products_use_official_close": True,
    }
    assert policy["position_cost_basis"] == {
        "default": "WEIGHTED_AVERAGE",
        "scope_overrides": {"selection-a": "FIFO"},
        "instrument_overrides": {"T2506.CFFEX": "HIFO"},
    }
    assert settings["custom_product_fields"] == [{
        "product": "T2506.CFFEX", "field": "LongMarginRatioByMoney", "value": "0.03",
    }]
