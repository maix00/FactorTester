from datetime import date, datetime
import hashlib
import sqlite3

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tests.benchmarks.audit_leomax_market_snapshot import audit, checked_path, roll_contracts


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(data), path)


def dataset(root):
    source = root / 'sources/LocalCNFutures'
    for symbol, month in [('T', '2403'), ('TL', '2406')]:
        frame = {'trade_time': [datetime(2024, 1, 2, 9, 31)], 'trading_day': [datetime(2024, 1, 2)],
                 'trade_timestamp': [1704159060000], 'contract_uid': [f'CFFEX|F|{symbol}|{month}'],
                 'instrument_id': [f'{symbol}{month}'], 'open_price': [100.], 'highest_price': [101.],
                 'lowest_price': [99.], 'close_price': [100.], 'volume': [10], 'open_interest': [100]}
        write(source / f'data_mink_product/CFFEX_F_{symbol}_{month}.parquet', frame)
        write(source / f'main_mink/{symbol}.CFE.parquet', frame)
    derived = root / 'derived_artifacts/LocalCNFutures'
    write(derived / 'roller_info.parquet', {'PRODUCT': ['T.CFE', 'TL.CFE'],
          'CONTRACT_UID': ['CFFEX|F|T|2403', 'CFFEX|F|TL|2406'],
          'STARTDATE': [date(2024, 1, 1)] * 2, 'ENDDATE': [date(2024, 3, 1)] * 2})
    write(derived / 'term_structure-listed_contracts.parquet', {'CONTRACT_UID': ['CFFEX|F|T|2403'], 'SETTLEMENT_PRICE': [100.]})
    (root / 'sqlite').mkdir()
    with sqlite3.connect(root / 'sqlite/unifieddata.sqlite') as db:
        db.execute('CREATE TABLE local_cnfutures_products (_product_name TEXT)')
        db.executemany('INSERT INTO local_cnfutures_products VALUES (?)', [('T.CFE',), ('TL.CFE',), ('private-not-selected',)])
        db.execute('CREATE TABLE accounts (secret TEXT)')
        db.execute("INSERT INTO accounts VALUES ('must-never-be-exported')")


def test_existing_layout_is_read_only_and_inventory_uses_current_source_owned_contract(tmp_path):
    dataset(tmp_path)
    before = {p.relative_to(tmp_path): hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob('*') if p.is_file()}
    result = audit(tmp_path)
    after = {p.relative_to(tmp_path): hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob('*') if p.is_file()}
    assert before == after
    assert result['physical_inventory']['counts'] == {'candidate': 2}
    assert len(result['selected_roll_contracts']) == 2
    assert 'BACKWARD_FACTOR' in result['roll']['missing_current_roll_columns']
    assert result['roll']['file_sha256']
    assert result['signals']['T']['file_sha256'] is None
    assert not result['replay_ready'] and not result['registered']
    assert result['public_metadata']['local_cnfutures_products']['selected_products'] == ['T.CFE', 'TL.CFE']
    assert 'must-never-be-exported' not in str(result) and 'accounts' not in str(result)


def test_roll_contract_count_is_bounded_before_source_inventory(tmp_path):
    path = tmp_path / 'roll.parquet'
    write(path, {'PRODUCT': ['T.CFE'] * 65, 'CONTRACT_UID': [f'CFFEX|F|T|{2400+i}' for i in range(65)],
                 'STARTDATE': [datetime(2024, 1, 1)] * 65, 'ENDDATE': [datetime(2024, 3, 1)] * 65})
    with pytest.raises(ValueError, match='contract count'):
        roll_contracts(path)


def test_root_escape_and_missing_contract_are_not_silently_repaired(tmp_path):
    root = tmp_path / 'market'
    root.mkdir()
    (tmp_path / 'outside').write_text('private')
    with pytest.raises(ValueError, match='escapes'):
        checked_path(root, '../outside')
    dataset(root)
    (root / 'sources/LocalCNFutures/data_mink_product/CFFEX_F_T_2403.parquet').unlink()
    result = audit(root)
    assert result['physical_inventory']['counts'] == {'missing': 1, 'candidate': 1}
    assert not result['replay_ready']


def test_immutable_sidecar_free_wal_header_reads_missing_tables_without_creating_them(tmp_path):
    from tests.benchmarks.audit_leomax_market_snapshot import metadata_summary
    path = tmp_path / 'old.sqlite'
    # Persist WAL mode in the header, then close/checkpoint: no active sidecars.
    with sqlite3.connect(path) as db:
        assert db.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
        db.execute('CREATE TABLE local_cnfutures_products (_product_name TEXT)')
        db.executemany('INSERT INTO local_cnfutures_products VALUES (?)', [('T.CFE',), ('TL.CFE',)])
    db.close()
    assert not any(tmp_path.glob('old.sqlite-*'))
    before = path.read_bytes()
    path.chmod(0o400)
    tmp_path.chmod(0o500)
    try:
        result = metadata_summary(path)
        assert result['snapshot_verified'] and result['query_mode'] == 'ro&immutable=1'
        assert result['state'] == 'blocked'
        assert result['local_cnfutures_products']['selected_products'] == ['T.CFE', 'TL.CFE']
        assert result['src_contract_lifecycle']['state'] == 'missing_table'
        assert result['historical_field_values']['state'] == 'missing_table'
        assert path.read_bytes() == before and not any(tmp_path.glob('old.sqlite-*'))
    finally:
        tmp_path.chmod(0o700)
        path.chmod(0o600)


@pytest.mark.parametrize('suffix', ['-wal', '-shm', '-journal'])
def test_any_sidecar_refuses_immutable_before_opening_sqlite(tmp_path, monkeypatch, suffix):
    from tests.benchmarks.audit_leomax_market_snapshot import metadata_summary
    path = tmp_path / 'data.sqlite'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE test (value TEXT)')
    db.close()
    (tmp_path / ('data.sqlite' + suffix)).touch()
    def forbidden(*args, **kwargs):
        pytest.fail('SQLite must not be opened when any sidecar exists')
    monkeypatch.setattr(sqlite3, 'connect', forbidden)
    assert metadata_summary(path)['blocking_reasons'] == ['sqlite_sidecar_present']


def test_sqlite_open_failure_keeps_completed_price_audit_and_marks_blocker(tmp_path, monkeypatch):
    dataset(tmp_path)
    def fail(*args, **kwargs):
        assert '?mode=ro&immutable=1' in args[0]
        raise sqlite3.OperationalError('unable to open database file')
    monkeypatch.setattr(sqlite3, 'connect', fail)
    result = audit(tmp_path)
    assert result['physical_inventory']['counts'] == {'candidate': 2}
    assert result['signals']['T']['rows'] == 1 and result['settlement']['rows'] == 1
    assert result['public_metadata']['state'] == 'blocked' and result['metadata_blocked']
    assert not result['public_metadata']['snapshot_verified']
    assert result['public_metadata']['price_audit_preserved']
    assert not result['replay_ready']


@pytest.mark.parametrize("change", ["hash", "sidecar"])
def test_changed_snapshot_or_new_sidecar_discards_unverified_metadata(tmp_path, monkeypatch, change):
    from tests.benchmarks import audit_leomax_market_snapshot as module
    dataset(tmp_path)
    path = tmp_path / 'sqlite/unifieddata.sqlite'
    original = module._metadata_snapshot
    calls = 0
    def changed(path):
        nonlocal calls
        calls += 1
        if calls == 2 and change == 'sidecar':
            path.with_name(path.name + '-wal').touch()
        stat, digest = original(path)
        return stat, digest if calls == 1 else '0' * 64
    monkeypatch.setattr(module, '_metadata_snapshot', changed)
    result = module.metadata_summary(path)
    assert result['state'] == 'blocked' and not result['snapshot_verified']
    assert result['metadata_observations_discarded']
    assert 'local_cnfutures_products' not in result
