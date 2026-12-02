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
