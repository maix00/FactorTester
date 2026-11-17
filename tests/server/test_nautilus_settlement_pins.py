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
