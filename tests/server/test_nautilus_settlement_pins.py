from types import SimpleNamespace

import pytest

from server.jobs.assurance import canonical_hash
from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
from server.services.nautilus_bridge.replay.settlement import resolve_settlement_instruments


def test_settlement_policy_uses_only_matching_pins_for_physical_instruments():
    instrument = SimpleNamespace(id="T2403.CFFEX")
    scope = "scope:T"
    rule_ref = "rules:cffex:snapshot"
    policy = freeze_instrument_execution_policy(
        preset="custom", settlement_rule_set_ref=rule_ref,
    )
    plan = SimpleNamespace(
        instrument_execution_policy=policy,
        start_utc="2024-01-02T01:30:00Z",
        end_utc="2024-01-02T07:00:00Z",
        strategy_venue_bindings=[{"strategy_id": "native", "product_scope_refs": [scope]}],
    )
    routes = {"native": [instrument]}
    uid = "CFFEX|F|T|2403"
    source_sha = "a" * 64
    receipt = {
        "contract_uid": uid,
        "settlement_input": {"source_sha256": source_sha, "rule_set_ref": rule_ref},
        "settlement_records": [{
            "contract_uid": uid, "trading_day": "2024-01-02",
            "settlement_price": "100.05", "event_ns": 1_704_178_800_000_000_000,
        }],
    }
    pins = {str(instrument.id): {
        "contract_uid": uid, "source_sha256": source_sha, "trading_days": ["2024-01-02"],
        "settlement_records_sha256": canonical_hash(receipt["settlement_records"]),
    }}
    rows = [(None, None, receipt, instrument)]
    replay = resolve_settlement_instruments(plan, routes, rows, pins)
    assert replay.enabled_ids == ("T2403.CFFEX",)

    with pytest.raises(ValueError, match="cover every physical instrument"):
        resolve_settlement_instruments(plan, routes, rows, {})
    receipt["settlement_input"]["rule_set_ref"] = "changed"
    with pytest.raises(ValueError, match="differs from its frozen input"):
        resolve_settlement_instruments(plan, routes, rows, pins)
    receipt["settlement_input"]["rule_set_ref"] = rule_ref
    receipt["settlement_records"][0]["settlement_price"] = "100.10"
    with pytest.raises(ValueError, match="differs from its frozen input"):
        resolve_settlement_instruments(plan, routes, rows, pins)
    receipt["settlement_records"][0]["settlement_price"] = "100.05"
    receipt["settlement_records"][0]["event_ns"] = 1_704_178_800_000_000_001
    with pytest.raises(ValueError, match="differs from its frozen input"):
        resolve_settlement_instruments(plan, routes, rows, pins)
    pins[str(instrument.id)]["settlement_records_sha256"] = canonical_hash(receipt["settlement_records"])
    with pytest.raises(ValueError, match="after the frozen run"):
        resolve_settlement_instruments(plan, routes, rows, pins)
    receipt["settlement_records"][0]["event_ns"] = 1_704_158_999_999_999_999
    pins[str(instrument.id)]["settlement_records_sha256"] = canonical_hash(receipt["settlement_records"])
    with pytest.raises(ValueError, match="before the frozen run"):
        resolve_settlement_instruments(plan, routes, rows, pins)
    ineligible = resolve_settlement_instruments(plan, routes, [], {"T2403.CFFEX": None})
    assert ineligible.enabled_ids == ()



@pytest.mark.parametrize("pin", [
    {"contract_uid": "CFFEX|F|T|2403"},
    {"contract_uid": "", "source_sha256": "a" * 64,
     "settlement_records_sha256": "b" * 64, "trading_days": ["2024-01-02"]},
    {"contract_uid": "CFFEX|F|T|2403", "source_sha256": "a" * 64,
     "settlement_records_sha256": "b" * 64, "trading_days": ["2024-01-03", "2024-01-02"]},
])
def test_malformed_frozen_settlement_pin_is_rejected_before_catalog_staging(tmp_path, monkeypatch, pin):
    from server.services.nautilus_bridge.replay.run_spec import run_strategy_family_run_spec

    monkeypatch.setattr(
        "server.services.nautilus_bridge.runtime_status.nautilus_runtime_status",
        lambda: {"compatible": True},
    )
    job_spec = {"run_spec": {
        "settlement_inputs": {"T2403.CFFEX": pin},
        "configuration": {"analyses": {"backtest": {
            "execution": {"nautilus_contract": {"settings": {}}},
        }}},
    }}
    with pytest.raises(ValueError, match="settlement"):
        run_strategy_family_run_spec(
            job_spec=job_spec, plan={},
            output_dir=tmp_path / "out",
            catalog_stager=lambda **_: pytest.fail("invalid pin must fail before source reads"),
        )
    assert not list(tmp_path.iterdir())



def test_replay_rejects_unfrozen_settlement_inputs_before_source_reads(tmp_path, monkeypatch):
    from server.services.nautilus_bridge.replay.run_spec import run_strategy_family_run_spec

    monkeypatch.setattr(
        "server.services.nautilus_bridge.runtime_status.nautilus_runtime_status",
        lambda: {"compatible": True},
    )
    job_spec = {"run_spec": {"configuration": {"analyses": {"backtest": {
        "execution": {"nautilus_contract": {"settings": {}}},
    }}}}}
    with pytest.raises(ValueError, match="settlement inputs must be frozen in the RunSpec"):
        run_strategy_family_run_spec(
            job_spec=job_spec, plan={"settlement_inputs": {"T2403.CFFEX": None}},
            output_dir=tmp_path / "out",
            catalog_stager=lambda **_: pytest.fail("unfrozen inputs must fail before source reads"),
        )
    assert not list(tmp_path.iterdir())


def test_typed_settlement_pin_preserves_the_frozen_manifest():
    from dataclasses import FrozenInstanceError
    from traderesearch_data.nautilus import CatalogSettlementPin

    manifest = {
        "contract_uid": "CFFEX|F|T|2403", "source_sha256": "a" * 64,
        "settlement_records_sha256": "b" * 64, "trading_days": ["2024-01-02"],
    }
    pin = CatalogSettlementPin.from_manifest(manifest)
    assert pin.manifest() == manifest
    manifest["trading_days"].append("2024-01-03")
    assert pin.trading_days == ("2024-01-02",)
    with pytest.raises(FrozenInstanceError):
        pin.contract_uid = "other"


def test_eligible_intraday_contract_has_no_settlement_event():
    instrument = SimpleNamespace(id="T2403.CFFEX")
    policy = freeze_instrument_execution_policy(
        preset="custom", settlement_rule_set_ref="rules:cffex:snapshot",
        daily_settlement_instrument_overrides={"T2403.CFFEX": True},
    )
    plan = SimpleNamespace(
        instrument_execution_policy=policy,
        start_utc="2024-01-02T01:30:00Z", end_utc="2024-01-02T02:30:00Z",
        strategy_venue_bindings=[{"strategy_id": "native", "product_scope_refs": ["scope:T"]}],
    )
    receipt = {
        "contract_uid": "CFFEX|F|T|2403",
        "settlement_input": {
            "source_sha256": "a" * 64, "rule_set_ref": policy.settlement_rule_set_ref,
        },
        "settlement_records": [],
    }
    pin = {
        "contract_uid": receipt["contract_uid"], "source_sha256": "a" * 64,
        "trading_days": [], "settlement_records_sha256": canonical_hash([]),
    }
    replay = resolve_settlement_instruments(
        plan, {"native": [instrument]}, [(None, None, receipt, instrument)],
        {str(instrument.id): pin},
    )
    assert replay.eligibility == {"T2403.CFFEX": True}
    assert replay.enabled_ids == ()
    with pytest.raises(ValueError, match="empty settlement coverage requires"):
        resolve_settlement_instruments(
            plan, {"native": [instrument]}, [(None, None, receipt, instrument)],
            {str(instrument.id): {**pin, "settlement_records_sha256": "b" * 64}},
        )
