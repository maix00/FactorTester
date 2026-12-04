from __future__ import annotations

from types import SimpleNamespace

import pytest

from server.jobs.planning.research_execution import (
    build_execution_plan,
    verify_execution_plan,
)
from server.services.research_run_identity import NAUTILUS_RUN_SPEC_VERSION
from server.services.nautilus_bridge.version import (
    NAUTILUS_BACKTEST_CONTRACT_VERSION,
    NAUTILUS_BRIDGE_CONTRACT_VERSION,
)


def _run_spec():
    adapter = {
        "adapter_id": "local_cnfutures_contract_minute_parquet_v1",
        "frequency": "MIN1",
        "feed_kind": "bar",
        "clock_policy": "end_label_utc_ns_validated_from_exchange_wall_time",
    }
    return {
        "run_spec_version": NAUTILUS_RUN_SPEC_VERSION,
        "configuration": {
            "shared": {
                "factors": [{"ref": "factor:v2:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}],
                "product_selections": {
                    "scope:t": {
                        "paths": ["Product/Futures/CNFutures/_products/T.CFE"],
                        "resolution_sha256": "scope-resolution-sha256",
                    },
                },
            },
            "analyses": {
                "backtest": {
                    "groups": [{
                        "id": "strategy:t",
                        "product_path_selection_id": "scope:t",
                    }],
                    "factor_strategy_bindings": [{
                        "strategy_id": "strategy:t",
                        "binding_id": "binding:t",
                        "template_ref": "nautilus-factor-strategy:threshold",
                        "revision_ref": "nautilus-factor-strategy-revision:threshold:3",
                        "product_group_ref": "scope:t",
                        "factor_bindings": {
                            "signal": "factor:v2:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                        },
                    }],
                    "execution": {
                        "backend": "nautilus_trader",
                        "contract_version": NAUTILUS_BACKTEST_CONTRACT_VERSION,
                        "settings": {},
                        "nautilus_contract": {
                            "contract_version": NAUTILUS_BRIDGE_CONTRACT_VERSION,
                            "blockers": [],
                            "source_adapter": adapter,
                            "settings": {
                                "data_source_ref": "LocalCNFuturesContractMIN1",
                                "product_scope_refs": ["scope:t"],
                                "start_utc": "2025-04-01T01:00:00+00:00",
                                "end_utc": "2025-05-01T07:15:00+00:00",
                                "strategy_venue_bindings": [{
                                    "strategy_id": "strategy:t",
                                    "venue_ids": ["CFFEX"],
                                }],
                            },
                        },
                    },
                },
            },
        },
    }


def _install_compiler_mocks(monkeypatch):
    from server.services.nautilus_bridge import config, source_registry
    from server.services import factor_revisions

    adapter = SimpleNamespace(
        adapter_id="local_cnfutures_contract_minute_parquet_v1",
        frequency="MIN1",
        instrument_scope="physical_contract",
        clock_policy="end_label_utc_ns_validated_from_exchange_wall_time",
    )
    registry = SimpleNamespace(adapter_for=lambda **_: adapter)
    monkeypatch.setattr(source_registry, "from_server_sources", lambda: registry)
    monkeypatch.setattr(
        factor_revisions, "assert_run_spec_factor_revisions_resolvable",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(config, "compile_frozen_execution_plan", lambda *_args, **_kwargs:
                        SimpleNamespace(
                            start_utc="2025-04-01T01:00:00+00:00",
                            end_utc="2025-05-01T07:15:00+00:00",
                            manifest=lambda: {"timing": "next_bar_open"},
                        ))


def test_historical_fee_payload_is_verified_at_job_planning(monkeypatch):
    from server.services.nautilus_bridge import config
    from server.services.nautilus_bridge.historical_fees import native_fee_schedule_ref

    _install_compiler_mocks(monkeypatch)
    previous = config.compile_frozen_execution_plan
    observed = []

    def compile_plan(settings, **kwargs):
        observed.append(kwargs["adapter_capabilities"])
        return previous(settings, **kwargs)

    monkeypatch.setattr(config, "compile_frozen_execution_plan", compile_plan)
    run_spec = _run_spec()
    contract = run_spec["configuration"]["analyses"]["backtest"]["execution"]["nautilus_contract"]
    schedule = {"T2506.CFFEX": [[1, "10000", [["0", "3"], ["0", "5"], ["0", "7"]]]]}
    contract["settings"]["venues"] = [{
        "name": "CFFEX", "native_config": {"fee_model": {
            "type": "historical_schedule", "schedule_ref": native_fee_schedule_ref(schedule),
        }},
    }]
    contract["historical_fee_schedules"] = {"CFFEX": schedule}
    job = {"_owner": "alice", "run_spec": run_spec}
    plan = build_execution_plan("backtest", job)
    assert "historical_fee_schedule" in observed[-1]
    assert "historical_fee_schedules" not in plan["resolved"]
    assert "historical_fee_schedules" not in plan

    schedule["T2506.CFFEX"][0][0] = 2
    with pytest.raises(ValueError, match="differs from the frozen ref"):
        verify_execution_plan("backtest", {**job, "execution_plan": plan})


def test_backtest_plan_uses_only_immutable_nautilus_runspec(monkeypatch):
    _install_compiler_mocks(monkeypatch)
    run_spec = _run_spec()
    monkeypatch.setenv("TR_MAX_INPUT_BARS", "1500000")

    plan = build_execution_plan("backtest", {"_owner": "alice", "run_spec": run_spec})

    assert plan["kind"] == "nautilus_strategy_family"
    assert plan["max_input_bars"] == plan["resolved"]["max_input_bars"] == 1_500_000
    assert plan["strategy_families"][0]["strategy_id"] == "strategy:t"
    assert plan["strategy_families"][0]["factor_roles"]["signal"]["ref"] == run_spec[
        "configuration"
    ]["shared"]["factors"][0]["ref"]
    assert plan["resolved"]["run_spec_version"] == NAUTILUS_RUN_SPEC_VERSION
    assert plan["resolved"]["run_spec_sha256"]
    assert "continuous_adjustment_policy" not in plan["resolved"]
    assert plan["resolved"]["source_adapter"] == {
        "member_key": "LocalCNFuturesContractMIN1",
        "adapter_id": "local_cnfutures_contract_minute_parquet_v1",
        "frequency": "MIN1",
        "instrument_scope": "physical_contract",
        "clock_policy": "end_label_utc_ns_validated_from_exchange_wall_time",
    }
    assert plan["resolved"]["strategies"] == [{
        "strategy_id": "strategy:t",
        "product_scope_ref": "scope:t",
        "venue_ids": ["CFFEX"],
    }]
    assert plan["resolved"]["factor_refs"] == ["factor:v2:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]
    assert plan["resolved"]["data_requirements"] == [{
        "product_scope_ref": "scope:t",
        "resolution_sha256": "scope-resolution-sha256",
        "path_count": 1,
        "source_member": "LocalCNFuturesContractMIN1",
        "adapter_id": "local_cnfutures_contract_minute_parquet_v1",
        "frequency": "MIN1",
        "start_utc": "2025-04-01T01:00:00+00:00",
        "end_utc": "2025-05-01T07:15:00+00:00",
    }]

    payload = {"_owner": "alice", "run_spec": run_spec, "execution_plan": plan}
    verify_execution_plan("backtest", payload)
    run_spec["configuration"]["shared"]["product_selections"]["scope:t"]["paths"].append(
        "Product/Futures/CNFutures/_products/TL.CFE",
    )
    with pytest.raises(RuntimeError, match="changed after planning"):
        verify_execution_plan("backtest", payload)


def test_native_bar_volume_reaches_run_creation_and_job_planning(tmp_path, monkeypatch):
    import settings
    from server.services import research_runs
    from server.services.nautilus_bridge import config
    from tests.server.test_nautilus_bridge_config import _minimal_frozen

    compiler = config.compile_frozen_execution_plan
    _install_compiler_mocks(monkeypatch)
    monkeypatch.setattr(config, "compile_frozen_execution_plan", compiler)
    monkeypatch.setattr(settings, "CACHE_DB_PATH", tmp_path / "research-runs.sqlite")

    run_spec = _run_spec()
    run_spec["analyses"] = ["backtest"]
    execution = run_spec["configuration"]["analyses"]["backtest"]["execution"]
    frozen = _minimal_frozen(
        data_source_ref="LocalCNFuturesContractMIN1",
        product_scope_refs=["scope:t"],
        instrument_execution_policy=config.freeze_instrument_execution_policy(preset="basic").manifest(),
        strategy_venue_bindings=[{
            "strategy_id": "strategy:t", "venue_ids": ["CFFEX"],
            "product_scope_refs": ["scope:t"],
        }],
    )
    frozen["venues"][0]["native_config"]["liquidity_consumption"] = True
    execution["settings"]["product_scope_refs"] = ["scope:t"]
    execution["nautilus_contract"]["settings"] = frozen

    research_runs.create_run(
        owner="alice", workspace_id="workspace", configuration_id="configuration",
        configuration_revision=1, run_spec=run_spec,
    )
    plan = build_execution_plan("backtest", {"_owner": "alice", "run_spec": run_spec})
    assert plan["resolved"]["execution"]["capacity"]["capacity_kind"] == "bar_volume"
    assert plan["resolved"]["execution"]["venues"][0]["native_config"]["liquidity_consumption"] is True


def test_backtest_plan_does_not_emit_an_inert_plan_for_an_unbound_strategy(monkeypatch):
    _install_compiler_mocks(monkeypatch)
    run_spec = _run_spec()
    del run_spec["configuration"]["analyses"]["backtest"]["factor_strategy_bindings"]

    with pytest.raises(ValueError, match="strategy bindings do not match.*missing:.*strategy:t"):
        build_execution_plan("backtest", {"run_spec": run_spec})


def test_cli_strategy_plan_uses_only_the_frozen_plan_and_factor_role(monkeypatch):
    _install_compiler_mocks(monkeypatch)
    run_spec = _run_spec()
    backtest = run_spec["configuration"]["analyses"]["backtest"]
    del backtest["factor_strategy_bindings"]
    signal = run_spec["configuration"]["shared"]["factors"][0]["ref"]
    frozen = {
        "strategy_id": "strategy:t", "strategy_kind": "threshold",
        "parameters": {"entry_threshold": 0.6},
        "requirements": {"factor_bindings": {"signal": signal}},
    }
    outside = {**frozen, "parameters": {"entry_threshold": 0.9}}
    payload = {"run_spec": run_spec, "strategy_specs": [outside], "strategy_plan": [outside]}
    with pytest.raises(ValueError, match="strategy bindings do not match"):
        build_execution_plan("backtest", payload)

    run_spec["strategy_plan"] = [frozen]
    plan = build_execution_plan("backtest", payload)
    strategy, = plan["strategy_families"]
    assert strategy["parameters"]["entry_threshold"] == 0.6
    assert strategy["factor_roles"]["signal"]["ref"] == signal
    verify_execution_plan("backtest", {**payload, "execution_plan": plan})


@pytest.mark.parametrize("run_spec", [None, {
    "run_spec_version": 4,
    "configuration": {"shared": {"factors": []}},
}])
def test_backtest_plan_rejects_retired_or_missing_runspec(run_spec):
    with pytest.raises(ValueError, match="frozen NautilusTrader RunSpec|read-only"):
        build_execution_plan("backtest", {"run_spec": run_spec})


def test_backtest_plan_rejects_scope_that_was_not_frozen(monkeypatch):
    _install_compiler_mocks(monkeypatch)
    run_spec = _run_spec()
    run_spec["configuration"]["shared"]["product_selections"] = {}

    with pytest.raises(ValueError, match="product scope is not frozen"):
        build_execution_plan("backtest", {"run_spec": run_spec})


def test_backtest_plan_rejects_source_adapter_drift(monkeypatch):
    _install_compiler_mocks(monkeypatch)
    run_spec = _run_spec()
    run_spec["configuration"]["analyses"]["backtest"]["execution"][
        "nautilus_contract"]["source_adapter"]["adapter_id"] = "other-adapter"

    with pytest.raises(ValueError, match="differs from the registered adapter"):
        build_execution_plan("backtest", {"run_spec": run_spec})


def test_backtest_plan_fails_closed_on_frozen_execution_blockers(monkeypatch):
    _install_compiler_mocks(monkeypatch)
    run_spec = _run_spec()
    run_spec["configuration"]["analyses"]["backtest"]["execution"][
        "nautilus_contract"]["blockers"] = [{"reason": "official settlement rules missing"}]

    with pytest.raises(ValueError, match="official settlement rules missing"):
        build_execution_plan("backtest", {"run_spec": run_spec})


def test_portable_plan_preserves_each_product_adapter(tmp_path, monkeypatch):
    from dataclasses import asdict, replace

    import pandas as pd

    from server.jobs.dispatch.node_service import ExecutionNodeService
    from server.jobs.repository.sqlite import JobRepository
    from tests.server.test_execution_data_binding import _offer, _requirement, _target

    _install_compiler_mocks(monkeypatch)
    run_spec = _run_spec()
    scope = run_spec["configuration"]["shared"]["product_selections"]["scope:t"]
    scope["paths"].append("Product/Futures/CNFutures/_products/TL.CFE")
    paths = scope["paths"]
    start = pd.Timestamp("2025-04-01T01:00:00Z").value
    end = pd.Timestamp("2025-05-01T07:15:00Z").value
    requirements = [asdict(replace(
        _requirement(), product_ref=path, start_ns=start, end_ns=end,
    )) for path in paths]
    run_spec["data_requirements"] = requirements
    offers = []
    for path, suffix in zip(paths, ("a", "b"), strict=True):
        offer = _offer(installation=f"install-{suffix}")
        offers.append(replace(
            offer, installation=replace(offer.installation, bundle_id=f"bundle-{suffix}"),
            member_id=f"minute-{suffix}", product_ref=path,
            coverage_start_ns=start, coverage_end_ns=end,
        ))
    target = asdict(_target())
    service = ExecutionNodeService(JobRepository(tmp_path / "manager.sqlite"), manager_id="manager-a")
    service.register("node-b", {
        "target": target, "service_port": 8000, "offers": [asdict(offer) for offer in offers],
        "runtime_adapters": {
            offer.source_ref: {
                "member_key": offer.member_id, "adapter_id": offer.member_id + "-adapter",
                "frequency": "MIN1", "instrument_scope": "physical_contract",
                "clock_policy": "end-label",
            } for offer in offers
        },
    })
    selections = {offer.product_ref: offer.source_ref for offer in offers}
    binding = service.bind(
        target=target, requirements=requirements, selections=selections, test_type="backtest",
    )
    payload = {"_owner": "alice", "run_spec": run_spec, "execution_binding": binding}
    plan = build_execution_plan("backtest", payload)
    assert plan["source_adapter"] == {"frequency": "MIN1"}
    assert plan["resolved"]["data_requirements"][0]["sources_by_product"] == selections
    assert {path: row["adapter_id"] for path, row in plan["resolved"]["source_adapters"].items()} == {
        paths[0]: "minute-a-adapter", paths[1]: "minute-b-adapter",
    }
    verify_execution_plan("backtest", {**payload, "execution_plan": plan})
    with pytest.raises(ValueError, match="does not cover a frozen product scope"):
        build_execution_plan("backtest", {
            **payload, "execution_binding": {**binding, "inputs": binding["inputs"][:1]},
        })

    scope["paths"] = paths[:1]
    run_spec["data_requirements"] = requirements[:1]
    single_binding = {**binding, "inputs": binding["inputs"][:1]}
    single = build_execution_plan("backtest", {**payload, "execution_binding": single_binding})
    assert single["source_adapter"] == single_binding["inputs"][0]["runtime_adapter"]
    assert single["resolved"]["data_requirements"][0]["source_member"] == "minute-a"
    assert "source_adapters" not in single["resolved"]


def test_mixed_native_strategy_plan_preserves_explicit_and_configured_strategies(monkeypatch):
    from server.services.factor_strategy_templates import (
        compile_factor_strategy_bindings,
        normalize_factor_template_plan,
    )

    _install_compiler_mocks(monkeypatch)
    run_spec = _run_spec()
    configuration = run_spec["configuration"]
    backtest = configuration["analyses"]["backtest"]
    backtest["groups"].append({"id": "cli", "product_scope_ref": "scope:t"})
    backtest["execution"]["nautilus_contract"]["settings"]["strategy_venue_bindings"].append({
        "strategy_id": "cli", "venue_ids": ["CFFEX"],
    })
    ref = configuration["shared"]["factors"][0]["ref"]
    native, = compile_factor_strategy_bindings(configuration)
    run_spec["strategy_plan"] = [
        normalize_factor_template_plan(native),
        {
            "strategy_id": "cli", "strategy_kind": "threshold",
            "parameters": {"entry_threshold": 0.6},
            "requirements": {"factor_bindings": {"signal": ref}},
        },
    ]

    job = {"run_spec": run_spec}
    plan = build_execution_plan("backtest", job)
    assert [row["strategy_id"] for row in plan["strategy_families"]] == ["strategy:t", "cli"]
    assert plan["strategy_families"][1]["parameters"]["entry_threshold"] == 0.6
    assert all(row["strategy_ids"] == ["cli", "strategy:t"] for row in plan["catalog_staging"])
    verify_execution_plan("backtest", {**job, "execution_plan": plan})

    run_spec["strategy_plan"][0]["parameters"]["entry_threshold"] = 4
    with pytest.raises(ValueError, match="conflicts with configured strategy: strategy:t"):
        build_execution_plan("backtest", job)
