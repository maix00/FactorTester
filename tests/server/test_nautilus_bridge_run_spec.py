"""The frozen RunSpec follows Nautilus Venue account semantics."""

from __future__ import annotations

import pytest
from types import SimpleNamespace

from server.services.nautilus_bridge.config import (
    UnsupportedExecutionConfig,
    compile_frozen_execution_plan,
    freeze_instrument_execution_policy,
)
from server.services.nautilus_bridge.run_spec import (
    _authoring_setting_disposition,
    freeze_execution_contract,
)
from server.services.nautilus_bridge.native_configuration import native_configuration_schema
from server.services.nautilus_bridge.version import NAUTILUS_BRIDGE_CONTRACT_VERSION
from server.services.nautilus_bridge.venues import (
    UnsupportedVenuePlan,
    freeze_native_venues,
)


def _settings(**overrides) -> dict:
    return {
        "data_source_mode": "list", "data_source": ["Local"],
        "freq_mode": "fixed", "freq_fixed": "MIN1",
        "start_date": "2025-04-01", "start_time": "09:00",
        "end_date": "2025-04-02", "end_time": "15:00",
        "time_precision": "exact", "timezone": "Asia/Shanghai",
        "order_type": "market", "matching_model": "auto",
        "liquidity_mode": "infinite", "fee_mode": "zero",
        "slippage_mode": "none", "initial_capital_major": "1000000",
        "base_currency": "CNY", **overrides,
    }


def _backtest(*, venues=None, routes=None, groups=None) -> dict:
    return {
        "groups": groups if groups is not None else [{
            "id": "strategy:a", "name": "A",
            "product_path_selection_id": "scope:a",
        }],
        "venues": venues if venues is not None else [{
            "name": "CFFEX", "account_type": "MARGIN", "oms_type": "NETTING",
            "starting_balance": "1000000", "currency": "CNY",
        }],
        "strategy_venue_bindings": routes if routes is not None else [{
            "strategy_id": "strategy:a", "venue_ids": ["CFFEX"],
        }],
    }


def _compile(
    settings=None, backtest=None, instrument_execution_policy=None, *, report_requested=False,
) -> dict:
    settings = settings or _settings()
    backtest = backtest or _backtest()
    venue_plan = freeze_native_venues(backtest, settings)
    return freeze_execution_contract(
        settings, product_scope_refs=["scope:a"], native_venue_plan=venue_plan,
        report_requested=report_requested,
        instrument_execution_policy=instrument_execution_policy or freeze_instrument_execution_policy(
            preset="basic",
        ).manifest(),
    )


def _execution_settings(contract: dict) -> dict:
    return contract["settings"]


@pytest.mark.parametrize("anchor", ["start", "end"])
def test_native_signal_schedule_keeps_explicit_intraday_anchor(anchor):
    schedule = {"frequency": "20m", "basepoint": "last", "scope_anchor": anchor}
    contract = _compile(_settings(signal_schedule=schedule))

    assert contract["blockers"] == []
    assert contract["settings"]["signal_schedule"] == {
        **schedule, "daily_basepoint": None, "end_session_skip": False,
    }
    plan = compile_frozen_execution_plan(
        contract["settings"], feed_kind="bar",
        adapter_capabilities=frozenset({"native_bar_open_market_orders"}),
    )
    assert plan.signal_schedule.scope_anchor == anchor


def test_invalid_native_signal_schedule_anchor_is_reported():
    contract = _compile(_settings(signal_schedule={"frequency": "20m", "scope_anchor": "invalid"}))

    assert any("signal_schedule.scope_anchor" in item["reason"] for item in contract["blockers"])
    assert "signal_schedule" not in contract["settings"]


def test_evaluation_split_is_optional_report_metadata_separate_from_execution():
    baseline = _compile()
    contract = _compile(_settings(evaluation_split="2025-04-01"), report_requested=True)

    assert baseline["report_analysis"] == {"selection": "explicit"}
    assert not contract["blockers"]
    assert contract["report_analysis"] == {"selection": "explicit", "evaluation_split_date": "2025-04-01"}
    assert contract["settings"] == baseline["settings"]


@pytest.mark.parametrize("split", ["2025-04-02", "2025-03-31", "20250401"])
def test_invalid_evaluation_split_blocks_the_run(split):
    contract = _compile(_settings(evaluation_split=split), report_requested=True)

    assert contract["report_analysis"] == {"selection": "explicit"}
    assert [row["path"] for row in contract["blockers"]] == ["evaluation_split"]


def test_unselected_report_ignores_a_retained_split_date():
    contract = _compile(_settings(evaluation_split="2025-03-31"))
    assert contract["report_analysis"] == {"selection": "explicit"}
    assert not contract["blockers"]


def test_run_spec_freezes_one_native_account_per_venue_and_one_engine():
    contract = _compile()
    assert contract["contract_version"] == NAUTILUS_BRIDGE_CONTRACT_VERSION
    assert contract["blockers"] == []
    settings = _execution_settings(contract)
    assert settings["factor_mode"] == "precomputed"
    assert "allow_bundle_adjusted_data" not in settings
    assert "adjustment_data_mode" not in settings
    venue = settings["venues"][0]
    assert {key: venue[key] for key in (
        "name", "account_type", "oms_type", "starting_balances", "base_currency",
    )} == {
        "name": "CFFEX", "account_type": "MARGIN", "oms_type": "NETTING",
        "starting_balances": ["1000000 CNY"], "base_currency": "CNY",
    }
    assert venue["native_config"]["fee_model"] == {"type": "zero"}
    assert venue["native_config"]["book_type"] == "L1_MBP"
    assert settings["account_model"] == "one_account_per_venue"
    assert settings["execution_model"] == "one_backtest_engine_per_run"
    assert settings["shared_market_data"] is True
    assert settings["strategy_venue_bindings"] == [{
        "strategy_id": "strategy:a", "venue_ids": ["CFFEX"],
        "product_scope_refs": ["scope:a"],
    }]
    plan = compile_frozen_execution_plan(
        settings, feed_kind="bar",
        adapter_capabilities=frozenset({"native_bar_open_market_orders"}),
    )
    assert plan.manifest()["venues"] == settings["venues"]
    assert plan.manifest()["account_model"] == "one_account_per_venue"
    assert "account_hierarchy" not in plan.manifest()


def test_legacy_draft_freezes_the_same_plan_as_explicit_venue_settings():
    weights = [4000, 2000, 2000, 2000]
    draft = _settings(
        nt_capacity_policy="bar_volume",
        nt_price_protection_points=3,
        nautilus_venue={"bar_volume_weights_bps": weights, "bar_volume_remainder_to": "open"},
        fee_mode="per_contract", fee_per_contract="3.5", fee_currency="CNY",
    )
    explicit = _backtest()
    explicit["venues"][0]["native_config"] = {
        "liquidity_consumption": True,
        "price_protection_points": 3,
        "bar_volume_weights_bps": weights,
        "bar_volume_remainder_to": "open",
        "fee_model": {"type": "per_contract", "commission": "3.5 CNY"},
    }
    migrated = _compile(draft)
    configured = _compile(_settings(), explicit)

    assert not migrated["blockers"]
    assert not configured["blockers"]
    assert migrated["settings"] == configured["settings"]
    plan = compile_frozen_execution_plan(
        migrated["settings"], feed_kind="bar",
        adapter_capabilities=frozenset({
            "native_bar_open_market_orders", "native_bar_volume_consumption",
        }),
    )
    assert plan.capacity.kind == "bar_volume"
    assert plan.venues[0]["native_config"]["fee_model"] == {
        "type": "per_contract", "commission": "3.5 CNY",
    }


def test_historical_fee_schedules_freeze_exact_decimal_bytes_and_reject_tampering():
    import json
    from server.services.nautilus_bridge.historical_fees import native_fee_schedule_ref

    rules = {"T2506.CFFEX": [[1, "10000", [["0.0000123", "0"], ["0", "1"], ["0", "3"]]]]}
    backtest = _backtest()
    backtest["venues"][0]["native_config"] = {"fee_model": {
        "type": "historical_schedule", "schedule_ref": native_fee_schedule_ref(rules),
    }}
    schedules = {"CFFEX": rules}
    contract = _compile(_settings(historical_fee_schedules=schedules), backtest)
    assert contract["blockers"] == []
    assert json.loads(json.dumps(contract["historical_fee_schedules"])) == schedules
    assert "historical_fee_schedules" not in contract["settings"]

    rules["T2506.CFFEX"][0][2][0][1] = "2"
    rejected = _compile(_settings(historical_fee_schedules=schedules), backtest)
    assert rejected["blockers"] == [{
        "path": "historical_fee_schedules",
        "reason": "CFFEX fee schedule differs from the frozen ref",
    }]


def test_historical_margin_schedule_is_frozen_as_exact_contract_rows():
    import json

    margins = {"T2506.CFFEX": [[10, "0.02", "0.015"], [20, "0.04", "0.03"]]}
    contract = _compile(_settings(historical_margin_schedules=margins))
    assert contract["blockers"] == []
    assert json.loads(json.dumps(contract["historical_margin_schedules"])) == margins
    assert "historical_margin_schedules" not in contract["settings"]
    bad = {"T2506.CFFEX": list(reversed(margins["T2506.CFFEX"]))}
    assert _compile(_settings(historical_margin_schedules=bad))["blockers"] == [{
        "path": "historical_margin_schedules",
        "reason": "T2506.CFFEX: margin changes must be strictly time ordered",
    }]


@pytest.mark.parametrize("invalid", ["1e-29", "79228162514264337593543950336", "Infinity"])
def test_historical_margin_rejects_values_the_native_decimal_cannot_preserve(invalid):
    margins = {"T2506.CFFEX": [[10, "0.02", invalid]]}
    assert _compile(_settings(historical_margin_schedules=margins))["blockers"] == [{
        "path": "historical_margin_schedules",
        "reason": "margin schedule ratios must be exact nonnegative native decimals",
    }]


def test_historical_margin_authoring_preserves_nanoseconds_beyond_json_number_precision():
    at = 1_735_000_000_000_000_001
    margins = {"T2506.CFFEX": [[str(at), "0.03", "0.02"]]}
    contract = _compile(_settings(historical_margin_schedules=margins))
    assert contract["blockers"] == []
    assert contract["historical_margin_schedules"] == {"T2506.CFFEX": [(at, "0.03", "0.02")]}


def test_missing_inline_fee_table_requires_a_content_ref_and_portable_binding():
    from server.services.nautilus_bridge.historical_fees import fee_schedules_for_venues

    venue = {"name": "CFFEX", "native_config": {"fee_model": {
        "type": "historical_schedule", "schedule_ref": "fee-schedule:sha256:" + "a" * 64,
    }}}
    assert fee_schedules_for_venues([venue], None, allow_bound_source=True) == {}
    with pytest.raises(ValueError, match="content ref on a bound execution node"):
        fee_schedules_for_venues([venue], None)
    venue["native_config"]["fee_model"]["schedule_ref"] = "latest"
    with pytest.raises(ValueError, match="content ref on a bound execution node"):
        fee_schedules_for_venues([venue], None, allow_bound_source=True)


def test_authoring_freezes_native_fee_models_before_compiling_execution():
    backtest = _backtest()
    backtest["venues"][0]["native_config"] = {"fee_model": {"type": "inherit"}}
    settings = _settings(fee_mode="historical_schedule", fee_schedule_ref="schedule:v1:example")
    venues = freeze_native_venues(backtest, settings)
    assert venues["venues"][0]["native_config"]["fee_model"] == {
        "type": "historical_schedule", "schedule_ref": "schedule:v1:example",
    }
    backtest["venues"][0]["native_config"]["fee_model"] = {
        "type": "per_contract", "commission": "2 CNY",
    }
    venues = freeze_native_venues(backtest, settings)
    assert venues["venues"][0]["native_config"]["fee_model"] == {
        "type": "per_contract", "commission": "2 CNY",
    }
    assert _compile(settings, backtest)["blockers"] == []


def test_factor_timing_run_spec_does_not_freeze_adjustment_source_policy():
    for mode in ("precomputed", "incremental"):
        contract = _compile(_settings(factor_mode=mode))
        assert contract["settings"]["factor_mode"] == mode
        assert "allow_bundle_adjusted_data" not in contract["settings"]
        assert "adjustment_data_mode" not in contract["settings"]


def test_run_spec_does_not_silently_map_retired_auto_factor_mode():
    contract = _compile(_settings(factor_mode="auto"))

    assert contract["settings"]["factor_mode"] == "precomputed"
    assert contract["blockers"] == [{
        "path": "factor_mode",
        "reason": "factor_mode must be 'precomputed' or 'incremental'",
    }]


def test_run_spec_projects_native_venue_schema_values_and_adapter_statuses():
    contract = _compile()
    rows = {item["path"]: item for item in contract["fields"]}
    schema = native_configuration_schema()
    venue = _execution_settings(contract)["venues"][0]
    for descriptor in schema["fields"]:
        path = f"venues.CFFEX.native_config.{descriptor['path']}"
        active = all(
            (venue["native_config"].get(condition) in (
                expected if isinstance(expected, list) else [expected]
            ))
            for condition, expected in descriptor.get("visible_if", {}).items()
        )
        if not active:
            assert rows[path]["value"] is None
            continue
        assert rows[path]["value"] is not None or descriptor.get("nullable") is True
        assert rows[path]["status"] == descriptor["status"]
    assert rows["venues.CFFEX.native_config.fee_model.type"]["status"] == "ft_adapter"
    assert venue["native_config"]["fee_model"] == {"type": "zero"}


def test_run_spec_exposes_timing_dmtm_and_position_cost_basis_branches():
    basic = _compile()
    basic_rows = {item["path"]: item for item in basic["fields"]}
    assert basic_rows["execution_timing"]["value"] == "next_bar_open"
    assert basic_rows["execution_timing"]["status"] == "ft_adapter"
    assert basic_rows["instrument_execution_policy.daily_settlement"]["status"] == "not_applicable"
    assert basic_rows[
        "instrument_execution_policy.position_cost_basis.default"
    ]["value"] == "WEIGHTED_AVERAGE"
    assert basic_rows[
        "instrument_execution_policy.position_cost_basis.default"
    ]["status"] == "nt_native"
    assert basic_rows[
        "instrument_execution_policy.position_cost_basis.scope_overrides/instrument_overrides"
    ]["status"] == "nt_native"

    auto_policy = freeze_instrument_execution_policy(preset="auto").manifest()
    automatic = _compile(instrument_execution_policy=auto_policy)
    automatic_rows = {item["path"]: item for item in automatic["fields"]}
    dmtm = automatic_rows["instrument_execution_policy.daily_settlement"]
    assert dmtm["value"]["default"] == "eligible_products"
    assert dmtm["status"] == "unsupported"
    assert any(
        item["path"] == "instrument_execution_policy.daily_settlement"
        for item in automatic["blockers"]
    )


def test_run_spec_freezes_physical_contract_day1_source_adapter():
    contract = _compile(_settings(freq_fixed="DAY1", data_source=["Local"]))
    assert contract["blockers"] == []
    assert contract["settings"]["data_source_ref"] == "LocalCNFuturesContractDAY1"
    assert contract["source_adapter"] == {
        "adapter_id": "local_cnfutures_contract_daily_term_structure_v1",
        "frequency": "DAY1", "feed_kind": "bar",
        "bar_time_semantics": "trading_day_label",
        "clock_policy": "frozen_exchange_session_close_for_trading_day_label",
        "timezone": "Asia/Shanghai",
        "supported_book_types": ["L1_MBP"],
    }
    plan = compile_frozen_execution_plan(
        contract["settings"], feed_kind="bar",
        adapter_capabilities=frozenset({"native_bar_open_market_orders"}),
    )
    assert plan.data_source_ref == "LocalCNFuturesContractDAY1"


def test_run_spec_rejects_source_frequency_pairing_from_different_adapters():
    contract = _compile(_settings(freq_fixed="DAY1", data_source=["LocalCNFuturesContractMIN1"]))
    assert any(row["path"] == "data_source" for row in contract["blockers"])


def test_run_spec_resolves_an_adapter_declared_by_a_different_source(monkeypatch):
    from server.services.nautilus_bridge import run_spec as run_spec_module
    from server.services.nautilus_bridge.source_registry import NautilusSourceRegistry
    from tools.data.source_catalog import (
        DataSourceMember,
        DataSourceMode,
    )

    from traderesearch_data.nautilus import NautilusAdapterContract

    adapter = NautilusAdapterContract(
        member_key="ExampleRatesContractMIN15",
        adapter_id="example_rates_contract_minute_parquet_v1",
        frequency="MIN15", sampling_mode="bar", data_kind="ohlcv_bar",
        market_depth="not_applicable", delivery_mode="historical_snapshot",
        timezone="UTC", layout="example_parquet", naming_scheme="example_uid_v1",
        required_time_columns=(("time", "MIN15"),),
        required_data_columns=(("open", "OPEN"), ("close", "CLOSE")),
        clock_policy="unix_seconds_interval_end", product_scope="physical_contract_only",
        instrument_scope="physical_contract", bar_time_semantics="interval_end",
        raw_timestamp_unit="s", supported_book_types=("L1_MBP",),
    )
    member = DataSourceMember(
        key=adapter.member_key, label="Example rates 15m",
        supports=lambda _product: True, available=lambda _product: True,
        mode=DataSourceMode(
            key="historical_min15", title_zh="历史15分钟K线",
            sampling_mode="bar", frequency="MIN15", data_kind="ohlcv_bar",
            market_depth="not_applicable", delivery_mode="historical_snapshot",
        ),
        timezone="UTC", time_columns={"time": "MIN15"},
        data_columns={"open": "OPEN", "close": "CLOSE"},
        execution_provider=SimpleNamespace(contract_data_layout="example_parquet"),
        naming_scheme="example_uid_v1", instrument_scope="physical_contract",
        bar_time_semantics="interval_end", raw_timestamp_unit="s",
        nautilus_adapter=adapter,
    )
    registry = NautilusSourceRegistry((SimpleNamespace(key="ExampleRates", members=(member,)),))
    monkeypatch.setattr(run_spec_module, "from_server_sources", lambda: registry)

    contract = _compile(_settings(
        data_source=["ExampleRates"], freq_fixed="MIN15", timezone="UTC",
    ))

    assert not [row for row in contract["blockers"] if row["path"] == "data_source"]
    assert contract["settings"]["data_source_ref"] == "ExampleRatesContractMIN15"
    assert contract["source_adapter"]["adapter_id"] == adapter.adapter_id


def test_bar_source_rejects_venue_book_type_without_source_depth():
    contract = _compile(_settings(), backtest=_backtest(venues=[{
        "name": "CFFEX", "account_type": "MARGIN", "oms_type": "NETTING",
        "starting_balance": "1000000", "currency": "CNY",
        "native_config": {"book_type": "L2_MBP"},
    }]))
    assert any(
        row["path"] == "venues.CFFEX.native_config.book_type"
        and "未声明支持 Nautilus BookType L2_MBP" in row["reason"]
        for row in contract["blockers"]
    )


def test_multiple_strategies_can_share_one_venue_and_account():
    backtest = _backtest(groups=[
        {"id": "strategy:a", "product_path_selection_id": "scope:a"},
        {"id": "strategy:b", "product_path_selection_id": "scope:b"},
    ], routes=[
        {"strategy_id": "strategy:a", "venue_ids": ["CFFEX"]},
        {"strategy_id": "strategy:b", "venue_ids": ["cFfEx"]},
    ])
    contract = _compile(backtest=backtest)
    assert contract["blockers"] == []
    assert len(contract["settings"]["venues"]) == 1
    assert [row["strategy_id"] for row in contract["settings"]["strategy_venue_bindings"]] == [
        "strategy:a", "strategy:b",
    ]


def test_strategy_can_route_to_multiple_venues_with_explicit_balances():
    backtest = _backtest(
        venues=[
            {"name": "CFFEX", "account_type": "MARGIN", "oms_type": "NETTING",
             "starting_balance": "600000", "currency": "CNY"},
            {"name": "SHFE", "account_type": "MARGIN", "oms_type": "NETTING",
             "starting_balance": "400000", "currency": "CNY"},
        ],
        routes=[{"strategy_id": "strategy:a", "venue_ids": ["CFFEX", "SHFE"]}],
    )
    contract = _compile(backtest=backtest)
    assert contract["blockers"] == []
    assert [row["name"] for row in contract["settings"]["venues"]] == ["CFFEX", "SHFE"]
    plan = compile_frozen_execution_plan(
        contract["settings"], feed_kind="bar",
        adapter_capabilities=frozenset({"native_bar_open_market_orders"}),
    )
    assert sum(
        float(item.split()[0])
        for venue in plan.venues for item in venue["starting_balances"]
    ) == 1_000_000


def test_run_spec_never_copies_total_capital_to_each_venue_or_implicitly_transfers():
    backtest = _backtest(
        venues=[
            {"name": "CFFEX", "account_type": "MARGIN", "oms_type": "NETTING",
             "starting_balance": "600000", "currency": "CNY"},
            {"name": "SHFE", "account_type": "MARGIN", "oms_type": "NETTING",
             "starting_balance": "400000", "currency": "CNY"},
        ],
        routes=[{"strategy_id": "strategy:a", "venue_ids": ["CFFEX", "SHFE"]}],
    )
    frozen = freeze_native_venues(backtest, _settings())
    assert [item["starting_balances"] for item in frozen["venues"]] == [
        ["600000 CNY"], ["400000 CNY"],
    ]
    assert "transfer_policy" not in frozen


def test_native_venue_balances_supply_capital_without_legacy_global_fields():
    backtest = _backtest(
        venues=[
            {"name": "CFFEX", "starting_balances": ["600000.25 CNY"]},
            {"name": "SHFE", "starting_balances": ["399999.75 CNY"]},
        ],
        routes=[{"strategy_id": "strategy:a", "venue_ids": ["CFFEX", "SHFE"]}],
    )
    settings = _settings()
    del settings["initial_capital_major"], settings["base_currency"]
    contract = _compile(settings, backtest)
    assert not contract["blockers"]
    assert contract["settings"]["initial_capital_major"] == "1000000.00"
    assert contract["settings"]["base_currency"] == "CNY"
    for row in contract["settings"]["venues"]:
        assert row["base_currency"] == "CNY"

    backtest["venues"][1]["starting_balances"] = ["399999.75 USD"]
    with pytest.raises(UnsupportedVenuePlan, match="must use the RunSpec base_currency"):
        freeze_native_venues(backtest, settings)


def test_venue_plan_rejects_balance_mismatch_and_unconfigured_routes():
    backtest = _backtest(venues=[{
        "name": "CFFEX", "starting_balance": "900000", "currency": "CNY",
    }])
    with pytest.raises(UnsupportedVenuePlan, match="sum to initial_capital_major"):
        freeze_native_venues(backtest, _settings())
    with pytest.raises(UnsupportedVenuePlan, match="unconfigured Venue"):
        freeze_native_venues(
            _backtest(routes=[{"strategy_id": "strategy:a", "venue_ids": ["SHFE"]}]),
            _settings(),
        )


def test_venue_plan_rejects_orphan_strategy_or_unused_venue():
    with pytest.raises(UnsupportedVenuePlan, match="bind every strategy"):
        freeze_native_venues(_backtest(routes=[]), _settings())
    backtest = _backtest(venues=[
        {"name": "CFFEX", "starting_balance": "500000", "currency": "CNY"},
        {"name": "SHFE", "starting_balance": "500000", "currency": "CNY"},
    ])
    with pytest.raises(UnsupportedVenuePlan, match="every configured Venue must be bound"):
        freeze_native_venues(backtest, _settings())


def test_compiler_rejects_legacy_subaccount_tree_as_unknown_settings():
    contract = _compile(_settings(account_hierarchy={"nodes": []}))
    assert any(item["path"] == "account_hierarchy" for item in contract["blockers"])


def test_run_spec_projection_does_not_guess_auto_source_or_auto_frequency():
    contract = _compile(_settings(data_source_mode="auto"))
    assert any(item["path"] == "data_source" for item in contract["blockers"])

    contract = _compile(_settings(freq_mode="auto"))
    assert any(item["path"] == "data_source" for item in contract["blockers"])


def test_run_spec_maps_legacy_bar_volume_and_reports_fee_slippage_gaps():
    contract = _compile(_settings(
        fee_mode="auto", slippage_mode="fixed_bps", slippage_bps=5,
        matching_model="bar_volume_limited",
    ))
    paths = {item["path"] for item in contract["blockers"]}
    assert {"venues.native_config.fee_model", "slippage_mode"} <= paths
    assert "matching_model/liquidity_mode" not in paths
    assert contract["settings"]["venues"][0]["native_config"]["liquidity_consumption"] is True
    capacity_field = next(
        item for item in contract["fields"]
        if item["path"] == "matching_model/liquidity_mode"
    )
    assert capacity_field["status"] == "mapped"


def test_native_venue_capacity_requires_no_saved_global_options():
    backtest = _backtest()
    backtest["venues"][0]["native_config"] = {
        "liquidity_consumption": True, "fee_model": {"type": "zero"},
    }
    settings = _settings()
    del settings["matching_model"], settings["liquidity_mode"]

    contract = _compile(settings, backtest)

    assert contract["blockers"] == []
    assert contract["settings"]["venues"][0]["native_config"]["liquidity_consumption"] is True
    assert "matching_model/liquidity_mode" not in {item["path"] for item in contract["fields"]}


def test_legacy_bar_volume_limited_compiles_to_native_consumption():
    contract = _compile(_settings(matching_model="bar_volume_limited"))
    plan = compile_frozen_execution_plan(
        contract["settings"], feed_kind="bar",
        adapter_capabilities=frozenset({
            "native_bar_open_market_orders", "native_bar_volume_consumption",
        }),
    )
    assert plan.capacity.kind == "bar_volume"


def test_legacy_volume_participation_maps_to_every_native_venue():
    settings = _settings(liquidity_mode="volume_participation", participation_rate=0.25)
    backtest = _backtest(
        venues=[
            {"name": "CFFEX", "account_type": "MARGIN", "oms_type": "NETTING",
             "starting_balance": "600000", "currency": "CNY"},
            {"name": "SHFE", "account_type": "MARGIN", "oms_type": "NETTING",
             "starting_balance": "400000", "currency": "CNY"},
        ],
        routes=[{"strategy_id": "strategy:a", "venue_ids": ["CFFEX", "SHFE"]}],
    )

    contract = _compile(settings, backtest)
    assert contract["blockers"] == []
    venues = contract["settings"]["venues"]
    assert [
        (venue["native_config"]["fill_model"]["type"],
         venue["native_config"]["fill_model"]["participation_rate"])
        for venue in venues
    ] == [("volume_participation", 0.25), ("volume_participation", 0.25)]
    statuses = {item["path"]: item["status"] for item in contract["fields"]}
    assert statuses["matching_model/liquidity_mode"] == "mapped"
    assert statuses["participation_rate"] == "mapped"

    plan = compile_frozen_execution_plan(
        contract["settings"], feed_kind="bar",
        adapter_capabilities=frozenset({"native_bar_open_market_orders"}),
    )
    assert plan.capacity.kind == "volume_participation"
    assert {item["capacity_kind"] for item in plan.venue_capacity} == {"volume_participation"}


@pytest.mark.parametrize("conflict", [
    {"matching_model": "bar_volume_limited"},
    {"nt_capacity_policy": "bar_volume"},
])
def test_legacy_volume_participation_conflicts_remain_blocked(conflict):
    contract = _compile(_settings(
        liquidity_mode="volume_participation", participation_rate=0.25, **conflict,
    ))
    assert any(
        item["path"] == "matching_model/liquidity_mode"
        for item in contract["blockers"]
    )


@pytest.mark.parametrize("rate", [0, 1.1, True, "invalid"])
def test_invalid_legacy_volume_participation_rate_blocks_freezing(rate):
    contract = _compile(_settings(
        liquidity_mode="volume_participation", participation_rate=rate,
    ))
    assert any(
        item["path"] == "matching_model/liquidity_mode"
        for item in contract["blockers"]
    )


@pytest.mark.parametrize("model", ["default", "best_price"])
def test_legacy_volume_participation_does_not_override_explicit_fill_model(model):
    backtest = _backtest(venues=[{
        "name": "CFFEX", "account_type": "MARGIN", "oms_type": "NETTING",
        "starting_balance": "1000000", "currency": "CNY",
        "native_config": {"fill_model": {"type": model}},
    }])
    contract = _compile(
        _settings(liquidity_mode="volume_participation", participation_rate=0.25),
        backtest,
    )
    assert any(
        item["path"] == "matching_model/liquidity_mode"
        for item in contract["blockers"]
    )
    assert contract["settings"]["venues"][0]["native_config"]["fill_model"]["type"] == model


def test_legacy_bar_volume_does_not_override_explicit_venue_choice():
    backtest = _backtest()
    backtest["venues"][0]["native_config"] = {"liquidity_consumption": False}

    contract = _compile(_settings(matching_model="bar_volume_limited"), backtest)

    assert contract["settings"]["venues"][0]["native_config"]["liquidity_consumption"] is False
    assert any(
        item["path"] == "matching_model/liquidity_mode"
        for item in contract["blockers"]
    )


@pytest.mark.parametrize("value", ["exchange_base", "openctp_broker"])
def test_run_spec_rejects_retired_counterparty_profile_presets(value):
    status, note = _authoring_setting_disposition("counterparty_profile", value, {})

    assert status == "unsupported"
    assert "已退役" in note
    assert "Venue 配置" in note


@pytest.mark.parametrize("value", [
    "rebalance_to_target", "buy_and_hold",
    "incremental_buy_and_hold_fixed_leverage",
])
def test_run_spec_does_not_accept_group_position_policy_as_global(value):
    status, note = _authoring_setting_disposition("position_policy", value, {})
    if value == "rebalance_to_target":
        assert status == "not_applicable"
        assert "strategy binding" in note
    else:
        assert status == "unsupported"


@pytest.mark.parametrize("value", [
    "equal_notional", "inverse_volatility", "equal_margin", "factor_sizing",
])
def test_run_spec_does_not_accept_group_allocation_policy_as_global(value):
    status, _ = _authoring_setting_disposition("allocation_policy", value, {})
    assert status == ("not_applicable" if value == "equal_notional" else "unsupported")


@pytest.mark.parametrize("value", ["on_factor_signal", "membership_change"])
def test_run_spec_does_not_accept_group_rebalance_trigger_as_global(value):
    status, _ = _authoring_setting_disposition("rebalance_trigger", value, {})
    assert status == ("not_applicable" if value == "on_factor_signal" else "unsupported")


def test_run_spec_does_not_map_unimplemented_group_policy_values():
    assert _authoring_setting_disposition(
        "position_policy", "unknown", {},
    )[0] == "unsupported"
    assert _authoring_setting_disposition(
        "rebalance_trigger", "scheduled", {},
    )[0] == "unsupported"
    assert _authoring_setting_disposition(
        "rebalance_trigger", "membership_change", {"allocation_policy": "inverse_volatility"},
    )[0] == "unsupported"


def test_run_spec_rejects_unrepresentable_group_screen_bounds():
    assert _authoring_setting_disposition(
        "screen_lower", 10**400, {},
    )[0] == "unsupported"


def test_run_spec_maps_group_allocation_parameters_and_factor_roles():
    assert _authoring_setting_disposition("sizing_transform", "proportional", {})[0] == "not_applicable"
    assert _authoring_setting_disposition("sizing_transform", "inverse", {})[0] == "unsupported"
    assert _authoring_setting_disposition("volatility_lookback", 20, {})[0] == "not_applicable"
    assert _authoring_setting_disposition("volatility_lookback", 21, {})[0] == "unsupported"
    assert _authoring_setting_disposition("volatility_lookback", 2.5, {})[0] == "unsupported"
    assert _authoring_setting_disposition("split_count", 2.5, {})[0] == "unsupported"
    assert _authoring_setting_disposition(
        "group_index", 1.5, {"split_count": 2},
    )[0] == "unsupported"
    assert _authoring_setting_disposition("volatility_warmup", "equal_notional", {})[0] == "not_applicable"
    assert _authoring_setting_disposition("volatility_warmup", "error", {})[0] == "unsupported"
    assert _authoring_setting_disposition(
        "factor_role_bindings", {"signal": "a", "ranking": "b", "sizing": "c"}, {},
    )[0] == "unsupported"
    assert _authoring_setting_disposition(
        "factor_role_bindings", {"signal": "a", "entry": "b"}, {},
    )[0] == "unsupported"


@pytest.mark.parametrize(("key", "value", "expected"), [
    ("split_count", 5, "not_applicable"),
    ("split_count", 4, "unsupported"),
    ("screen_rule", "disabled", "not_applicable"),
    ("screen_rule", "gte", "unsupported"),
    ("threshold_mode", "absolute", "not_applicable"),
    ("threshold_mode", "cross_section_quantile", "unsupported"),
    ("entry_threshold", 1, "not_applicable"),
    ("entry_threshold", 1.25, "unsupported"),
    ("quantity_rounding_policy", "floor_to_lot", "not_applicable"),
    ("quantity_rounding_policy", "nearest_lot", "unsupported"),
])
def test_strategy_parameters_are_owned_by_template_bindings_not_top_level_runspec(
    key, value, expected,
):
    status, note = _authoring_setting_disposition(key, value, {})

    assert status == expected
    assert "strategy binding" in note


def test_run_spec_blocks_unreviewed_authoring_fields():
    contract = _compile(_settings(unreviewed_execution_option={"mode": "fast"}))
    assert any(
        item["path"] == "unreviewed_execution_option"
        and item["status"] == "unsupported"
        for item in contract["fields"]
    )


def test_compacted_venue_fields_compile_from_canonical_execution_settings():
    settings = _settings()
    backtest = _backtest()
    expected = freeze_native_venues(backtest, settings)
    settings['venues'] = backtest.pop('venues')
    settings['strategy_venue_bindings'] = backtest.pop('strategy_venue_bindings')
    assert freeze_native_venues(backtest, settings) == expected
