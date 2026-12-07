import hashlib
from pathlib import Path
import sqlite3

import pytest

from sources.LocalCNFutures.metadata_snapshot import TABLES, export_snapshot


def fixture(path, *, wal=False):
    db = sqlite3.connect(path)
    if wal:
        db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE src_local_cnfutures_discovered_products(product TEXT, captured_at TEXT);
        INSERT INTO src_local_cnfutures_discovered_products VALUES ('T.CFE', NULL);
        CREATE TABLE derived_artifact_coverage(product_name TEXT, artifact_key TEXT);
        INSERT INTO derived_artifact_coverage VALUES ('T.CFE', 'local-continuous');
        CREATE VIEW local_cnfutures_products AS
            SELECT d.product, d.captured_at FROM src_local_cnfutures_discovered_products d
            LEFT JOIN derived_artifact_coverage c ON c.product_name=d.product;
        CREATE TABLE src_contract_lifecycle(contract_uid TEXT, available_at TEXT);
        CREATE TABLE historical_field_values(product TEXT, value REAL, available_at TEXT);
        INSERT INTO historical_field_values VALUES ('T.CFE', 0.25, NULL);
        CREATE TABLE accounts(private_value TEXT);
        INSERT INTO accounts VALUES ('private account record must remain at its owner');
    """)
    db.commit()
    return db


@pytest.mark.parametrize("wal", [False, True])
def test_mixed_source_exports_only_source_tables_and_preserves_null_clocks(tmp_path, wal):
    source = tmp_path / "mixed.sqlite"
    writer = fixture(source, wal=wal)
    output = tmp_path / "owned" / "source.sqlite"
    try:
        original = source.read_bytes()
        result = export_snapshot(source, output)
        assert source.read_bytes() == original
        assert result["tables"] == dict(zip(TABLES, (1, 0, 1)))
        assert not result["historical_availability_claimed"]
        assert not result["lifecycle_rows_present"]
        assert result["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
        assert output.stat().st_mode & 0o777 == 0o400
        assert not any(Path(str(output) + s).exists() for s in ("-wal", "-shm", "-journal"))
        with sqlite3.connect(output.as_uri() + "?mode=ro", uri=True) as db:
            assert {r[0] for r in db.execute("SELECT name FROM sqlite_master")} == set(TABLES)
            assert db.execute("SELECT * FROM local_cnfutures_products").fetchall() == [("T.CFE", None)]
            assert db.execute("SELECT * FROM historical_field_values").fetchall() == [("T.CFE", .25, None)]
        assert writer.execute("SELECT count(*) FROM accounts").fetchone()[0] == 1
    finally:
        writer.close()


def test_missing_table_fails_without_publishing_or_leaving_temporary_files(tmp_path):
    source = tmp_path / "source.sqlite"
    db = fixture(source)
    with db:
        db.execute("DROP TABLE src_contract_lifecycle")
    db.close()
    output = tmp_path / "snapshot.sqlite"
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        export_snapshot(source, output)
    assert not output.exists()
    assert not list(tmp_path.glob(".source-metadata-*"))


def test_output_never_overwrites_source_or_existing_snapshot(tmp_path):
    source = tmp_path / "source.sqlite"
    fixture(source).close()
    with pytest.raises(FileExistsError):
        export_snapshot(source, source)
    output = tmp_path / "snapshot.sqlite"
    export_snapshot(source, output)
    before = output.read_bytes()
    with pytest.raises(FileExistsError):
        export_snapshot(source, output)
    assert output.read_bytes() == before


def test_row_budget_is_checked_before_publication(tmp_path):
    source = tmp_path / "source.sqlite"
    db = fixture(source)
    with db:
        db.execute("INSERT INTO historical_field_values VALUES ('TL.CFE', .5, NULL)")
    db.close()
    output = tmp_path / "snapshot.sqlite"
    with pytest.raises(ValueError, match="row budget"):
        export_snapshot(source, output, max_rows=1)
    assert not output.exists()
    assert not list(tmp_path.glob(".source-metadata-*"))


def test_oversized_metadata_value_is_rejected_within_memory_budget(tmp_path):
    source = tmp_path / "source.sqlite"
    db = fixture(source)
    with db:
        db.execute("UPDATE historical_field_values SET available_at=?", ("x" * (2 * 1024**2),))
    db.close()
    output = tmp_path / "snapshot.sqlite"
    with pytest.raises(sqlite3.DataError, match="too big"):
        export_snapshot(source, output)
    assert not output.exists()
    assert not list(tmp_path.glob(".source-metadata-*"))


@pytest.mark.parametrize("budget", [{"max_rows": 0}, {"max_bytes": 4097}, {"max_bytes": 4096}])
def test_invalid_or_exhausted_budget_leaves_no_output(tmp_path, budget):
    source = tmp_path / "source.sqlite"
    fixture(source).close()
    output = tmp_path / "snapshot.sqlite"
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        export_snapshot(source, output, **budget)
    assert not output.exists()
    assert not list(tmp_path.glob(".source-metadata-*"))


def test_export_connection_factory_honors_readonly_attached_source(tmp_path):
    from tools.data.sqlite.db import connect_sqlite

    source = tmp_path / "source.sqlite"
    writer = fixture(source)
    writer.close()
    with connect_sqlite(tmp_path / "snapshot.sqlite", timeout=5, uri=True) as connection:
        connection.execute("ATTACH DATABASE ? AS source", (source.as_uri() + "?mode=ro",))
        assert connection.execute("SELECT count(*) FROM source.accounts").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("DELETE FROM source.accounts")
