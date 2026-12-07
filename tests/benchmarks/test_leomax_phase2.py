import json
from pathlib import Path
import sqlite3
import stat

import pytest

from tests.benchmarks.prepare_leomax_phase2 import initialize


def seed(path):
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE local_cnfutures_products (_product_name TEXT)')
        db.executemany('INSERT INTO local_cnfutures_products VALUES (?)', [('T.CFE',), ('TL.CFE',)])
        db.execute('CREATE TABLE factor_family_sources (ref TEXT)')
        db.execute('CREATE TABLE factor_family_source_metadata (ref TEXT)')


def test_initialization_is_offline_private_and_does_not_claim_market_or_service_acceptance(tmp_path):
    metadata, root = tmp_path / 'seed.sqlite', tmp_path / 'acceptance'
    seed(metadata)
    root.mkdir()
    report = initialize(root, metadata)
    assert report['runtime_memory_mib'] and sum(report['runtime_memory_mib'].values()) == 5808
    assert not any(report[field] for field in ('services_started', 'production_contacted', 'market_data_copied', 'replay_ready'))
    assert (root / 'metadata.sqlite').read_bytes() == metadata.read_bytes()
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert stat.S_IMODE((root / 'metadata.sqlite').stat().st_mode) == 0o600
    creds = json.loads((root / 'fixture/credentials.json').read_text())
    assert creds['password'] not in json.dumps(report)
    assert 'qualified_local_market_snapshot' in report['remaining_gates']
    before = (root / 'fixture/credentials.json').read_bytes()
    with pytest.raises(ValueError, match='empty private'):
        initialize(root, metadata)
    assert (root / 'fixture/credentials.json').read_bytes() == before


def test_reject_unrelated_metadata_before_writing_any_fixture(tmp_path):
    metadata, root = tmp_path / 'private.sqlite', tmp_path / 'acceptance'
    seed(metadata)
    with sqlite3.connect(metadata) as db:
        db.execute('CREATE TABLE accounts (secret TEXT)')
    root.mkdir()
    with pytest.raises(ValueError, match='unrelated tables'):
        initialize(root, metadata)
    assert list(root.iterdir()) == []
