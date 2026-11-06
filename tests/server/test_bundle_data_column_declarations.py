"""Bundle data-column metadata is typed, source-owned and backward compatible."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from traderesearch_data.bundles import (
    bundle_content_fingerprint,
    parse_bundle_manifest,
)


ROOT = Path(__file__).resolve().parents[2]


def _manifest():
    return json.loads((ROOT / "sources/Local/bundle.json").read_text())


def test_schema_v1_bundle_remains_readable_without_column_declarations():
    value = _manifest()
    value["schema_version"] = 1
    value.pop("labels")
    for member in value["members"]:
        member.pop("data_columns")
        member.pop("labels", None)

    parsed = parse_bundle_manifest(value)

    assert parsed.schema_version == 1
    assert all(member.data_columns == () for member in parsed.members)
    assert parsed.labels == ()


def test_schema_v2_bundle_remains_readable_without_localized_labels():
    value = _manifest()
    value["schema_version"] = 2
    value.pop("labels")
    for member in value["members"]:
        member.pop("labels", None)
        for column in member["data_columns"]:
            column.pop("labels", None)

    parsed = parse_bundle_manifest(value)

    assert parsed.schema_version == 2
    assert parsed.labels == ()
    assert parsed.members[0].labels == ()


def test_local_bundle_declares_generate_main_adjusted_close_with_source_identity():
    value = _manifest()
    parsed = parse_bundle_manifest(value)
    signal = next(member for member in parsed.members if member.id == "LocalCNFuturesMIN1")

    assert parsed.schema_version == 3
    assert dict(parsed.labels) == {
        "en": "Server-local historical data",
        "zh": "服务器本地历史数据",
    }
    assert len(signal.data_columns) == 1
    column = signal.data_columns[0]
    assert (column.key, column.value_type, column.source_column) == (
        "close_adjusted", "float64", "close_price_adjusted",
    )
    assert column.native_column == "CA"
    assert column.factor_name_token == "CA"
    assert dict(signal.labels) == {
        "en": "Continuous futures signals (minute)",
        "zh": "连续期货行情（分钟）",
    }
    assert dict(column.labels) == {"en": "Adjusted close", "zh": "复权收盘价"}
    assert column.adjustment is not None
    assert (
        column.adjustment.state,
        column.adjustment.method,
        column.adjustment.direction,
        column.adjustment.price_basis,
        column.adjustment.anchor,
        column.adjustment.ratio_numerator,
        column.adjustment.ratio_denominator,
        column.adjustment.provenance,
    ) == (
        "adjusted", "ratio", "forward", "previous_trading_day_close",
        "latest_contract", "previous_active_contract_end_close",
        "new_contract_previous_trading_day_close",
        "sources/LocalCNFutures/scripts/generate_main.py",
    )


@pytest.mark.parametrize("change", [
    lambda column: column.update(key="not valid"),
    lambda column: column.update(value_type=""),
    lambda column: column.update(source_column=None, native_column=None),
    lambda column: column.update(factor_name_token="CA!"),
    lambda column: column["adjustment"].update(direction=None),
    lambda column: column["adjustment"].update(state="unknown"),
])
def test_invalid_column_declarations_fail_closed(change):
    value = _manifest()
    column = value["members"][0]["data_columns"][0]
    change(column)

    with pytest.raises(ValueError):
        parse_bundle_manifest(value)


def test_bundle_fingerprint_covers_adjustment_semantics():
    value = _manifest()
    first = parse_bundle_manifest(value)
    value["members"][0]["data_columns"][0]["adjustment"]["direction"] = "backward"
    second = parse_bundle_manifest(value)

    assert bundle_content_fingerprint(first) != bundle_content_fingerprint(second)


def test_member_columns_with_same_token_remain_distinct_and_member_scoped():
    value = _manifest()
    contract = next(item for item in value["members"] if item["id"] == "LocalCNFuturesContractMIN1")
    contract["data_columns"] = [{
        "key": "contract_close_adjusted",
        "value_type": "float64",
        "source_column": "contract_adjusted_close",
        "native_column": "CA",
        "factor_name_token": "CA",
        "labels": {"zh": "合约复权收盘价", "en": "Contract adjusted close"},
        "adjustment": {
            "state": "adjusted",
            "method": "ratio",
            "direction": "backward",
            "price_basis": "previous_trading_day_close",
            "anchor": "first_contract",
            "provenance": "contract-adjustment-v1",
        },
    }]
    parsed = parse_bundle_manifest(value)

    signal = next(item for item in parsed.members if item.id == "LocalCNFuturesMIN1")
    contract = next(item for item in parsed.members if item.id == "LocalCNFuturesContractMIN1")
    assert [(item.key, item.factor_name_token) for item in signal.data_columns] == [
        ("close_adjusted", "CA"),
    ]
    assert [(item.key, item.factor_name_token) for item in contract.data_columns] == [
        ("contract_close_adjusted", "CA"),
    ]
    assert signal.data_columns[0].labels != contract.data_columns[0].labels


@pytest.mark.parametrize("labels", [
    {"en": "", "zh": "标签"},
    {"EN": "Duplicate", "en": "duplicate"},
    {"bad_locale!": "Invalid"},
    {"en": "x" * 257},
])
def test_invalid_localized_bundle_labels_fail_closed(labels):
    value = _manifest()
    value["labels"] = labels
    with pytest.raises(ValueError):
        parse_bundle_manifest(value)


def test_source_capability_projects_bundle_columns_without_changing_native_enum():
    from server.services.nautilus_bridge.capabilities import market_data_source_capabilities
    from tools.data.types import DataColumn

    members = market_data_source_capabilities()["members"]
    signal = next(item for item in members if item["member_key"] == "LocalCNFuturesMIN1")

    assert signal["bundle_id"] == "Local"
    assert signal["bundle_labels"]["en"] == "Server-local historical data"
    assert signal["member_labels"]["en"] == "Continuous futures signals (minute)"
    assert signal["bundle_data_columns"][0]["factor_name_token"] == "CA"
    assert signal["bundle_data_columns"][0]["labels"]["en"] == "Adjusted close"
    assert signal["bundle_data_columns"][0]["adjustment"]["direction"] == "forward"
    assert DataColumn.CLOSE_ADJUSTED.value == "CA"


def test_catalog_snapshot_keeps_member_scoped_bundle_translations_and_columns():
    from server.services.nautilus_bridge.capabilities import market_data_source_capabilities
    from server.services.product_catalog_projection import _catalog_nautilus_capability

    members = market_data_source_capabilities()["members"]
    signal = next(item for item in members if item["member_key"] == "LocalCNFuturesMIN1")
    snapshot = _catalog_nautilus_capability(signal)

    assert snapshot["bundle_labels"]["en"] == "Server-local historical data"
    assert snapshot["member_labels"]["zh"] == "连续期货行情（分钟）"
    assert "bundle_data_columns" not in snapshot
