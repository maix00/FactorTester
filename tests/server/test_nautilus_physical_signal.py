"""Raw listed-contract signals retain identity and native execution isolation."""
from dataclasses import replace
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

UID = "CFFEX|F|T|2403"
PATH = "Product/FuturesContract/CNFuturesContract/_products/" + UID


def parquet_source(tmp_path, *, uid=UID):
    import pyarrow as pa
    import pyarrow.parquet as pq
    clock = datetime(2024, 1, 3, 9, 35, tzinfo=ZoneInfo("Asia/Shanghai"))
    stamp = int(clock.timestamp() * 1_000_000_000)
    source = tmp_path / "T2403.parquet"
    pq.write_table(pa.Table.from_pylist([{
        "trade_time": clock.replace(tzinfo=None), "trade_timestamp": stamp // 1_000_000,
        "trading_day": datetime(2024, 1, 3), "contract_uid": uid, "instrument_id": "T2403",
        "open_price": 101.0, "highest_price": 102.0, "lowest_price": 100.0,
        "close_price": 101.5, "volume": 10, "open_interest": 20,
    }]), source)
    return source, stamp


def test_raw_physical_projection_has_no_continuous_identity_or_price_adjustment(tmp_path, monkeypatch):
    from sources.LocalCNFutures import physical_signal_catalog as physical
    from sources.LocalCNFutures.nautilus_catalog import _iter_signal_bar_groups, _signal_selection
    source, stamp = parquet_source(tmp_path)
    monkeypatch.setattr(physical, "catalog_minute_contract_path", lambda uid: source)
    selection = _signal_selection(PATH)
    assert selection["series_ref"] == selection["source_product_ref"] == PATH
    assert selection["physical_contract_uid"] == UID
    assert selection["price_basis"] == "raw"
    (bar,), = list(_iter_signal_bar_groups(
        (selection,), start_ns=stamp, end_ns=stamp, backward_factors={},
    ))
    assert bar.signal_product_ref == PATH and bar.continuous_product is None
    assert str(bar.close) == "101.5" and bar.contract_uid == UID
    assert bar.clock.available_at_ns == stamp


def test_physical_signal_rejects_another_contract_in_selected_file(tmp_path, monkeypatch):
    from sources.LocalCNFutures import physical_signal_catalog as physical
    source, stamp = parquet_source(tmp_path, uid="CFFEX|F|TL|2403")
    monkeypatch.setattr(physical, "catalog_minute_contract_path", lambda uid: source)
    selection = physical.physical_signal_selection(PATH)
    with pytest.raises(ValueError, match="different contract identity"):
        list(physical.iter_physical_signal_groups((selection,), start_ns=stamp, end_ns=stamp))


def test_raw_physical_signal_writer_keeps_a_distinct_native_signal_instrument(tmp_path, monkeypatch):
    from tests.nautilus_runtime import require_nautilus
    from sources.LocalCNFutures import physical_signal_catalog as physical
    from server.services.nautilus_bridge.catalog import (
        SignalCatalogWriteRequest, stage_signal_minute_catalog_group,
    )
    from traderesearch_data.nautilus import ContinuousAdjustmentPolicy
    require_nautilus()
    source, stamp = parquet_source(tmp_path)
    monkeypatch.setattr(physical, "catalog_minute_contract_path", lambda uid: source)
    selection = physical.physical_signal_selection(PATH)
    (receipt,) = stage_signal_minute_catalog_group(
        source, (SignalCatalogWriteRequest(
            target_dir=tmp_path / "signal", signal_product_ref="Local/Contract/"+PATH,
            series_ref=PATH, source_product_ref=PATH, price_basis="raw",
            member_id="LocalCNFuturesContractMIN1", adjustment_policy=ContinuousAdjustmentPolicy.raw(),
        ),), physical.iter_physical_signal_groups((selection,), start_ns=stamp, end_ns=stamp),
    )
    assert receipt.instrument_id.startswith("SIG")
    assert receipt.instrument_id != "T2403.CFFEX"
    assert receipt.series_ref == PATH
    assert receipt.first_available_ns == stamp + 1
    assert receipt.last_source_available_ns == stamp
    assert receipt.route_observations[0]["contract_uid"] == UID
    assert receipt.selected_count == 1


@pytest.mark.parametrize("mutation", ["member", "path", "revision"])
def test_bound_raw_signal_requires_the_same_physical_source(tmp_path, mutation):
    from server.services.nautilus_bridge.catalog_staging import _verify_bound_catalog_set
    from traderesearch_data.nautilus import (
        CatalogLoadRequest, CatalogStagingRequest, CatalogMemberRef, SignalCatalogRef,
        ExecutionRouteRef, CatalogSet,
    )
    shared = dict(authority="install", bundle_id="Local", bundle_version="1",
                  bundle_fingerprint="sha256:"+"a"*64, source_manager_id="manager",
                  source_node_id="node", source_installation_ref="install",
                  member_id="LocalCNFuturesContractMIN1", source_revision="b"*64,
                  source_product_ref=PATH, catalog_dir=tmp_path, bar_type="test")
    execution = CatalogMemberRef(product_ref="physical", contract_uid=UID, **shared)
    signal = SignalCatalogRef(product_ref="signal", series_ref=PATH,
                              instrument_id="RAW.SIGNAL", price_basis="raw", **shared)
    route = ExecutionRouteRef(signal_ref=signal, execution_ref=execution,
                             effective_at_ns=1, observed_at_ns=1, mapping_ref="physical",
                             availability_basis="first_bar_observation")
    request = CatalogLoadRequest(
        source_key="LocalCNFuturesContractMIN1", frequency="MIN1", bundle_id="Local",
        bundle_version="1", bundle_fingerprint=shared["bundle_fingerprint"],
        member_id=shared["member_id"], related_members=(),
        staging_requests=(CatalogStagingRequest((PATH,), role="signal"),),
        start_utc="a", end_utc="b", start_ns=1, end_ns=2, target_root=tmp_path,
        signal_member_id="LocalCNFuturesMIN1", source_authority="install",
        source_manager_id="manager", source_node_id="node", source_installation_ref="install",
    )
    _verify_bound_catalog_set(CatalogSet((execution,), (signal,), (route,)), request)
    field, value = {"member": ("member_id", "LocalCNFuturesMIN1"),
                    "path": ("source_product_ref", "another"),
                    "revision": ("source_revision", "c"*64)}[mutation]
    bad = replace(execution, **{field: value})
    with pytest.raises(ValueError, match="frozen source binding|bound Bundle"):
        _verify_bound_catalog_set(CatalogSet((bad,), (signal,), (replace(route, execution_ref=bad),)), request)


def test_signal_projection_cannot_be_converted_to_a_physical_execution_bar(tmp_path, monkeypatch):
    from sources.LocalCNFutures import physical_signal_catalog as physical
    from server.services.nautilus_bridge.market_data import to_nautilus_bar
    source, stamp = parquet_source(tmp_path)
    monkeypatch.setattr(physical, "catalog_minute_contract_path", lambda uid: source)
    selection = physical.physical_signal_selection(PATH)
    (bar,), = list(physical.iter_physical_signal_groups((selection,), start_ns=stamp, end_ns=stamp))
    with pytest.raises(ValueError, match="continuous|signal"):
        to_nautilus_bar(bar, None, instrument_spec=None)
