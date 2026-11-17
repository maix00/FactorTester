"""Local input sharing and actual native engine equivalence; no server jobs."""
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from traderesearch_data.shared_cache import CacheScope, SharedColumnarCache
from server.services.nautilus_bridge.replay import shared_inputs


@pytest.fixture(autouse=True)
def isolated_host_cache(tmp_path, monkeypatch):
    monkeypatch.setenv('TR_SHARED_DATA_CACHE_ROOT', str(tmp_path/'host-cache'))


def test_handles_share_python_buffers_without_python_batch_decode(tmp_path, monkeypatch):
    cache = SharedColumnarCache(tmp_path/'cache', CacheScope('server','test','platform','local'))
    path = tmp_path/'events.parquet'
    schema = pa.schema([('value',pa.int64())], metadata={b'type_name':b'Bar'})
    pq.write_table(pa.Table.from_arrays([pa.array([1,2,3])], schema=schema),path)
    receipt = {'catalog_files':[{'path':path.name}]}
    monkeypatch.setattr(shared_inputs, 'host_input_cache', lambda: cache)
    expected = list(cache.iter_parquet_batches(path, columns=['value']))
    publications = {p.name:p.stat().st_ino for p in cache.root.glob('*.arrow')}
    opened = list()
    # Warm native handle reads must not reconstruct IPC batches in Python.
    monkeypatch.setattr(pa.ipc, 'open_file', lambda *_: pytest.fail('unexpected Python IPC decode'))
    for handle in shared_inputs.catalog_input_handles(tmp_path, receipt, 'Bar'):
        opened.append(handle)
        assert not handle.closed
    assert all(handle.closed for handle in opened)
    assert {p.name:p.stat().st_ino for p in cache.root.glob('*.arrow')} == publications
    assert expected[0].column('value').to_pylist() == [1,2,3]


def test_catalog_handle_source_rejects_escape_and_missing_type(tmp_path):
    folder = tmp_path/'catalog'; folder.mkdir()
    pq.write_table(pa.table({'value':[1]}), tmp_path/'other.parquet')
    with pytest.raises(ValueError, match='escapes'):
        list(shared_inputs.catalog_input_handles(folder,
            {'catalog_files':[{'path':'../other.parquet'}]},'Bar'))
    with pytest.raises(ValueError, match='no frozen'):
        list(shared_inputs.catalog_input_handles(folder, {'catalog_files':[]},'Bar'))


@pytest.mark.parametrize("reverse_counts", [False, True])
def test_source_counters_follow_native_config_order_with_two_settlements(tmp_path, reverse_counts):
    from types import SimpleNamespace

    from nautilus_trader.model import InstrumentClose, InstrumentCloseType, InstrumentId, Price
    from nautilus_trader.persistence import ParquetDataCatalog
    from server.services.nautilus_bridge.replay.catalog_replay import replay_catalog_batches

    rows = []
    for code, bar_count, close_count in (("T", 8, 1), ("TL", 7, 2)):
        folder = tmp_path / code
        folder.mkdir()
        catalog = ParquetDataCatalog(str(folder))
        instrument_id = f"{code}2403.CFFEX"
        contract_uid = f"CFFEX|F|{code}|2403"
        close_times = list(range(9, 9 + close_count))
        close_path = folder / catalog.write_instrument_closes([
            InstrumentClose(
                InstrumentId.from_str(instrument_id), Price.from_str("103"),
                InstrumentCloseType.DAILY_SETTLEMENT, timestamp, timestamp,
            )
            for timestamp in close_times
        ])
        receipt = {
            "instrument_id": instrument_id,
            "bar_type": f"{instrument_id}-1-MINUTE-LAST-EXTERNAL",
            "selected_count": bar_count,
            "first_available_ns": 1,
            "last_available_ns": bar_count,
            "contract_uid": contract_uid,
            "catalog_files": [{
                "path": close_path.relative_to(folder).as_posix(),
                "type_name": "InstrumentClose",
            }],
            "settlement_input": {"source_sha256": "a" * 64, "rule_set_ref": "fixture:rules"},
            "settlement_records": [{
                "event_ns": timestamp, "contract_uid": contract_uid,
                "trading_day": f"2024-01-{2 + index:02d}", "settlement_price": "103",
            } for index, timestamp in enumerate(close_times)],
        }
        rows.append((folder, catalog, receipt, SimpleNamespace(id=instrument_id)))

    def run_catalogs(**options):
        assert options["end"] == 11
        bar_counts = [8, 7]
        if reverse_counts:
            bar_counts.reverse()
        return 18, 4, 8, [*bar_counts, 1, 2]

    engine = SimpleNamespace(
        run_catalogs=run_catalogs,
        iteration=18,
        get_result=lambda: pytest.fail("replay validation must not materialize BacktestResult"),
    )
    options = {
        "max_input_bars": 15,
        "daily_settlement_instrument_ids": ("T2403.CFFEX", "TL2403.CFFEX"),
    }
    if reverse_counts:
        with pytest.raises(ValueError, match="native per-source replay counts differ"):
            replay_catalog_batches(engine, rows, **options)
    else:
        result = replay_catalog_batches(engine, rows, **options)
        assert (result["bars"], result["settlements"]) == (15, 3)


def test_actual_shared_replay_matches_catalog_engine(tmp_path, monkeypatch):
    import json
    from nautilus_trader import _libnautilus as native
    assert callable(getattr(native,'replay_shared_inputs',None)), 'rebuild composed Nautilus extension'
    from tests.nautilus_catalog_fixture import stage_real_contract_catalog
    from tests.server.test_nautilus_bridge_factor_stream import _engine
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input, replay_catalog_batches
    from server.services.nautilus_bridge.replay.factor_planning import _compile_frozen_roots, _source_frequency
    from tools.factors.adapters.alpha.columns import CLOSE
    cache = SharedColumnarCache(tmp_path/'cache', CacheScope('server','test','platform','local'))
    monkeypatch.setattr(shared_inputs, 'host_input_cache', lambda: cache)
    rows = []
    for code, month in [('T','2403'),('TL','2406')]:
        folder = tmp_path/code; folder.mkdir()
        rows.append(_load_input(stage_real_contract_catalog(folder,code=code,month=month,count=8)))
    results = []
    rss_high_water = []
    products = ['T','TL']
    plan, _ = _compile_frozen_roots(
        {"fixture": CLOSE.rolling(2).semantics(min_periods=1).mean()},
        tuple(products), None, source_freq=_source_frequency(dict(zip(products, rows))),
        factor_mode="incremental",
    )
    for transport in ['catalog','shared','shared']:
        # The 10,000 contract multiplier makes one T/TL lot close to the
        # default 1m account notional; fund the parity run above one lot so
        # the fill assertion tests transport parity rather than account sizing.
        engine = _engine(rows, starting_balance="10000000 CNY")
        try:
            runtime = native.attach_factor_family(engine,json.dumps(plan),products,
                [row[2]['bar_type'] for row in rows],json.dumps([{
                    'strategy_id':'group-1','signal_output':0,'rule':{
                        'kind':'cross_sectional_group','split_count':2,'group_index':1}}]))
            result = replay_catalog_batches(engine,rows,max_input_bars=16,batch_minutes=1,
                                            input_transport=transport)
            assert result.pop("input_transport") == transport
            # Process high-water RSS accumulates across runs and is not a replay result.
            rss_high_water.append(result.pop("process_peak_rss_bytes"))
            runtime.ensure_success()
            fills = engine.generate_fills_report()
            fill_rows = [(str(row['instrument_id']),str(row['order_side']),str(row['last_qty']),str(row['last_px']))
                         for _,row in fills.iterrows()]
            results.append((result, engine.get_result().iterations, runtime.latest_output(0),fill_rows))
        finally:
            engine.dispose()
    assert results[0] == results[1] == results[2]
    assert rss_high_water == sorted(rss_high_water) and rss_high_water[0] > 0
    assert results[0][1] == 16
    assert results[0][3], 'actual strategy must trade'
    assert list(cache.root.glob('*.arrow'))


def test_actual_nautilus_replay_consumes_data_io_socket_handles(tmp_path, monkeypatch):
    import json
    import threading
    import time
    from uuid import uuid4
    from nautilus_trader import _libnautilus as native
    from server.data_io.service import DataIOService
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input, replay_catalog_batches
    from server.services.nautilus_bridge.replay.factor_planning import _compile_frozen_roots, _source_frequency
    from tests.nautilus_catalog_fixture import stage_real_contract_catalog
    from tests.server.test_nautilus_bridge_factor_stream import _engine
    from tools.factors.adapters.alpha.columns import CLOSE

    if not callable(getattr(native, 'replay_shared_inputs', None)):
        pytest.skip('requires the locally rebuilt composed Nautilus extension')
    cache = SharedColumnarCache(
        tmp_path / "cache", CacheScope("server", "test", "platform", "local"), consumers=2,
    )
    monkeypatch.setattr("traderesearch_data.shared_cache.host_input_cache", lambda: cache)
    rows = []
    for code, month in [('T','2403'),('TL','2406')]:
        folder = tmp_path/code; folder.mkdir()
        rows.append(_load_input(stage_real_contract_catalog(folder,code=code,month=month,count=8)))

    socket_path = Path('/tmp') / f"ft-dataio-{uuid4().hex[:8]}.sock"
    service = DataIOService(socket_path=socket_path, allowed_roots=[tmp_path],
                            cache_factory=lambda: cache, max_requests=1)
    server = service.bind()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    deadline = time.monotonic() + 2
    while not socket_path.exists() and time.monotonic() < deadline:
        time.sleep(0.005)
    monkeypatch.setenv('TR_DATA_IO_SOCKET_PATH', str(socket_path))
    products = ['T','TL']
    plan, _ = _compile_frozen_roots(
        {"fixture": CLOSE.rolling(2).semantics(min_periods=1).mean()},
        tuple(products), None, source_freq=_source_frequency(dict(zip(products, rows))),
        factor_mode="incremental",
    )
    engine = _engine(rows, starting_balance="10000000 CNY")
    try:
        runtime = native.attach_factor_family(engine,json.dumps(plan),products,
            [row[2]['bar_type'] for row in rows],json.dumps([{
                'strategy_id':'group-1','signal_output':0,'rule':{
                    'kind':'cross_sectional_group','split_count':2,'group_index':1}}]))
        result = replay_catalog_batches(engine,rows,max_input_bars=16,batch_minutes=1,
                                        input_transport='shared')
        runtime.ensure_success()
        assert result['bars'] == 16
        assert engine.get_result().iterations == 16
        assert not engine.generate_fills_report().empty
        assert len(list(cache.root.glob('*.arrow'))) >= 2
    finally:
        engine.dispose()
        server.shutdown()
        server.server_close()
        socket_path.unlink(missing_ok=True)
        thread.join(timeout=2)


def test_actual_shared_invalid_inputs_fail_before_loading():
    from nautilus_trader import _libnautilus as native
    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig
    from nautilus_trader.model import NautilusDataType
    assert callable(getattr(native,'replay_shared_inputs',None)), 'rebuild composed Nautilus extension'
    engine = BacktestEngine(config=BacktestEngineConfig(bypass_logging=True,run_analysis=False))
    try:
        with pytest.raises(RuntimeError, match='unsupported shared input'):
            native.replay_shared_inputs(engine,[(NautilusDataType.OrderBookDelta,iter([None]))],1,10,10)
        with pytest.raises(RuntimeError, match='chunk bounds'):
            native.replay_shared_inputs(engine,[(NautilusDataType.Bar,iter([None]))],0,10,10)
        with pytest.raises(RuntimeError, match='start must not follow end'):
            native.replay_shared_inputs(engine,[(NautilusDataType.Bar,iter([None]))],1,10,10,start=2,end=1)
        with pytest.raises(RuntimeError, match='byte budget'):
            native.replay_shared_inputs(engine,[(NautilusDataType.Bar,iter([None]))],1,10,10,max_input_batch_bytes=0)
        assert engine.get_result().iterations == 0
    finally:
        engine.dispose()
