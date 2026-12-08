import pytest
from server.services.nautilus_bridge.catalog_staging import _ns


def test_staged_calendar_reuses_frozen_day_summary_without_source_access(tmp_path, monkeypatch):
    from datetime import date
    from tests.nautilus_runtime import require_nautilus
    from tests.nautilus_strategy_job_fixture import routed_test_catalogs
    from tests.nautilus_catalog_fixture import stage_real_contract_catalog
    from server.services.nautilus_bridge.catalog_staging import build_run_spec_session_calendar
    require_nautilus()
    item = stage_real_contract_catalog(tmp_path, count=8)
    catalogs = routed_test_catalogs([item.catalog_dir])
    def forbidden(*args, **kwargs):
        raise AssertionError("calendar must not scan source prices again")
    monkeypatch.setattr("server.services.nautilus_bridge.market_data.iter_minute_bars", forbidden)
    calendar = build_run_spec_session_calendar(catalogs=catalogs)
    assert len(calendar.sessions) == 1
    session = calendar.sessions[0]
    assert session.trading_day == date(2024, 1, 2)
    assert session.bar_count == 8
    assert session.end_ns - session.start_ns == 8 * 60_000_000_000


def test_session_summary_keeps_aggregate_state_for_overlapping_contracts():
    from server.services.nautilus_bridge.session_calendar import TradingSessionSummary
    summary = TradingSessionSummary()
    for bar in range(10_000):
        summary.add("day", bar, bar + 1, contract="A")
    for bar in range(5_000):
        summary.add("day", bar, bar + 1, contract="B")
    assert len(summary._groups) == 2
    session, = summary.sessions()
    assert (session.start_ns, session.end_ns, session.bar_count) == (0, 10_000, 10_000)


def test_localcn_signal_scan_leaves_roll_ratio_inputs_to_manager(tmp_path):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    import pyarrow as pa
    import pyarrow.parquet as pq

    from sources.LocalCNFutures import nautilus_catalog

    old_uid, new_uid = "CFFEX|F|T|2403", "CFFEX|F|T|2406"
    start_ns = int(datetime(2024, 1, 3, 9, 31, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() * 1e9)
    source = tmp_path / "signal.parquet"
    local_times = [datetime(2024, 1, 3, 9, minute) for minute in (31, 32, 33)]
    timestamps_ms = [
        int(item.replace(tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() * 1000)
        for item in local_times
    ]
    pq.write_table(pa.table({
        "trade_time": pa.array(local_times, type=pa.timestamp("ns")),
        "trade_timestamp": timestamps_ms,
        "trading_day": [date(2024, 1, 3)] * 3,
        "contract_uid": [old_uid, new_uid, new_uid],
        "instrument_id": ["T2403", "T2406", "T2406"],
        "open_price": [100.0, 200.0, 201.0], "highest_price": [101.0, 201.0, 202.0],
        "lowest_price": [99.0, 199.0, 200.0], "close_price": [100.0, 200.0, 201.0],
        "volume": [10.0, 10.0, 10.0], "open_interest": [100.0, 100.0, 100.0],
    }), source)
    selection = {
        "source_path": str(source), "backing_product_name": "T.CFE",
        "price_basis": "raw", "series_ref": "Product/Futures/ContinuousSeries/_products/T.CFE::primary_raw",
    }
    rows = list(nautilus_catalog._iter_signal_bar_groups(
        (selection,), start_ns=start_ns, end_ns=start_ns + 120_000_000_000,
        backward_factors={},
    ))
    before_last_source_bar = list(nautilus_catalog._iter_signal_bar_groups(
        (selection,), start_ns=start_ns, end_ns=start_ns + 119_999_999_999,
        backward_factors={},
    ))
    assert [item[0].row_number for item in before_last_source_bar] == [1, 2]
    assert len(rows) == 3
    assert [item[0].contract_uid for item in rows] == [old_uid, new_uid, new_uid]
    assert all(item[0].continuous_product == selection["series_ref"] for item in rows)
    assert all(not hasattr(item[0], "roll_adjustment_inputs") for item in rows)


def test_localcn_history_prefetch_reads_session_index_and_skips_partial_day(tmp_path):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    import pyarrow as pa
    import pyarrow.parquet as pq

    from sources.LocalCNFutures import nautilus_catalog
    from traderesearch_data.nautilus import (
        CatalogHistoryRequirement, CatalogLoadRequest, CatalogStagingRequest,
    )

    source = tmp_path / "history.parquet"
    timestamps = []
    days = []
    for day_number in range(1, 6):
        for minute in (31, 32, 33):
            instant = datetime(2024, 1, day_number, 9, minute, tzinfo=ZoneInfo("Asia/Shanghai"))
            timestamps.append(int(instant.timestamp() * 1000))
            days.append(date(2024, 1, day_number))
    pq.write_table(pa.table({
        "trade_timestamp": timestamps,
        "trading_day": pa.array(days, type=pa.date32()),
    }), source, row_group_size=3)

    performance_start_ns = int(
        datetime(2024, 1, 5, 9, 32, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() * 1e9
    )
    request = CatalogLoadRequest(
        source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
        bundle_id="Local", bundle_version="test",
        bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesContractMIN1", related_members=(),
        staging_requests=(CatalogStagingRequest(("signal:T",), role="signal"),),
        start_utc="2024-01-05T01:32:00Z", end_utc="2024-01-06T00:00:00Z",
        start_ns=performance_start_ns,
        end_ns=performance_start_ns + 86_400_000_000_000,
        target_root=tmp_path / "staged", signal_member_id="LocalCNFuturesMIN1",
        performance_start_ns=performance_start_ns,
        history_requirement=CatalogHistoryRequirement(source_bars=2, trading_days=1),
    )

    start_ns = nautilus_catalog._signal_history_start(
        str(source), start_ns=request.start_ns, anchor_ns=performance_start_ns,
        requirement=request.history_requirement,
    )
    expected = int(
        datetime(2024, 1, 3, 9, 30, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() * 1e9
    )
    assert start_ns == expected


def test_localcn_term_curve_catalog_is_source_bound_and_uses_daily_close_asof(tmp_path):
    from datetime import date, datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    import pyarrow as pa
    import pyarrow.parquet as pq

    from sources.LocalCNFutures import nautilus_catalog
    from traderesearch_data.nautilus import (
        CatalogLoadRequest, CatalogStagingRequest, SignalCatalogRef,
    )

    from tests.nautilus_runtime import require_nautilus
    require_nautilus()

    source = tmp_path / "term_structure.parquet"
    pq.write_table(pa.table({
        "PRODUCT": ["T.CFE"] * 4,
        "TRADING_DAY": pa.array([
            date(2024, 1, 2), date(2024, 1, 2),
            date(2024, 1, 3), date(2024, 1, 3),
        ], type=pa.date32()),
        "TERM_RANK": [0, 1, 0, 1],
        "DAYS_TO_MATURITY": [30.0, 90.0, 30.0, 90.0],
        "CLOSE": [103.0, 101.0, 105.0, 102.0],
        "VWAP": [102.0, 100.0, 104.0, 101.0],
    }), source)
    bundle_fingerprint = "sha256:" + "a" * 64
    start_ns = int(datetime(2024, 1, 3, 9, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() * 1e9)
    end_ns = int(datetime(2024, 1, 4, 0, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() * 1e9)
    request = CatalogLoadRequest(
        source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
        bundle_id="Local", bundle_version="1", bundle_fingerprint=bundle_fingerprint,
        member_id="LocalCNFuturesContractMIN1",
        related_members=("FieldHistory:market_rules:exchange", "LocalCNFuturesContractDAY1"),
        staging_requests=(CatalogStagingRequest(("signal:T",), role="signal"),),
        start_utc="2024-01-03T01:00:00Z", end_utc="2024-01-03T16:00:00Z",
        start_ns=start_ns, end_ns=end_ns, target_root=tmp_path / "staging",
        signal_member_id="LocalCNFuturesMIN1", term_columns=("VWAP", "CLOSE"),
        source_authority="install-ref", source_manager_id="manager",
        source_node_id="node", source_installation_ref="install-ref",
    )
    signal = SignalCatalogRef(
        authority="install-ref", bundle_id="Local", member_id="LocalCNFuturesMIN1",
        series_ref="Product/Futures/ContinuousSeries/_products/T.CFE::primary_raw",
        product_ref="install-ref/Local@1/LocalCNFuturesMIN1/T.CFE::primary_raw",
        source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
        instrument_id="SIG-T.CFFEX", catalog_dir=tmp_path / "signal",
        bar_type="SIG-T.CFFEX-1-MINUTE-LAST-EXTERNAL", price_basis="raw",
        bundle_version="1", bundle_fingerprint=bundle_fingerprint,
        source_manager_id="manager", source_node_id="node",
        source_installation_ref="install-ref",
    )
    product = SimpleNamespace(
        trading_day_sessions="09:00-15:00", trading_day_close_time="15:00",
        night_session="", get_term_structure_path=lambda: str(source),
    )

    ref = nautilus_catalog._stage_term_curve_catalog(
        request, {"backing_product_name": "T.CFE"}, signal,
        product, tmp_path / "curve-catalog",
    )

    assert ref.product_ref == signal.product_ref
    assert ref.source_product_ref == signal.source_product_ref
    assert (ref.authority, ref.bundle_id, ref.bundle_version, ref.member_id) == (
        "install-ref", "Local", "1", "LocalCNFuturesContractDAY1",
    )
    assert ref.node_id == "node" and ref.manager_id == "manager"
    assert ref.columns == ("VWAP", "CLOSE")
    assert ref.count == 4  # two daily closes, one event per requested curve column
    assert ref.last_available_ns > ref.first_available_ns
    receipt = ref.replay_input()["receipt"]
    assert len(receipt["catalog_files"]) == 1
    assert receipt["catalog_files"][0]["sha256"]


def test_typed_signal_calendar_and_run_inputs_keep_series_and_physical_routes_distinct(tmp_path):
    import json
    from traderesearch_data.nautilus import (
        CatalogMemberRef, CatalogSet, ExecutionRouteRef, SignalCatalogRef,
    )
    from server.services.nautilus_bridge.catalog_staging import build_run_spec_session_calendar
    from server.services.nautilus_bridge.replay.routed_catalogs import catalog_set_inputs

    physical_dir = tmp_path / "contract"
    physical_dir.mkdir()
    physical = CatalogMemberRef(
        authority="Local", bundle_id="Local", member_id="LocalCNFuturesContractMIN1",
        product_ref="Local/LocalCNFuturesContractMIN1@1/T.CFE",
        source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
        contract_uid="CFFEX|F|T|2403", catalog_dir=physical_dir,
        bar_type="T2403.CFFEX-1-MINUTE-LAST-EXTERNAL", source_revision="physical-rev",
    )
    signals = []
    routes = []
    for variant in ("primary_raw", "primary_causal_back_adjusted"):
        product_ref = f"Local/LocalCNFuturesMIN1@1/T.CFE/{variant}"
        series_ref = f"Product/Futures/CNFutures/_products/T.CFE/_series/{variant}"
        folder = tmp_path / variant
        folder.mkdir()
        receipt = {
            "signal_product_ref": product_ref, "series_ref": series_ref,
            "bundle_id": "Local", "member_id": "LocalCNFuturesMIN1",
            "instrument_id": f"SIG-{variant}.CFFEX", "source_sha256": f"signal-{variant}",
            "bar_type": f"SIG-{variant}.CFFEX-1-MINUTE-LAST-EXTERNAL",
            "price_basis": "raw" if variant.endswith("raw") else "causal_back_adjusted",
            "selected_count": 2, "selected_clock_sha256": "a" * 64,
            "session_summaries": [{"trading_day": "2024-01-02", "start_ns": 1,
                                   "end_ns": 3, "bar_count": 2}],
            "route_observations": [{"contract_uid": "CFFEX|F|T|2403",
                                    "effective_at_ns": 2, "observed_at_ns": 3,
                                    "mapping_ref": "mapping"}],
        }
        (folder / "factor_tester_signal_catalog_receipt.json").write_text(
            json.dumps(receipt), encoding="utf-8",
        )
        signal = SignalCatalogRef(
            authority="Local", bundle_id="Local", member_id="LocalCNFuturesMIN1",
            series_ref=series_ref, product_ref=product_ref,
            source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
            instrument_id=f"SIG-{variant}.CFFEX", catalog_dir=folder,
            bar_type=f"SIG-{variant}.CFFEX-1-MINUTE-LAST-EXTERNAL",
            price_basis=receipt["price_basis"], source_revision=f"signal-{variant}",
        )
        signals.append(signal)
        routes.append(ExecutionRouteRef(
            signal_ref=signal, execution_ref=physical, effective_at_ns=2,
            observed_at_ns=3, mapping_ref="mapping",
            availability_basis="first_bar_observation",
        ))
    catalogs = CatalogSet((physical,), tuple(signals), tuple(routes))
    calendar = build_run_spec_session_calendar(catalogs=catalogs)
    assert calendar.sessions[0].bar_count == 2

    inputs, execution_inputs, route_rows, _ = catalog_set_inputs(catalogs)
    assert len(inputs) == 2
    assert len(execution_inputs) == 1
    assert len(route_rows) == 2
    assert {row["identity"]["execution_contract_uid"] for row in route_rows} == {
        "CFFEX|F|T|2403",
    }

    altered = tmp_path / "primary_raw" / "factor_tester_signal_catalog_receipt.json"
    original = json.loads(altered.read_text())
    altered.write_text(json.dumps({**original, "source_sha256": "different-source"}))
    with pytest.raises(ValueError, match="source_sha256 differs"):
        catalog_set_inputs(catalogs)
    with pytest.raises(ValueError, match="source_sha256 differs"):
        build_run_spec_session_calendar(catalogs=catalogs)

    from dataclasses import replace

    aliased = replace(signals[1], catalog_dir=signals[0].catalog_dir)
    aliased_catalogs = CatalogSet((physical,), (signals[0], aliased), ())
    altered.write_text(json.dumps(original), encoding="utf-8")
    with pytest.raises(ValueError, match="differs from its frozen source reference"):
        build_run_spec_session_calendar(catalogs=aliased_catalogs)
    from server.services.nautilus_bridge.replay.input_identity import _catalog_digest

    receipt_with_basis = {
        **original,
        "route_observations": [{
            **original["route_observations"][0], "availability_basis": "first_bar_observation",
        }],
    }
    altered.write_text(json.dumps(receipt_with_basis), encoding="utf-8")
    catalog_set_inputs(catalogs)
    assert _catalog_digest({**original, "catalog_files": []}) == _catalog_digest({
        **receipt_with_basis, "catalog_files": [],
    })
    for field, replacement in (
        ("mapping_ref", "different"),
        ("availability_basis", "source_timestamp"),
    ):
        bad_receipt = {
            **original,
            "route_observations": [{**original["route_observations"][0], field: replacement}],
        }
        altered.write_text(json.dumps(bad_receipt), encoding="utf-8")
        with pytest.raises(ValueError, match="route observations differ"):
            catalog_set_inputs(catalogs)


def test_catalog_window_timestamp_is_utc():
    assert _ns("2024-01-02T00:00:00Z") == 1704153600000000000


def test_precomputed_series_adjustment_policies_follow_source_semantics():
    from sources.LocalCNFutures.nautilus_catalog import _adjustment_policy_for_series
    from traderesearch_data.nautilus import ContinuousAdjustmentPolicy

    assert _adjustment_policy_for_series("front_adjusted_future_dependent") == (
        ContinuousAdjustmentPolicy.default()
    )
    assert _adjustment_policy_for_series("causal_back_adjusted") == (
        ContinuousAdjustmentPolicy.causal()
    )
    assert _adjustment_policy_for_series("raw") == ContinuousAdjustmentPolicy.raw()
    with pytest.raises(ValueError, match="unsupported signal adjustment basis"):
        _adjustment_policy_for_series("untyped_adjustment")


def test_signal_scan_is_columnar_bounded_and_applies_causal_contract_factor(tmp_path, monkeypatch):
    from datetime import date, datetime, timezone
    from decimal import Decimal
    import pyarrow as pa
    import pyarrow.parquet as pq

    from sources.LocalCNFutures import nautilus_catalog

    source = tmp_path / "T.CFE.parquet"
    local_times = [datetime(2024, 1, 2, 9, minute) for minute in (1, 2, 3)]
    timestamps = [int(item.replace(tzinfo=timezone.utc).timestamp() * 1000) for item in local_times]
    # These labels are exchange-local wall times. The UTC-equivalent raw value
    # is 8 hours earlier than the naïve timestamp interpreted as UTC.
    timestamps = [value - 8 * 60 * 60 * 1000 for value in timestamps]
    pq.write_table(pa.table({
        "trade_time": pa.array(local_times, type=pa.timestamp("ns")),
        "trade_timestamp": pa.array(timestamps, type=pa.int64()),
        "trading_day": pa.array([date(2024, 1, 2)] * 3, type=pa.date32()),
        "contract_uid": ["CFFEX|F|T|2403", "CFFEX|F|T|2403", "CFFEX|F|T|2406"],
        "instrument_id": ["T2403", "T2403", "T2406"],
        "open_price": [100.0, 101.0, 102.0],
        "highest_price": [101.0, 102.0, 103.0],
        "lowest_price": [99.0, 100.0, 101.0],
        "close_price": [100.5, 101.5, 102.5],
        "volume": [1, 2, 3], "open_interest": [10.0, 11.0, 12.0],
        "adjustment_mul": [0.5, 0.5, 0.5], "adjustment_add": [0.0, 0.0, 0.0],
    }), source, row_group_size=2)
    monkeypatch.setattr("sources.LocalCNFutures.CNFutures.data_dir_min", str(tmp_path))
    selection = nautilus_catalog._signal_selection(
        "Product/Futures/CNFutures/_products/T.CFE/_series/primary_causal_back_adjusted"
    )
    start_ns = timestamps[0] * 1_000_000
    end_ns = timestamps[-1] * 1_000_000
    bars = list(nautilus_catalog._iter_signal_bars(
        selection, start_ns=start_ns, end_ns=end_ns,
        backward_factors={"T.CFE": {
            "CFFEX|F|T|2403": (
                (date(2024, 1, 2),),
                ((date(2024, 1, 2), date(2024, 1, 2), Decimal("1")),),
            ),
            "CFFEX|F|T|2406": (
                (date(2024, 1, 2),),
                ((date(2024, 1, 2), date(2024, 1, 2), Decimal("2")),),
            ),
        }},
    ))
    assert [bar.contract_uid for bar in bars] == [
        "CFFEX|F|T|2403", "CFFEX|F|T|2403", "CFFEX|F|T|2406",
    ]
    assert [bar.close for bar in bars] == [Decimal("100.5"), Decimal("101.5"), Decimal("205.0")]
    assert [bar.continuous_product for bar in bars] == [selection["series_ref"]] * 3
    window_bars = list(nautilus_catalog._iter_signal_bars(
        selection, start_ns=timestamps[1] * 1_000_000,
        end_ns=end_ns,
        backward_factors={"T.CFE": {
            "CFFEX|F|T|2403": ((date(2024, 1, 2),), (
                (date(2024, 1, 2), date(2024, 1, 2), Decimal("1")),)),
            "CFFEX|F|T|2406": ((date(2024, 1, 2),), (
                (date(2024, 1, 2), date(2024, 1, 2), Decimal("2")),)),
        }},
    ))
    assert [bar.row_number for bar in window_bars] == [2, 3]

    raw_selection = dict(
        selection, price_basis="raw",
        series_ref="Product/Futures/ContinuousSeries/_products/T.CFE::primary_raw",
    )
    causal_selection = dict(
        selection,
        series_ref=(
            "Product/Futures/ContinuousSeries/_products/"
            "T.CFE::primary_causal_back_adjusted"
        ),
    )
    import pyarrow.parquet as parquet_module
    original_parquet_file = parquet_module.ParquetFile
    opened_files = []

    def counted_parquet_file(path, *args, **kwargs):
        opened_files.append(str(path))
        return original_parquet_file(path, *args, **kwargs)

    monkeypatch.setattr(parquet_module, "ParquetFile", counted_parquet_file)
    grouped_rows = list(nautilus_catalog._iter_signal_bar_groups(
        (raw_selection, causal_selection),
        start_ns=start_ns, end_ns=end_ns,
        backward_factors={"T.CFE": {
            "CFFEX|F|T|2403": ((date(2024, 1, 2),), (
                (date(2024, 1, 2), date(2024, 1, 2), Decimal("1")),)),
            "CFFEX|F|T|2406": ((date(2024, 1, 2),), (
                (date(2024, 1, 2), date(2024, 1, 2), Decimal("2")),)),
        }},
    ))
    assert len(opened_files) == 1
    assert len(grouped_rows) == 3 and all(len(row) == 2 for row in grouped_rows)
    assert [row[0].close for row in grouped_rows] == [
        Decimal("100.5"), Decimal("101.5"), Decimal("102.5"),
    ]
    assert [row[1].close for row in grouped_rows] == [
        Decimal("100.5"), Decimal("101.5"), Decimal("205.0"),
    ]
    assert [row[0].row_number for row in grouped_rows] == [1, 2, 3]
    assert [row[0].continuous_product for row in grouped_rows] == [
        raw_selection["series_ref"],
    ] * 3
    assert [row[1].continuous_product for row in grouped_rows] == [
        causal_selection["series_ref"],
    ] * 3

    front_selection = nautilus_catalog._signal_selection(
        "Product/Futures/CNFutures/_products/T.CFE/_series/primary_adjusted"
    )
    front_bars = list(nautilus_catalog._iter_signal_bars(
        front_selection, start_ns=start_ns, end_ns=end_ns,
        backward_factors={},
    ))
    assert front_selection["price_basis"] == "front_adjusted_future_dependent"
    assert [row.close for row in front_bars] == [
        Decimal("50.25"), Decimal("50.75"), Decimal("51.25"),
    ]


def test_canonical_series_product_path_retains_parent_source_provenance(tmp_path, monkeypatch):
    from sources.LocalCNFutures import CNFutures as source
    from sources.LocalCNFutures import nautilus_catalog

    (tmp_path / "T_S.CFE.parquet").touch()
    monkeypatch.setattr(source, "data_dir_min", str(tmp_path))

    selection = nautilus_catalog._signal_selection(
        "Product/Futures/ContinuousSeries/_products/T.CFE::secondary_raw",
    )

    assert selection["series_ref"] == (
        "Product/Futures/ContinuousSeries/_products/T.CFE::secondary_raw"
    )
    assert selection["source_product_ref"] == (
        "Product/Futures/CNFutures/_products/T.CFE"
    )
    assert selection["backing_product_name"] == "T_S.CFE"
    assert selection["source_path"] == str(tmp_path / "T_S.CFE.parquet")


def test_dual_plane_staging_keeps_series_refs_and_shares_one_physical_catalog(
    tmp_path, monkeypatch,
):
    import json
    from types import SimpleNamespace
    from sources.LocalCNFutures import nautilus_catalog
    from traderesearch_data.nautilus import (
        CatalogHistoryRequirement, CatalogLoadRequest, CatalogStagingRequest, CatalogSet,
    )

    (tmp_path / "T.CFE.parquet").touch()
    paths = (
        "Product/Futures/CNFutures/_products/T.CFE/_series/primary_raw",
        "Product/Futures/CNFutures/_products/T.CFE/_series/primary_causal_back_adjusted",
    )
    selections = {
        paths[0]: {
            "source_product_ref": "Product/Futures/CNFutures/_products/T.CFE",
            "backing_product_name": "T.CFE", "series_ref": paths[0],
            "price_basis": "raw", "source_path": str(tmp_path / "T.CFE.parquet"),
        },
        paths[1]: {
            "source_product_ref": "Product/Futures/CNFutures/_products/T.CFE",
            "backing_product_name": "T.CFE", "series_ref": paths[1],
            "price_basis": "causal_back_adjusted", "source_path": str(tmp_path / "T.CFE.parquet"),
        },
    }
    monkeypatch.setattr(nautilus_catalog, "_signal_selection", selections.__getitem__)
    monkeypatch.setattr(nautilus_catalog, "_backward_adjustments", lambda products: {"T.CFE": {}})
    signal_ranges = []
    monkeypatch.setattr(nautilus_catalog, "_signal_history_start", lambda _source, **_window: 75)
    monkeypatch.setattr(
        nautilus_catalog, "_iter_signal_bar_groups",
        lambda selections, **kwargs: signal_ranges.append(kwargs["start_ns"]) or iter(()),
    )
    signal_budgets = []
    def stage_signal_group(_source, requests, _bar_rows, **kwargs):
        signal_budgets.append(kwargs["max_total_bars"])
        receipts = []
        for index, write_request in enumerate(requests, start=1):
            write_request.target_dir.mkdir()
            receipts.append(SimpleNamespace(
                selected_count=2,
                instrument_id=f"SIGNAL-{index}.SIGNAL",
                bar_type=f"SIGNAL-{index}.SIGNAL-1-MINUTE-LAST-EXTERNAL",
                price_basis=write_request.price_basis, source_sha256="signal-sha",
                adjustment_policy=write_request.adjustment_policy,
                route_observations=({
                    "contract_uid": "CFFEX|F|T|2403", "effective_at_ns": 100,
                    "observed_at_ns": 120, "mapping_ref": f"mapping-{index}",
                },),
            ))
        return tuple(receipts)
    monkeypatch.setattr(
        nautilus_catalog, "stage_signal_minute_catalog_group", stage_signal_group,
    )
    physical_budgets = []
    physical_starts = []
    def stage_physical(request, contracts):
        physical_budgets.append(request.max_input_bars)
        physical_starts.append((request.start_ns, request.performance_start_ns))
        result = {}
        target = request.target_root / "CFFEX_F_T_2403"
        target.mkdir()
        (target / "factor_tester_catalog_receipt.json").write_text(json.dumps({
            "contract_uid": contracts[0], "bar_type": "T2403.CFFEX-1-MINUTE-LAST-EXTERNAL",
            "source_sha256": "physical-sha",
        }))
        result[contracts[0]] = {"catalog_dir": str(target), "contract_uid": contracts[0]}
        return result
    monkeypatch.setattr(nautilus_catalog, "_stage_contract_catalogs", stage_physical)

    request = CatalogLoadRequest(
        source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
        bundle_id="Local", bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesContractMIN1", signal_member_id="LocalCNFuturesMIN1",
        related_members=("FieldHistory:market_rules:exchange",),
        staging_requests=(
            CatalogStagingRequest(paths, role="signal"),
            CatalogStagingRequest(("CFFEX|F|T|2403",), role="execution"),
        ),
        start_utc="2024-01-02T00:00:00Z", end_utc="2024-01-03T00:00:00Z",
        start_ns=100, end_ns=10_000, performance_start_ns=5_000,
        history_requirement=CatalogHistoryRequirement(source_bars=1),
        target_root=tmp_path / "catalogs", max_input_bars=6,
    )
    result = nautilus_catalog.stage_catalogs(request)
    assert isinstance(result, CatalogSet)
    assert len(result.signal_refs) == 2
    assert len(set(result.products())) == 2
    assert len(result.refs) == 1
    assert len(result.execution_routes) == 2
    assert result.execution_routes[0].execution_ref is result.execution_routes[1].execution_ref
    assert signal_budgets == [6]
    assert physical_budgets == [2]
    assert signal_ranges == [75]
    assert physical_starts == [(75, 5_000)]


def test_same_named_series_from_different_nodes_keep_distinct_source_identity(tmp_path):
    from traderesearch_data.nautilus import (
        CatalogMemberRef, CatalogSet, ExecutionRouteRef, SignalCatalogRef,
    )

    series_path = "Product/Futures/ContinuousSeries/_products/T.CFE::primary_raw"
    signals = []
    physical_refs = []
    routes = []
    for node in ("node-a", "node-b"):
        signal_dir = tmp_path / node / "signal"
        physical_dir = tmp_path / node / "physical"
        signal_dir.mkdir(parents=True)
        physical_dir.mkdir()
        signal = SignalCatalogRef(
            authority=node, bundle_id="Local", member_id="LocalCNFuturesMIN1",
            series_ref=series_path, product_ref=f"{node}/Local/{series_path}",
            source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
            instrument_id=f"SIG-{node}.CFFEX", catalog_dir=signal_dir,
            bar_type=f"SIG-{node}.CFFEX-1-MINUTE-LAST-EXTERNAL",
            price_basis="raw", source_revision=f"signal-{node}",
        )
        physical = CatalogMemberRef(
            authority=node, bundle_id="Local", member_id="LocalCNFuturesContractMIN1",
            product_ref=f"{node}/Local/physical/T.CFE",
            source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
            contract_uid="CFFEX|F|T|2403", catalog_dir=physical_dir,
            bar_type=f"T2403-{node}.CFFEX-1-MINUTE-LAST-EXTERNAL",
            source_revision=f"physical-{node}",
        )
        signals.append(signal)
        physical_refs.append(physical)
        routes.append(ExecutionRouteRef(
            signal_ref=signal, execution_ref=physical, effective_at_ns=100,
            observed_at_ns=120, mapping_ref=f"mapping-{node}",
            availability_basis="first_bar_observation",
        ))

    catalog_set = CatalogSet(tuple(physical_refs), tuple(signals), tuple(routes))
    assert len(catalog_set.signal_refs) == 2
    assert len(catalog_set.refs) == 2
    assert len(set(catalog_set.products())) == 2
    assert {catalog_set.route_at(signal.product_ref, 120).execution_ref.authority
            for signal in signals} == {"node-a", "node-b"}


def test_portable_catalog_binding_selects_one_exact_offer_for_a_shared_product_path(
    monkeypatch, tmp_path,
):
    from dataclasses import asdict, replace
    from types import SimpleNamespace
    from server.services.nautilus_bridge import catalog_staging
    from sources.registry import installed_bundles
    from traderesearch_data.bundles import bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation

    base = installed_bundles()[0]
    member = next(item for item in base.members if item.id == "LocalCNFuturesContractMIN1")
    member = replace(member, integrations=(
        ("nautilus_catalog", "example.catalog:stage"),
        ("nautilus_settlement_input", "example.settlement:resolve"),
        ("nautilus_signal_member", "sources.LocalCNFutures.nautilus_catalog:signal_member_id"),
    ))
    bundle = replace(base, members=tuple(
        member if item.id == member.id else item for item in base.members
    ))
    decoy = replace(bundle, bundle_id=f"{bundle.bundle_id}-other")
    monkeypatch.setattr(catalog_staging, "installed_bundles", lambda: (decoy, bundle))
    captured = []

    def stage(request):
        captured.append(request)
        return "staged"

    real_import = catalog_staging.import_module

    def activate(name):
        if name == "example.catalog":
            return SimpleNamespace(stage=stage)
        return real_import(name)

    monkeypatch.setattr(catalog_staging, "import_module", activate)
    installation = BundleInstallation(
        authority="manager-a", node_id="node-a", installation_id="install-a",
        bundle_id=bundle.bundle_id, bundle_version=bundle.version,
        bundle_fingerprint=bundle_content_fingerprint(bundle), owner="alice",
    )
    product_path = "Product/Futures/CNFutures/_products/T.CFE"
    binding = {
        "target": {"manager_id": "manager-a", "node_id": "node-a"},
        "inputs": [{
            "requirement": {"product_ref": product_path},
            "offer": {"installation": asdict(installation)},
            "source_ref": installation.source_ref(member.id),
            "runtime_adapter": {"member_key": member.id, "frequency": "MIN1"},
        }],
    }

    pin = {
        "contract_uid": "CFFEX|F|T|2403", "source_sha256": "a" * 64,
        "settlement_records_sha256": "b" * 64, "trading_days": ["2024-01-02"],
    }
    with pytest.raises(ValueError, match="signal staging requires typed"):
        catalog_staging.stage_run_spec_catalogs(
            staging_requests=[
                {"role": "signal", "paths": [product_path]},
                {"role": "execution", "paths": [product_path]},
            ],
            source_key=member.id, frequency="MIN1",
            start_utc="2024-01-02T00:00:00Z", end_utc="2024-01-03T00:00:00Z",
            target_root=tmp_path, execution_binding=binding,
            settlement_rule_set_ref="fixture:rules-v1",
            settlement_inputs={"T2403.CFFEX": pin},
        )
    assert len(captured) == 1
    assert captured[0].bundle_id == installation.bundle_id
    assert captured[0].source_authority == installation.installation_ref
    assert captured[0].settlement_rule_set_ref == "fixture:rules-v1"
    assert captured[0].settlement_input_provider == "example.settlement:resolve"
    assert captured[0].settlement_inputs["T2403.CFFEX"].manifest() == pin
    with pytest.raises(TypeError):
        captured[0].settlement_inputs["T2403.CFFEX"] = None
    with pytest.raises(ValueError, match="cover exactly the frozen catalog paths"):
        catalog_staging.stage_run_spec_catalogs(
            staging_requests=[{"role": role, "paths": ["another-product"]}
                              for role in ("signal", "execution")],
            source_key=member.id, frequency="MIN1",
            start_utc="2024-01-02T00:00:00Z", end_utc="2024-01-03T00:00:00Z",
            target_root=tmp_path, execution_binding=binding,
        )
    assert len(captured) == 1


def test_portable_catalog_binding_rejects_cross_node_source_mix():
    from dataclasses import asdict
    from server.services.nautilus_bridge.catalog_staging import _bound_source_inputs
    from traderesearch_data.execution import BundleInstallation

    installation = BundleInstallation(
        authority="manager-a", node_id="node-b", installation_id="install-b",
        bundle_id="Local", bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
        owner="alice",
    )
    binding = {
        "target": {"manager_id": "manager-a", "node_id": "node-a"},
        "inputs": [{
            "requirement": {"product_ref": "product-a"},
            "offer": {"installation": asdict(installation)},
            "runtime_adapter": {"member_key": "LocalCNFuturesContractMIN1", "frequency": "MIN1"},
            "source_ref": installation.source_ref("LocalCNFuturesContractMIN1"),
        }],
    }
    with pytest.raises(ValueError, match="another execution node"):
        _bound_source_inputs(binding, frequency="MIN1")


def test_portable_catalog_binding_rejects_installations_from_different_owners():
    from dataclasses import asdict, replace
    from server.services.nautilus_bridge.catalog_staging import _bound_source_inputs
    from traderesearch_data.execution import BundleInstallation

    installations = [
        BundleInstallation(
            authority="manager-a", node_id="node-a", installation_id=f"install-{owner}",
            bundle_id="Local", bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
            owner=owner,
        )
        for owner in ("alice", "bob")
    ]
    binding = {
        "target": {"manager_id": "manager-a", "node_id": "node-a"},
        "inputs": [{
                "requirement": {"product_ref": f"product-{index}"},
            "offer": {"installation": asdict(installation)},
            "runtime_adapter": {"member_key": "LocalCNFuturesContractMIN1", "frequency": "MIN1"},
            "source_ref": installation.source_ref("LocalCNFuturesContractMIN1"),
            } for index, installation in enumerate(installations)],
    }
    with pytest.raises(ValueError, match="different owners"):
        _bound_source_inputs(binding, frequency="MIN1")
    platform = replace(installations[0], owner="platform")
    first = binding["inputs"][0]
    first["offer"]["installation"] = asdict(platform)
    first["source_ref"] = platform.source_ref("LocalCNFuturesContractMIN1")
    assert len(_bound_source_inputs(binding, frequency="MIN1", job_owner="bob")) == 2
    with pytest.raises(ValueError, match="different owners"):
        _bound_source_inputs(binding, frequency="MIN1", job_owner="alice")


@pytest.mark.parametrize("duplicate_contract", [None, "identical", "conflicting"])
def test_portable_staging_groups_multiple_bundle_sources_and_shares_bar_budget(
    monkeypatch, tmp_path, duplicate_contract,
):
    import json
    from dataclasses import asdict, replace
    from types import SimpleNamespace
    from server.services.nautilus_bridge import catalog_staging
    from sources.registry import installed_bundles
    from traderesearch_data.bundles import bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    from traderesearch_data.nautilus import (
        CatalogMemberRef, CatalogSet, ExecutionRouteRef, SignalCatalogRef,
    )

    base = installed_bundles()[0]
    member = next(item for item in base.members if item.id == "LocalCNFuturesContractMIN1")
    other_member = replace(member, id="AlternateCNFuturesMIN1")
    integration = (
        ("nautilus_catalog", "example.catalog:stage"),
        ("nautilus_signal_member", "sources.LocalCNFutures.nautilus_catalog:signal_member_id"),
    )
    member_a = replace(member, integrations=integration)
    member_b = replace(other_member, integrations=integration)
    bundle_a = replace(base, bundle_id="SourceA", version="1", members=tuple(
        member_a if item.id == member.id else item for item in base.members
    ))
    bundle_b = replace(base, bundle_id="SourceB", version="1", members=tuple(
        member_b if item.id == member.id else item for item in base.members
    ))
    monkeypatch.setattr(catalog_staging, "installed_bundles", lambda: (bundle_a, bundle_b))

    calls = []
    wrong_installation = False

    def stage(request):
        calls.append(request)
        signal_member_id = request.signal_member_id
        authority = request.source_authority
        identity = {
            "bundle_version": request.bundle_version,
            "bundle_fingerprint": request.bundle_fingerprint,
            "source_manager_id": request.source_manager_id,
            "source_node_id": request.source_node_id,
            "source_installation_ref": request.source_installation_ref,
        }
        physical_refs, signal_refs, routes = [], [], []
        signal_paths = next(item.paths for item in request.staging_requests
                            if item.role == "signal")
        for index, path in enumerate(signal_paths):
            suffix = path.rsplit("/", 1)[-1]
            uid = (
                f"CFFEX|F|{'T' if index == 0 else 'TL'}|2403"
                if duplicate_contract
                else f"CFFEX|F|{request.source_key}|{index + 1:04d}"
            )
            signal_dir = request.target_root / "signals" / suffix
            physical_dir = request.target_root / "physical" / suffix
            signal_dir.mkdir(parents=True)
            physical_dir.mkdir(parents=True)
            product_ref = (
                f"{authority}/{request.bundle_id}@{request.bundle_version}/"
                f"{signal_member_id}/{path}"
            )
            series_ref = f"{path}/_series/primary_causal_back_adjusted"
            signal_receipt = {
                "signal_product_ref": product_ref, "series_ref": series_ref,
                "price_basis": "causal_back_adjusted", "selected_count": 3,
            }
            physical_bar_type = f"{uid}.CFFEX-1-MINUTE-LAST-EXTERNAL"
            (signal_dir / "factor_tester_signal_catalog_receipt.json").write_text(
                json.dumps(signal_receipt), encoding="utf-8",
            )
            (physical_dir / "factor_tester_catalog_receipt.json").write_text(
                json.dumps({
                    "contract_uid": uid, "selected_count": 2,
                    "instrument_id": f"{uid}.CFFEX", "bar_type": physical_bar_type,
                    "selected_bars_sha256": "a" * 64, "selected_clock_sha256": "f" * 64,
                    "first_available_ns": 100, "last_available_ns": 200,
                    "catalog_files": [{
                        "type_name": "Bar", "bytes": 20,
                        "sha256": ("b" if duplicate_contract == "identical"
                                   or request.bundle_id == "SourceA" else "c") * 64,
                    }],
                }), encoding="utf-8",
            )
            signal = SignalCatalogRef(
                authority=authority, bundle_id=request.bundle_id,
                member_id=signal_member_id, series_ref=series_ref,
                product_ref=product_ref, source_product_ref=path,
                instrument_id=f"SIG-{request.source_key}-{index}.CFFEX",
                catalog_dir=signal_dir, bar_type=f"SIG-{request.source_key}-{index}-1-MINUTE",
                price_basis="causal_back_adjusted", source_revision=f"signal-{suffix}", **identity,
            )
            physical = CatalogMemberRef(
                authority=authority, bundle_id=request.bundle_id,
                member_id=request.member_id,
                product_ref=(
                    f"{authority}/{request.bundle_id}@{request.bundle_version}/"
                    f"{request.member_id}/{path}"
                ),
                source_product_ref=path, contract_uid=uid,
                catalog_dir=physical_dir, bar_type=physical_bar_type,
                source_revision=f"physical-{suffix}", **identity,
            )
            if wrong_installation:
                physical = replace(physical, source_node_id="different-node")
            signal_refs.append(signal)
            physical_refs.append(physical)
            routes.append(ExecutionRouteRef(
                signal_ref=signal, execution_ref=physical,
                effective_at_ns=100, observed_at_ns=100,
                mapping_ref=f"mapping-{suffix}",
                availability_basis="first_bar_observation",
            ))
        return CatalogSet(tuple(physical_refs), tuple(signal_refs), tuple(routes))

    real_import = catalog_staging.import_module

    def activate(name):
        if name == "example.catalog":
            return SimpleNamespace(stage=stage)
        return real_import(name)

    monkeypatch.setattr(catalog_staging, "import_module", activate)

    paths = ["products/A/one", "products/A/two", "products/B/one", "products/B/two"]
    installations = [
        BundleInstallation(
            authority="manager-a", node_id="node-a", installation_id="install-a",
            bundle_id=bundle_a.bundle_id, bundle_version=bundle_a.version,
            bundle_fingerprint=bundle_content_fingerprint(bundle_a), owner="platform",
        ),
        BundleInstallation(
            authority="manager-a", node_id="node-a", installation_id="install-b",
            bundle_id=bundle_b.bundle_id, bundle_version=bundle_b.version,
            bundle_fingerprint=bundle_content_fingerprint(bundle_b), owner="alice",
        ),
    ]
    members = (member_a, member_b)
    binding = {
        "target": {"manager_id": "manager-a", "node_id": "node-a"},
        "inputs": [{
            "requirement": {"product_ref": path},
            "offer": {"installation": asdict(installations[group])},
            "source_ref": installations[group].source_ref(members[group].id),
            "runtime_adapter": {"member_key": members[group].id, "frequency": "MIN1"},
        } for path, group in zip(paths, (0, 0, 1, 1), strict=True)],
    }
    def stage_paths(selected_paths, budget):
        return catalog_staging.stage_run_spec_catalogs(
            staging_requests=[
                {"role": "signal", "paths": selected_paths},
                {"role": "execution", "paths": selected_paths},
            ],
            # The frozen per-path adapter identity is authoritative for portable runs.
            source_key=member_a.id, frequency="MIN1",
            start_utc="2024-01-02T00:00:00Z", end_utc="2024-01-03T00:00:00Z",
            target_root=tmp_path, max_input_bars=budget,
            execution_binding={**binding, "inputs": [
                item for item in binding["inputs"]
                if item["requirement"]["product_ref"] in selected_paths
            ]}, job_owner="alice",
        )

    with pytest.raises(ValueError, match="exceeded the remaining total Bar budget"):
        stage_paths(paths[:2], 9)
    assert len(calls) == 1
    assert not list(tmp_path.glob("source-*"))
    calls.clear()

    if duplicate_contract == "conflicting":
        with pytest.raises(ValueError, match="same physical contract"):
            stage_paths(paths, 25)
        assert not list(tmp_path.glob("source-*"))
        return

    wrong_installation = True
    with pytest.raises(ValueError, match="differs from the bound Bundle installation"):
        stage_paths(paths, 25)
    assert not list(tmp_path.glob("source-*"))
    calls.clear()
    wrong_installation = False
    result = stage_paths(paths, 25)
    assert isinstance(result, CatalogSet)
    assert len(calls) == 2  # two Bundles, each loaded once for two paths
    assert {call.source_key for call in calls} == {member_a.id, member_b.id}
    assert len({call.target_root for call in calls}) == 2
    assert sorted(call.max_input_bars for call in calls) == [15, 25]
    assert (len(result.signal_refs), len(result.refs), len(result.execution_routes)) == (4, 4, 4)
    assert {ref.authority for ref in result.signal_refs} == {
        item.installation_ref for item in installations
    }


def test_signal_routes_use_explicit_product_scope_for_contracts_missing_from_date_query(tmp_path):
    from sources.LocalCNFutures.nautilus_catalog import _execution_contracts_for_routes
    from traderesearch_data.nautilus import (
        CatalogLoadRequest, CatalogStagingRequest, SignalCatalogRef,
    )

    signal = SignalCatalogRef(
        authority="Local", bundle_id="Local", member_id="LocalCNFuturesMIN1",
        series_ref="Product/Futures/CNFutures/_products/T.CFE/_series/secondary_raw",
        product_ref="Local/LocalCNFuturesMIN1@1/T.CFE/secondary_raw",
        source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
        instrument_id="SIG-T.CFFEX", catalog_dir=tmp_path / "signal",
        bar_type="SIG-T.CFFEX-1-MINUTE-LAST-EXTERNAL", price_basis="raw",
    )
    observations = [
        (signal, {"contract_uid": "CFFEX|F|T|2403"}),
        (signal, {"contract_uid": "CFFEX|F|T|2506"}),
    ]

    def request(execution_path):
        return CatalogLoadRequest(
            source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
            bundle_id="Local", bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
            member_id="LocalCNFuturesContractMIN1",
            related_members=("FieldHistory:market_rules:exchange",),
            staging_requests=(
                CatalogStagingRequest((signal.series_ref,), role="signal"),
                CatalogStagingRequest((execution_path,), role="execution"),
            ), start_utc="2024-01-01T00:00:00Z", end_utc="2025-01-01T00:00:00Z",
            start_ns=1, end_ns=2, target_root=tmp_path / "catalogs",
            signal_member_id="LocalCNFuturesMIN1",
        )

    candidates=("CFFEX|F|T|2403", "CFFEX|F|T|2406")
    product_path="Product/Futures/CNFutures/_products/T.CFE"
    assert _execution_contracts_for_routes(request(product_path),observations,candidates) == (
        "CFFEX|F|T|2403", "CFFEX|F|T|2506",
    )
    with pytest.raises(ValueError, match="outside the frozen execution scope"):
        _execution_contracts_for_routes(
            request("CFFEX|F|T|2403"), observations, ("CFFEX|F|T|2403",),
        )
    with pytest.raises(ValueError, match="outside the frozen execution scope"):
        _execution_contracts_for_routes(
            request("Product/FuturesContract/CNFuturesContract/_products/CFFEX|F|T|2403"),
            observations, ("CFFEX|F|T|2403",),
        )
    from dataclasses import replace
    physical_path = "Product/FuturesContract/CNFuturesContract/_products/CFFEX|F|T|2403"
    physical_signal = replace(signal, source_product_ref=physical_path)
    with pytest.raises(ValueError, match="outside the frozen execution scope"):
        _execution_contracts_for_routes(
            request(physical_path), [(physical_signal, {"contract_uid": "CFFEX|F|T|2506"})],
            ("CFFEX|F|T|2403",),
        )


def test_same_product_term_curves_keep_bundle_and_node_identity(tmp_path):
    from traderesearch_data.nautilus import CatalogSet, SignalCatalogRef, TermCurveCatalogRef

    fingerprint = "sha256:" + "c" * 64
    signals = []
    for index, (manager, node) in enumerate((("manager-a", "node-a"), ("manager-b", "node-b"))):
        installation = f"installation-{index}"
        product_ref = f"{installation}/Local@1/LocalCNFuturesMIN1/T.CFE::primary_raw"
        term = TermCurveCatalogRef(
            authority=installation, bundle_id="Local", bundle_version="1",
            bundle_fingerprint=fingerprint, signal_member_id="LocalCNFuturesMIN1",
            member_id="LocalCNFuturesContractDAY1",
            source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
            product_ref=product_ref, installation_ref=installation,
            manager_id=manager, node_id=node, source_revision="sha256:" + "d" * 64,
            catalog_dir=tmp_path / f"curve-{index}", columns=("CLOSE",),
            catalog_files=(("custom/data.parquet", "FactorTermCurveSnapshot", 1, "e" * 64),),
            count=1, first_available_ns=10, last_available_ns=10,
        )
        signals.append(SignalCatalogRef(
            authority=installation, bundle_id="Local", member_id="LocalCNFuturesMIN1",
            series_ref="Product/Futures/ContinuousSeries/_products/T.CFE::primary_raw",
            product_ref=product_ref,
            source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
            instrument_id=f"SIG{index}.CFFEX", catalog_dir=tmp_path / f"signal-{index}",
            bar_type=f"SIG{index}.CFFEX-1-MINUTE-LAST-EXTERNAL", price_basis="raw",
            bundle_version="1", bundle_fingerprint=fingerprint,
            source_manager_id=manager, source_node_id=node,
            source_installation_ref=installation, term_curve_catalog=term,
        ))

    catalogs = CatalogSet((), tuple(signals), ())

    assert len(catalogs.signal_refs) == 2
    assert {item.source_manager_id for item in catalogs.signal_refs} == {"manager-a", "manager-b"}
    assert {item.term_curve_catalog.node_id for item in catalogs.signal_refs} == {"node-a", "node-b"}
    assert len({item.term_curve_catalog.product_ref for item in catalogs.signal_refs}) == 2


def _physical_catalog_request(target, paths, *, frequency="MIN1", budget=None):
    from traderesearch_data.nautilus import CatalogLoadRequest, CatalogStagingRequest

    start_utc, end_utc = "2024-01-02T00:00:00Z", "2024-01-03T00:00:00Z"
    member = f"LocalCNFuturesContract{frequency}"
    return CatalogLoadRequest(
        source_key=member, frequency=frequency, bundle_id="Local", bundle_version="test",
        bundle_fingerprint="sha256:test", member_id=member,
        related_members=("FieldHistory:market_rules:exchange",),
        staging_requests=tuple(CatalogStagingRequest(tuple(item)) for item in paths),
        start_utc=start_utc, end_utc=end_utc, start_ns=_ns(start_utc), end_ns=_ns(end_utc),
        target_root=target, max_input_bars=budget,
    )


@pytest.mark.parametrize("selected", [
    "CFFEX|F|T|2403",
    "Product/Futures/CNFutures/_products/T.CFE",
    "Product/Futures/CNFutures/_products/T.CFE/_series/primary_adjusted",
])
def test_physical_staging_writes_each_frozen_contract(monkeypatch, tmp_path, selected):
    from types import SimpleNamespace
    from sources.LocalCNFutures import nautilus_catalog
    monkeypatch.setattr(nautilus_catalog, "_physical_lifecycle", lambda uid: {})

    parent = SimpleNamespace(
        name="T.CFE", alias="T.CFE",
        get_contract_list=lambda start, end: [
            {"uid": "CFFEX|F|T|2403", "start_ts": 1700611200000, "end_ts": 1708387200000},
        ],
    )
    product = SimpleNamespace(get_parent_product=lambda: parent)
    monkeypatch.setattr("sources.LocalCNFutures.CNFutures.get_all_futures", lambda: [parent])
    monkeypatch.setattr(nautilus_catalog, "find_catalog_contract", lambda uid: product)
    monkeypatch.setattr(nautilus_catalog, "instrument_fields",
                        lambda product: {"multiplier": 10000, "price_increment": 0.005,
                                         "long_margin_ratio": 0.02, "short_margin_ratio": 0.02,
                                         "trading_spec_source": "test"})
    monkeypatch.setattr(nautilus_catalog, "catalog_minute_contract_path",
                        lambda uid: "/data/T2403.parquet")
    monkeypatch.setattr(nautilus_catalog, "build_contract_spec",
                        lambda uid, **kwargs: SimpleNamespace(
                            activation_ns=1700611200000000000,
                            expiration_ns=1708473600000000000,
                        ))
    captured = {}
    calls = []
    def stage(source, target, **kwargs):
        calls.append(str(target))
        captured.update(source=source, target=str(target), **kwargs)
    monkeypatch.setattr(nautilus_catalog, "stage_contract_minute_catalog", stage)
    result = nautilus_catalog.stage_contract_catalogs(
        _physical_catalog_request(tmp_path, ([selected], [selected])),
    )
    assert result["CFFEX|F|T|2403"]["contract_uid"] == "CFFEX|F|T|2403"
    assert captured["target"].endswith("CFFEX_F_T_2403")
    assert captured["contract_uid"] == "CFFEX|F|T|2403"
    assert len(calls) == 1


def test_stage_run_spec_resolves_signal_member_from_the_same_bundle(monkeypatch, tmp_path):
    from dataclasses import replace
    from types import SimpleNamespace
    from server.services.nautilus_bridge import catalog_staging
    from sources.registry import installed_bundles
    installed = installed_bundles()[0]
    physical = next(item for item in installed.members if item.id == "LocalCNFuturesContractMIN1")
    physical = replace(physical, integrations=(
        ("nautilus_catalog", "example.catalog:stage"),
        ("nautilus_signal_member", "sources.LocalCNFutures.nautilus_catalog:signal_member_id"),
    ))
    bundle = replace(installed, members=tuple(
        physical if item.id == physical.id else item for item in installed.members
    ))
    monkeypatch.setattr(catalog_staging, "installed_bundles", lambda: (bundle,))
    captured = []
    def stage(request):
        captured.append(request)
        return "staged"
    real_import = catalog_staging.import_module
    def activate(name):
        if name == "example.catalog":
            return SimpleNamespace(stage=stage)
        return real_import(name)
    monkeypatch.setattr(catalog_staging, "import_module", activate)

    with pytest.raises(ValueError, match="signal staging requires typed"):
        catalog_staging.stage_run_spec_catalogs(
            staging_requests=[
                {"role": "signal", "paths": [
                    "Product/Futures/CNFutures/_products/T.CFE/_series/primary_raw",
                ]},
                {"role": "execution", "paths": ["CFFEX|F|T|2403"]},
            ],
            source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
            start_utc="2024-01-02T00:00:00Z", end_utc="2024-01-03T00:00:00Z",
            target_root=tmp_path,
        )
    assert len(captured) == 1
    assert captured[0].signal_member_id == "LocalCNFuturesMIN1"
    assert not hasattr(captured[0], "continuous_adjustment_policy")


def test_source_staging_spends_one_frozen_budget_across_products(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from sources.LocalCNFutures import nautilus_catalog
    monkeypatch.setattr(nautilus_catalog, "_physical_lifecycle", lambda uid: {})

    contracts = [f'CFFEX|F|{code}|2403' for code in ('T', 'TL')]
    parent = SimpleNamespace(get_contract_list=lambda start, end: [
        {'uid': uid, 'start_ts': 1700611200000, 'end_ts': 1708387200000} for uid in contracts])
    product = SimpleNamespace(get_parent_product=lambda: parent)
    monkeypatch.setattr(nautilus_catalog, 'find_catalog_contract', lambda uid: product)
    monkeypatch.setattr(nautilus_catalog, 'instrument_fields', lambda product: {
        'multiplier': 10000, 'price_increment': .005})
    monkeypatch.setattr(nautilus_catalog, 'catalog_minute_contract_path', lambda *args: '/data/source.parquet')
    monkeypatch.setattr(nautilus_catalog, 'build_contract_spec', lambda *args, **kwargs:
                        SimpleNamespace(activation_ns=1700611200000000000, expiration_ns=1708473600000000000))
    budgets = []
    def stage(_source, target, **kwargs):
        budgets.append(kwargs['max_bars'])
        count = 4
        if count > kwargs['max_bars']: raise ValueError('selected window exceeds explicit max_bars budget')
        target.mkdir()
        (target / 'receipt').write_text('staged')
        return SimpleNamespace(selected_count=count)
    monkeypatch.setattr(nautilus_catalog, 'stage_contract_minute_catalog', stage)
    unrelated = tmp_path / 'unrelated'
    unrelated.mkdir()
    (unrelated / 'receipt').write_text('preserve')
    with pytest.raises(ValueError, match='max_bars budget'):
        nautilus_catalog.stage_contract_catalogs(_physical_catalog_request(tmp_path, (contracts,), budget=7))
    assert budgets == [7, 3]
    assert not (tmp_path / 'CFFEX_F_T_2403').exists()
    assert (unrelated / 'receipt').read_text() == 'preserve'
    budgets.clear()
    assert set(nautilus_catalog.stage_contract_catalogs(
        _physical_catalog_request(tmp_path, (contracts,), budget=8),
    )) == set(contracts)
    assert budgets == [8, 4]
    assert (tmp_path / 'CFFEX_F_T_2403' / 'receipt').exists()
    assert (tmp_path / 'CFFEX_F_TL_2403' / 'receipt').exists()


def test_physical_diagnostics_stage_multiple_contracts_without_the_legacy_runspec_adapter(monkeypatch, tmp_path):
    import pytest
    from types import SimpleNamespace
    from server.services.nautilus_bridge import catalog_staging
    from sources.LocalCNFutures import nautilus_catalog
    monkeypatch.setattr(nautilus_catalog, "_physical_lifecycle", lambda uid: {})

    rows = [
        {"uid": "CFFEX|F|T|2403", "start_ts": 1700611200000, "end_ts": 1708387200000},
        {"uid": "CFFEX|F|T|2406", "start_ts": 1700611200000, "end_ts": 1717171200000},
    ]
    product = SimpleNamespace(get_parent_product=lambda: SimpleNamespace(
        get_contract_list=lambda start, end: rows,
    ))
    calls = []
    monkeypatch.setattr(nautilus_catalog, "find_catalog_contract", lambda uid: product)
    monkeypatch.setattr(nautilus_catalog, "instrument_fields",
                        lambda product: {"multiplier": 10000, "price_increment": 0.005,
                                         "long_margin_ratio": 0.02, "short_margin_ratio": 0.02,
                                         "trading_spec_source": "test"})
    monkeypatch.setattr(nautilus_catalog, "catalog_minute_contract_path",
                        lambda uid: f"/data/{uid.rsplit('|', 1)[-1]}.parquet")
    monkeypatch.setattr(nautilus_catalog, "build_contract_spec",
                        lambda uid, **kwargs: SimpleNamespace(
                            activation_ns=1700611200000000000,
                            expiration_ns=1708473600000000000,
                        ))
    monkeypatch.setattr(nautilus_catalog, "stage_contract_minute_catalog",
                        lambda source, target, **kwargs: calls.append(str(target)))
    with pytest.raises(ValueError, match="requires signal and physical execution paths"):
        catalog_staging.stage_run_spec_catalogs(
            staging_requests=[{"paths": [row["uid"] for row in rows]}],
            source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
            start_utc="2024-01-02T00:00:00Z", end_utc="2024-01-03T00:00:00Z",
            target_root=tmp_path,
        )
    assert len(calls) == 0

    from traderesearch_data.nautilus import CatalogLoadRequest, CatalogStagingRequest

    uids = tuple(row["uid"] for row in rows)
    budgets = []

    def stage(_source, target, **kwargs):
        budgets.append(kwargs["max_bars"])
        target.mkdir()
        return SimpleNamespace(selected_count=3)

    monkeypatch.setattr(nautilus_catalog, "stage_contract_minute_catalog", stage)
    request = CatalogLoadRequest(
        source_key="LocalCNFuturesContractMIN1",
        frequency="MIN1",
        bundle_id="Local",
        bundle_version="test",
        bundle_fingerprint="sha256:test",
        member_id="LocalCNFuturesContractMIN1",
        related_members=("FieldHistory:market_rules:exchange",),
        staging_requests=(CatalogStagingRequest(uids), CatalogStagingRequest(uids[:1])),
        start_utc="2024-01-02T00:00:00Z",
        end_utc="2024-01-03T00:00:00Z",
        start_ns=_ns("2024-01-02T00:00:00Z"),
        end_ns=_ns("2024-01-03T00:00:00Z"),
        target_root=tmp_path,
        max_input_bars=6,
    )
    staged = nautilus_catalog.stage_contract_catalogs(request)
    assert tuple(staged) == uids
    assert [staged[uid]["contract_uid"] for uid in uids] == list(uids)
    assert budgets == [6, 3]


def test_physical_staging_dispatches_day1_reader(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from sources.LocalCNFutures import nautilus_catalog
    monkeypatch.setattr(nautilus_catalog, "_physical_lifecycle", lambda uid: {})

    parent = SimpleNamespace(
        name="T.SHFE", alias="T.SHFE",
        trading_day_sessions="09:00-11:30,13:30-15:00",
        trading_day_close_time="15:00",
        get_term_structure_path=lambda: "/data/term.parquet",
        get_contract_list=lambda start, end: [
            {"uid": "CFFEX|F|T|2403", "start_ts": 1700611200000, "end_ts": 1708387200000},
        ],
    )
    product = SimpleNamespace(get_parent_product=lambda: parent)
    captured = {}
    monkeypatch.setattr(nautilus_catalog, "find_catalog_contract", lambda uid: product)
    monkeypatch.setattr(nautilus_catalog, "instrument_fields",
                        lambda product: {"multiplier": 10000, "price_increment": 0.005,
                                         "long_margin_ratio": 0.02, "short_margin_ratio": 0.02,
                                         "trading_spec_source": "test"})
    monkeypatch.setattr(nautilus_catalog, "build_contract_spec",
                        lambda uid, **kwargs: SimpleNamespace(
                            activation_ns=1700611200000000000,
                            expiration_ns=1708473600000000000,
                        ))
    def stage_daily(source, target, **kwargs):
        captured.update(source=str(source), target=str(target), **kwargs)
    monkeypatch.setattr(nautilus_catalog, "stage_contract_daily_catalog", stage_daily)
    result = nautilus_catalog.stage_contract_catalogs(
        _physical_catalog_request(tmp_path, (("CFFEX|F|T|2403",),), frequency="DAY1"),
    )
    assert result["CFFEX|F|T|2403"]["contract_uid"] == "CFFEX|F|T|2403"
    from datetime import date
    assert captured["source"] == "/data/term.parquet"
    assert captured["product_codes"] == {"T.SHFE"}
    open_dt, close_dt = captured["session_for_day"](date(2024, 1, 2))
    assert (open_dt.hour, open_dt.minute) == (9, 0)
    assert (close_dt.hour, close_dt.minute) == (15, 0)


def test_build_contract_spec_validates_bundle_supplied_native_margin():
    import pytest
    from sources.LocalCNFutures import nautilus_catalog
    row = {"start_ts": 1700611200000, "end_ts": 1708387200000}
    base = {"multiplier": 10000, "price_increment": 0.005,
            "margin_init": 0.02, "margin_maint": 0.02, "trading_spec_source": "test"}
    for field in ("margin_init", "margin_maint"):
        for invalid in (None, "bad", float("inf"), float("nan"), "-Infinity", -0.02):
            with pytest.raises(ValueError):
                nautilus_catalog.build_contract_spec(
                    "CFFEX|F|T|2403", product=object(), contract_row=row,
                    spec_fields={**base, field: invalid},
                    source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
                )


def test_market_member_must_declare_related_history_member(tmp_path):
    from dataclasses import replace
    from sources.LocalCNFutures import nautilus_catalog

    request = _physical_catalog_request(tmp_path, (("CFFEX|F|T|2403",),))
    with pytest.raises(ValueError, match="does not declare its historical rules member"):
        nautilus_catalog.stage_contract_catalogs(replace(request, related_members=()))


def test_empty_catalog_request_fails_before_activation(monkeypatch, tmp_path):
    import pytest
    from server.services.nautilus_bridge import catalog_staging
    from sources.registry import installed_bundles

    bundle = installed_bundles()[0]
    monkeypatch.setattr(catalog_staging, "installed_bundles", lambda: (bundle,))
    monkeypatch.setattr(catalog_staging, "import_module",
                        lambda name: pytest.fail("empty request activated source"))
    with pytest.raises(ValueError, match="no members"):
        catalog_staging.stage_run_spec_catalogs(
            staging_requests=[], source_key="LocalCNFuturesContractMIN1",
            frequency="MIN1", start_utc="2024-01-02T00:00:00Z",
            end_utc="2024-01-03T00:00:00Z", target_root=tmp_path,
        )


def _bundle_with_loader():
    from dataclasses import replace
    from sources.registry import installed_bundles
    bundle = installed_bundles()[0]
    member = next(item for item in bundle.members if item.id == "LocalCNFuturesContractMIN1")
    member = replace(member, id="ExampleRates", frequency="MIN15",
                     related_members=(),
                     integrations=(
                         ("nautilus_catalog", "external_rates.catalog:stage"),
                         ("nautilus_signal_member", "external_rates.catalog:signal_member"),
                     ))
    signal = replace(member, id="ExampleRatesSignal", integrations=())
    return replace(bundle, bundle_id="external", members=(member, signal))


def test_staging_dispatches_source_owned_non_cn_loader(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from server.services.nautilus_bridge import catalog_staging
    import json
    from traderesearch_data.nautilus import (
        CatalogHistoryRequirement, CatalogMemberRef, CatalogSet, ExecutionRouteRef,
        SignalCatalogRef,
    )
    bundle = _bundle_with_loader()
    monkeypatch.setattr(catalog_staging, "installed_bundles", lambda: (bundle,))
    captured = []
    physical = CatalogMemberRef(
        "external", "external", "ExampleRates", "neutral:rate", "neutral:rate",
        "neutral:rate", tmp_path, "physical",
    )
    signal = SignalCatalogRef(
        "external", "external", "ExampleRatesSignal", "neutral:rate:signal",
        "neutral:rate", "neutral:rate", "rates.signal", tmp_path, "signal", "raw",
    )
    route = ExecutionRouteRef(signal, physical, 1, 1, "rates-map", "source_timestamp")
    result = CatalogSet((physical,), (signal,), (route,))
    for name, count in (("factor_tester_catalog_receipt.json", 1000),
                        ("factor_tester_signal_catalog_receipt.json", 234)):
        (tmp_path / name).write_text(json.dumps({"selected_count": count}))
    def stage(request):
        captured.append(request)
        return result
    def activate(name):
        assert name == "external_rates.catalog"
        return SimpleNamespace(stage=stage, signal_member=lambda: "ExampleRatesSignal")
    monkeypatch.setattr(catalog_staging, "import_module", activate)
    requests = [{"role": role, "paths": ["neutral:rate"]} for role in ("signal", "execution")]
    actual = catalog_staging.stage_run_spec_catalogs(
        staging_requests=requests, source_key="ExampleRates", frequency="MIN15",
        start_utc="2024-01-02T00:00:00Z", end_utc="2024-01-03T00:00:00Z",
        target_root=tmp_path, max_input_bars=1234,
        performance_start_utc="2024-01-02T06:00:00Z",
        history_requirement={"combined": {
            "source_bars": 4, "trading_days": 2, "elapsed_ns": 0,
            "full_partitions": 1, "blockers": [],
        }})
    assert actual is result
    assert catalog_staging._group_bar_count(actual) == 1234
    assert len(captured) == 1
    from dataclasses import FrozenInstanceError
    from traderesearch_data.nautilus import CatalogLoadRequest

    assert isinstance(captured[0], CatalogLoadRequest)
    with pytest.raises(FrozenInstanceError):
        captured[0].source_key = "other"
    assert captured[0].staging_requests[0].paths == ("neutral:rate",)
    assert captured[0].start_ns == 1704153600000000000
    assert captured[0].target_root is tmp_path
    assert captured[0].max_input_bars == 1234
    assert captured[0].frequency == "MIN15"
    assert captured[0].related_members == ()
    assert captured[0].bundle_id == "external"
    assert captured[0].member_id == "ExampleRates"
    assert captured[0].bundle_fingerprint.startswith("sha256:")
    assert captured[0].performance_start_ns == 1704175200000000000
    assert captured[0].history_requirement == CatalogHistoryRequirement(
        source_bars=4, trading_days=2, elapsed_ns=0, full_partitions=1,
    )


def test_invalid_source_selection_never_activates_or_creates_catalog(monkeypatch, tmp_path):
    from dataclasses import replace
    import pytest
    from server.services.nautilus_bridge import catalog_staging
    bundle = _bundle_with_loader()
    member = bundle.members[0]
    inventories = [
        (), (bundle, bundle), (replace(bundle, execution_location="client"),),
        (replace(bundle, members=(replace(member, kind="historical_rules"),)),),
        (replace(bundle, members=(replace(member, frequency="DAY1"),)),),
        (replace(bundle, members=(replace(member, data_type="trade_tick"),)),),
        (replace(bundle, members=(replace(member, integrations=()),)),),
    ]
    monkeypatch.setattr(catalog_staging, "import_module",
                        lambda name: pytest.fail("invalid selection activated source"))
    target = tmp_path / "not-created"
    for inventory in inventories:
        monkeypatch.setattr(catalog_staging, "installed_bundles", lambda: inventory)
        with pytest.raises(ValueError):
            catalog_staging.stage_run_spec_catalogs(
                staging_requests=[{"role": role, "paths": ["neutral:rate"]}
                                  for role in ("signal", "execution")],
                source_key="ExampleRates", frequency="MIN15",
                start_utc="2024-01-02T00:00:00Z", end_utc="2024-01-03T00:00:00Z",
                target_root=target)
        assert not target.exists()


def test_importing_staging_does_not_load_concrete_sources():
    import subprocess
    import sys
    from pathlib import Path
    code = """
import sys
from server.services.nautilus_bridge.catalog_staging import stage_run_spec_catalogs
assert 'server.services.product_catalog' not in sys.modules
assert 'server.services.nautilus_bridge.market_data' not in sys.modules
assert not any(name.startswith(('tools.', 'sources.LocalCNFutures', 'nautilus_trader.')) for name in sys.modules)
"""
    subprocess.run([sys.executable, "-S", "-c", code], check=True, capture_output=True,
                   cwd=Path(__file__).resolve().parents[2], text=True)


def test_day1_session_starts_at_previous_night_trading_day():
    from datetime import date
    from types import SimpleNamespace
    from sources.LocalCNFutures.nautilus_catalog import _session_for_day

    product = SimpleNamespace(
        trading_day_sessions="09:00-11:30,13:30-15:00",
        night_session="21:00-02:30",
        trading_day_close_time="15:00",
    )
    session = _session_for_day(product, {date(2024, 1, 2): date(2024, 1, 1)})
    open_dt, close_dt = session(date(2024, 1, 2))
    assert (open_dt.year, open_dt.month, open_dt.day, open_dt.hour, open_dt.minute) == (
        2024, 1, 1, 21, 0,
    )
    assert (close_dt.day, close_dt.hour, close_dt.minute) == (2, 15, 0)


def test_bundle_native_margin_fields_reach_instrument_unchanged(monkeypatch):
    from decimal import Decimal
    from types import SimpleNamespace
    from tests.nautilus_runtime import require_nautilus
    from tests.nautilus_source_fixture import resolved_contract_minute_source
    from sources.LocalCNFutures import nautilus_catalog
    from server.services.nautilus_bridge.market_data import to_nautilus_instrument

    require_nautilus()
    resolved = resolved_contract_minute_source()
    monkeypatch.setattr(nautilus_catalog, "from_server_sources",
                        lambda: SimpleNamespace(resolve=lambda *args, **kwargs: resolved))
    # Bundle-provided native fields must not be recomputed by the bridge.
    fields = {"price_increment": "0.005", "multiplier": "10000",
              "margin_init": "0.025", "margin_maint": "0.02",
              "min_quantity": "2.0", "max_quantity": "20",
              "trading_spec_source": "synthetic test fixture"}
    spec = nautilus_catalog.build_contract_spec(
        "CFFEX|F|T|2403", product=object(),
        contract_row={"start_ts": 1700611200000, "end_ts": 1708387200000},
        spec_fields=fields, source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
    )
    instrument = to_nautilus_instrument(spec)
    assert instrument.margin_init == Decimal("0.025")
    assert instrument.margin_maint == Decimal("0.02")
    assert str(instrument.min_quantity) == "2"
    assert str(instrument.max_quantity) == "20"


def test_bundle_resolves_products_once_per_run_and_uses_actual_run_window(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from traderesearch_data.nautilus import CatalogLoadRequest, CatalogStagingRequest
    from sources.LocalCNFutures import CNFutures as source
    from sources.LocalCNFutures.nautilus_catalog import _contract_requests
    calls = []
    available = ["CFFEX|F|T|2403"]
    def contracts(start, end):
        calls.append((start, end))
        return [{"uid": uid} for uid in available]
    monkeypatch.setattr(source, "get_all_futures", lambda: [SimpleNamespace(
        name="T.CFE", alias="T.CFE", get_contract_list=contracts)])
    path = "Product/Futures/CNFutures/_products/T.CFE"
    request = CatalogLoadRequest(
        source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
        bundle_id="Local", bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesContractMIN1",
        related_members=("FieldHistory:market_rules:exchange",),
        staging_requests=(CatalogStagingRequest((path,)), CatalogStagingRequest((path,))),
        start_utc="2024-01-02T00:00:00Z", end_utc="2024-02-03T00:00:00Z",
        start_ns=1704153600000000000, end_ns=1706918400000000000, target_root=tmp_path)
    selections = _contract_requests(request)
    assert [item.paths for item in selections] == [("CFFEX|F|T|2403",)] * 2
    assert calls == [("2024-01-02", "2024-02-03")]
    available[:] = ["CFFEX|F|T|2406"]
    assert _contract_requests(request)[0].paths == ("CFFEX|F|T|2406",)
    assert len(calls) == 2  # no stale expansion shared between executions


@pytest.mark.parametrize("uid", ["CFFEX|F|T|2403", "CFFEX|F|TL|2403"])
def test_physical_classifier_leaf_resolves_exact_uid_without_parent_scan(monkeypatch, tmp_path, uid):
    from sources.LocalCNFutures import CNFutures as source
    from sources.LocalCNFutures.nautilus_catalog import _contract_requests
    from traderesearch_data.nautilus import CatalogLoadRequest, CatalogStagingRequest
    monkeypatch.setattr(source, "get_all_futures", lambda: pytest.fail("physical selection must not scan parents"))
    path = "Product/FuturesContract/CNFuturesContract/_products/" + uid
    request = CatalogLoadRequest(
        source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
        bundle_id="Local", bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesContractMIN1", related_members=("FieldHistory:market_rules:exchange",),
        staging_requests=(CatalogStagingRequest((path, uid, path), role="execution"),),
        start_utc="2024-01-03T01:35:00Z", end_utc="2024-01-03T01:45:00Z",
        start_ns=1704245700000000000, end_ns=1704246300000000000, target_root=tmp_path,
    )
    assert _contract_requests(request) == (CatalogStagingRequest((uid,), role="execution"),)


@pytest.mark.parametrize("uid", ["", "../T2403", "UNKNOWN|F|T|2403", "CFFEX|O|T|2403", "CFFEX|F|T|2403/extra"])
def test_physical_classifier_leaf_keeps_strict_source_uid_validation(uid):
    from sources.LocalCNFutures.contract_files import classifier_contract_uid
    with pytest.raises(ValueError, match="unsupported LocalCNFutures contract UID"):
        classifier_contract_uid("Product/FuturesContract/CNFuturesContract/_products/" + uid)

def test_physical_lifecycle_uses_exchange_dates_and_local_timezone(monkeypatch):
    import pandas as pd
    from sources.LocalCNFutures.nautilus_catalog import _physical_lifecycle

    def read(**kwargs):
        assert kwargs == {"exchange": "CFFEX", "contract_code": "T2403", "readonly": True}
        return pd.DataFrame([{
            "list_date": "2023-06-12", "last_trading_date": "2024-03-08",
            "source_function": "futures_contract_info_cffex",
        }])

    monkeypatch.setattr("sources.ContractLifecycle.lifecycle.read_contract_lifecycle", read)
    row = _physical_lifecycle("CFFEX|F|T|2403")
    assert row["start_ts"] * 1_000_000 == _ns("2023-06-11T16:00:00Z")
    assert row["expiration_exclusive_ts"] * 1_000_000 == _ns("2024-03-08T16:00:00Z")
