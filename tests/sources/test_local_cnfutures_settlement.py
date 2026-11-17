from dataclasses import replace
from hashlib import sha256
import json

import pytest

from sources.LocalCNFutures.settlement import read_settlement_input
from sources.LocalCNFutures.settlement_rules import active_rule_ref, read_rule_snapshot
from tests.nautilus_catalog_fixture import real_settlement_catalog_input
from traderesearch_data.nautilus import CatalogSettlementPin


def write_rule_snapshot(tmp_path, monkeypatch, calendars):
    monkeypatch.setenv("GTHT_ARTIFACT_DIR_LOCALCNFUTURES", str(tmp_path))
    root = tmp_path / "settlement_rules"
    root.mkdir(exist_ok=True)
    raw = json.dumps({"version": 1, "products": calendars}, sort_keys=True).encode()
    digest = sha256(raw).hexdigest()
    snapshot = root / f"{digest}.json"
    snapshot.write_bytes(raw)
    reference = f"settlement-rules:sha256:{digest}"
    (root / "active").write_text(reference)
    return reference, snapshot


def fixture_sessions(official, uid):
    day, = official.trading_days
    opened, closed = official.session_for_day(uid, day)
    return {
        "authority": "exchange_calendar",
        "source_key": "acceptance calendar fixture",
        "timezone": "Asia/Shanghai",
        "first_day": day.isoformat(), "last_day": day.isoformat(),
        "sessions": [{
            "day": day.isoformat(), "open": opened.isoformat(),
            "close": closed.isoformat(), "eligible": True,
        }],
    }


@pytest.mark.parametrize("product,month", [("T", "2403"), ("TL", "2406")])
def test_frozen_snapshot_reader_resolves_real_official_prices(tmp_path, monkeypatch, product, month):
    _minute, official, options, expected = real_settlement_catalog_input(product, month)
    uid = options["contract_uid"]
    instrument = f"{product}{month}.CFFEX"
    bounds = {key: options[key] for key in ("start_ns", "end_ns")}
    product_code = product + ".CFE"
    calendars = {product_code: fixture_sessions(official, uid)}
    reference, snapshot = write_rule_snapshot(tmp_path, monkeypatch, calendars)
    assert active_rule_ref() == reference
    pin = CatalogSettlementPin.from_manifest(
        replace(official, rule_set_ref=reference, rule_for_day=lambda uid, day:
            replace(official.rule_for_day(uid, day), rule_set_ref=reference)
        ).freeze_pin(contract_uid=uid, instrument_id=instrument, **bounds)
    )
    # Changing the active pointer cannot change a queued run's calendar.
    write_rule_snapshot(tmp_path, monkeypatch, {})
    assert active_rule_ref() != reference
    source = read_settlement_input(pin=pin, rule_set_ref=reference, **bounds)
    row, = source.records(contract_uid=uid, instrument_id=instrument, **bounds)
    assert row.settlement_price == expected
    assert row.timestamp_ns == bounds["end_ns"]
    assert row.rule_set_ref == reference
    with pytest.raises(ValueError, match="official calendar window"):
        read_settlement_input(
            pin=pin, rule_set_ref=reference,
            **{**bounds, "end_ns": bounds["end_ns"] - 1},
        )
    snapshot.write_bytes(b"{}")
    with pytest.raises(ValueError, match="frozen hash"):
        read_rule_snapshot(reference, frozenset({product_code}))
