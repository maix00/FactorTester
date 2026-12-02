from pathlib import Path
import json
import sqlite3
import pytest
from tests.benchmarks.export_leomax_metadata import export,LIFECYCLE_COLUMNS,RULE_COLUMNS
from tests.benchmarks.verify_leomax_factor_inputs import run


def test_public_supplement_exports_only_scoped_facts_with_provenance_and_qualifies_limits(tmp_path):
    source=tmp_path/'source.sqlite'
    with sqlite3.connect(source) as db:
        db.execute('CREATE TABLE src_contract_lifecycle ('+','.join('"'+c+'" TEXT' for c in LIFECYCLE_COLUMNS)+',raw_json TEXT)')
        for code in ['T2403','TL2403','PRIVATE']:
            row=dict.fromkeys(LIFECYCLE_COLUMNS,'recorded')
            row.update(exchange='CFFEX',product_code='TL' if code.startswith('TL') else 'T',contract_code=code)
            db.execute('INSERT INTO src_contract_lifecycle VALUES ('+','.join('?' for _ in range(len(LIFECYCLE_COLUMNS)+1))+')',[row[c] for c in LIFECYCLE_COLUMNS]+['must-not-copy-raw'])
        db.execute('CREATE TABLE historical_field_values ('+','.join('"'+c+'" TEXT' for c in RULE_COLUMNS)+',raw_note TEXT)')
        for instrument,day in [('T','2023-12-18'),('TL','2023-12-18'),('PRIVATE','2023-12-18'),('T','2025-01-01')]:
            row=dict.fromkeys(RULE_COLUMNS,'recorded');row.update(provider='Agent:CFFEX',instrument=instrument,effective_trading_day=day,field_name='OpenRatioByVolume')
            db.execute('INSERT INTO historical_field_values VALUES ('+','.join('?' for _ in range(len(RULE_COLUMNS)+1))+')',[row[c] for c in RULE_COLUMNS]+['must-not-copy-note'])
    target=tmp_path/'public.json'
    result=export(source,target)
    value=json.loads(target.read_text())
    assert result['lifecycle_rows']==result['rule_rows']==2
    assert not value['full_trading_qualified'] and not value['contains_market_data']
    assert 'PRIVATE' not in target.read_text() and 'must-not-copy' not in target.read_text()
    with pytest.raises(FileExistsError):export(source,target)


def test_real_local_factor_probe_runs_two_rust_paths_without_orders(tmp_path):
    root=Path('/Users/maxdeux/Documents/GTHT/data')
    if not (root/'sources/LocalCNFutures/main_mink/T.CFE.parquet').is_file():
        pytest.skip('real read-only Mac data not present; explicit LeoMax execution is separate')
    from sources.LocalCNFutures import nautilus_catalog
    from tests.benchmarks.verify_leomax_factor_inputs import bounded_input_cache
    with bounded_input_cache(tmp_path/'cache',scratch_root=tmp_path) as cache_receipt:
        result=run(root,tmp_path,nautilus_catalog)
    assert 0 < cache_receipt['retained_arrow_bytes'] <= 8*1024**2
    assert result['traces_equal'] and result['modes']['incremental']['bars']==60
    assert result['modes']['precomputed']['precompute_passes']==1
    assert all(value['orders']==0 for value in result['modes'].values())
    assert not result['trading_qualified'] and not result['realtime_adjustment_operator_tested']


def test_cache_configuration_uses_private_scratch_instead_of_readonly_home_or_market(tmp_path,monkeypatch):
    import os
    from traderesearch_data.shared_cache import host_input_cache
    from tests.benchmarks.verify_leomax_factor_inputs import bounded_input_cache
    monkeypatch.setenv('TR_SHARED_DATA_CACHE_ROOT','/shared-cache')
    previous=dict(os.environ)
    root=tmp_path/'private-cache'
    with bounded_input_cache(root,scratch_root=tmp_path) as receipt:
        cache=host_input_cache()
        assert cache.base==root and cache.max_bytes==8*1024**2 and cache.max_entry_bytes==1024**2
        assert cache.consumers==1 and cache.root.name
        assert receipt['write_probe_passed'] and receipt['scope']['owner']=='acceptance'
        assert '/.cache' not in str(cache.base)
    assert os.environ['TR_SHARED_DATA_CACHE_ROOT']=='/shared-cache'
    assert all(os.environ.get(k)==v for k,v in previous.items())
    assert receipt['retained_arrow_bytes']==0
    with pytest.raises(ValueError,match='private child'):
        with bounded_input_cache(tmp_path,scratch_root=tmp_path):pass


def test_mount_preflight_requires_readonly_market_and_real_writable_tmpfs():
    from tests.benchmarks.verify_leomax_factor_inputs import verify_fixture_mounts
    mountinfo='1 0 0:1 / / ro - overlay overlay rw\n2 1 0:2 / /shared-cache ro - virtiofs host rw\n3 1 0:3 / /tmp rw - tmpfs tmpfs rw,size=65536k\n'
    assert verify_fixture_mounts(mountinfo)['root_readonly']
    for changed in [mountinfo.replace('/ / ro','/ / rw'),mountinfo.replace('/shared-cache ro','/shared-cache rw'),mountinfo.replace('/tmp rw','/tmp ro'),mountinfo.replace('- tmpfs','- ext4')]:
        with pytest.raises(ValueError,match='mounts required'):verify_fixture_mounts(changed)
