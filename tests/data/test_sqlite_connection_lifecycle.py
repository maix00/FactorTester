"""Lifecycle contract for the shared SQLite connection helper."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tools.data.hub import DataHub, SQLiteStore
from tools.data.sqlite.db import connect_sqlite


def test_opening_sqlite_does_not_load_the_market_data_runtime(tmp_path) -> None:
    subprocess.run([
        sys.executable, "-c", """
import sys
from tools.data.sqlite.db import connect_sqlite

with connect_sqlite(sys.argv[1]) as connection:
    assert connection.execute("SELECT 1").fetchone()[0] == 1
assert "pandas" not in sys.modules
assert "tools.data.views" not in sys.modules
""", str(tmp_path / "lightweight.sqlite"),
    ], check=True, timeout=15)


def test_connect_sqlite_context_commits_then_closes(tmp_path) -> None:
    path = tmp_path / "lifecycle.sqlite"

    with connect_sqlite(path) as connection:
        connection.execute("CREATE TABLE values_table (value INTEGER)")
        connection.execute("INSERT INTO values_table VALUES (1)")

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connection.execute("SELECT 1")

    with connect_sqlite(path) as verifier:
        assert verifier.execute(
            "SELECT value FROM values_table"
        ).fetchone()["value"] == 1


def test_connect_sqlite_context_rolls_back_then_closes(tmp_path) -> None:
    path = tmp_path / "rollback.sqlite"
    connection = connect_sqlite(path)

    with pytest.raises(RuntimeError, match="rollback"):
        with connection:
            connection.execute("CREATE TABLE values_table (value INTEGER)")
            connection.execute("INSERT INTO values_table VALUES (1)")
            raise RuntimeError("rollback")

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connection.execute("SELECT 1")


def test_connect_sqlite_readonly_requires_existing_database_and_closes(tmp_path) -> None:
    path = tmp_path / "readonly.sqlite"
    with connect_sqlite(path) as writer:
        writer.execute("CREATE TABLE values_table (value INTEGER)")
        writer.execute("INSERT INTO values_table VALUES (7)")

    with connect_sqlite(path, readonly=True, timeout=5.0) as reader:
        assert reader.execute(
            "SELECT value FROM values_table"
        ).fetchone()["value"] == 7

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        reader.execute("SELECT 1")

    missing = tmp_path / "missing" / "readonly.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        connect_sqlite(missing, readonly=True)
    assert not missing.exists()


def test_data_hub_context_closes_store_connection(tmp_path) -> None:
    hub = object.__new__(DataHub)
    hub._sqlite_stores = {}
    path = tmp_path / "hub.sqlite"
    hub.register_sqlite_store(
        SQLiteStore(key="test", label="Test", path_getter=lambda: str(path))
    )

    with hub.connect_store("test") as connection:
        connection.execute("CREATE TABLE values_table (value INTEGER)")

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connection.execute("SELECT 1")


def test_production_code_uses_shared_sqlite_connection_factory() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    violations = []
    for root_name in ("server", "sources", "tools"):
        for path in (repo_root / root_name).rglob("*.py"):
            if path in {
                repo_root / "tools/data/sqlite/db.py",
                repo_root / "tools/cli/core/sqlite.py",
            }:
                continue
            # Release/build output is an ignored copy of source files, not
            # production code.  Do not report the same source violation twice
            # merely because a local packaging run left its staging tree.
            if "build" in path.relative_to(repo_root).parts:
                continue
            if "migrations" in path.relative_to(repo_root).parts:
                continue
            if "sqlite3.connect(" in path.read_text(encoding="utf-8"):
                violations.append(str(path.relative_to(repo_root)))

    assert violations == []


def test_dispatch_audit_operations_close_their_connections(tmp_path, monkeypatch):
    from server.jobs.dispatch.audit import append_audit, list_audit
    import tools.data.sqlite.db as factory
    original, opened = factory.sqlite3.connect, []
    def capture(*args, **kwargs):
        connection = original(*args, **kwargs)
        opened.append(connection)
        return connection
    monkeypatch.setattr(factory.sqlite3, 'connect', capture)
    path = tmp_path / 'audit.sqlite'
    append_audit(path, action='submit', actor='synthetic', job_id='job')
    assert list_audit(path)[0]['job_id'] == 'job'
    assert len(opened) == 2
    for connection in opened:
        with pytest.raises(sqlite3.ProgrammingError, match='closed'):
            connection.execute('SELECT 1')


def test_legacy_snapshot_closes_readonly_uri_connection(tmp_path, monkeypatch):
    from server.identity.keycloak_research import _AUTHORIZATION_TABLES, legacy_authorization_snapshot_sha256
    import tools.data.sqlite.db as factory
    # URI punctuation must refer to this exact existing snapshot, not another DB.
    path = tmp_path / 'legacy #snapshot?.sqlite'
    writer = sqlite3.connect(path)
    try:
        for table, columns, _order in _AUTHORIZATION_TABLES:
            writer.execute(f'CREATE TABLE {table} ({",".join(columns)})')
        writer.commit()
    finally:
        writer.close()
    original, opened = factory.sqlite3.connect, []
    def capture(*args, **kwargs):
        connection = original(*args, **kwargs)
        opened.append(connection)
        return connection
    monkeypatch.setattr(factory.sqlite3, 'connect', capture)
    assert len(legacy_authorization_snapshot_sha256(path)) == 64
    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        opened[0].execute('SELECT 1')


def test_shared_factory_preserves_unnamed_temporary_database_and_explicit_thread_owner(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import tools.data.sqlite.db as factory
    original, targets = factory.sqlite3.connect, []
    def capture(target, **kwargs):
        targets.append(target)
        return original(target, **kwargs)
    monkeypatch.setattr(factory.sqlite3, 'connect', capture)
    connection = connect_sqlite(None, timeout=5, check_same_thread=False)
    try:
        connection.execute('CREATE TABLE sample (value INTEGER)')
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(connection.execute, 'INSERT INTO sample VALUES (7)').result()
        assert connection.execute('SELECT value FROM sample').fetchone()[0] == 7
        assert targets == ['']  # SQLite temporary-file mode, never :memory: or '.'.
    finally:
        connection.close()
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        connection.execute('SELECT 1')
    with pytest.raises(ValueError, match='temporary database'):
        connect_sqlite(None, readonly=True)


def test_readonly_uri_preserves_literal_punctuation_and_refuses_mutation(tmp_path):
    path = tmp_path / '研究 #exact?.sqlite'
    with connect_sqlite(path) as writer:
        writer.execute('CREATE TABLE sample (value INTEGER)')
        writer.execute('INSERT INTO sample VALUES (9)')
    with connect_sqlite(path, readonly=True) as reader:
        assert reader.execute('SELECT value FROM sample').fetchone()[0] == 9
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            reader.execute('DELETE FROM sample')
    with connect_sqlite(path, readonly=True) as verifier:
        assert verifier.execute('SELECT value FROM sample').fetchone()[0] == 9


def test_writable_uri_connection_keeps_literal_filename_and_attaches_readonly(tmp_path):
    source = tmp_path / "source #?.sqlite"
    target = tmp_path / "target #?.sqlite"
    with connect_sqlite(source) as writer:
        writer.execute("CREATE TABLE sample(value INTEGER)")
        writer.execute("INSERT INTO sample VALUES(7)")
    with connect_sqlite(target, uri=True) as connection:
        connection.execute("CREATE TABLE receipt(value INTEGER)")
        connection.execute("ATTACH DATABASE ? AS source", (source.as_uri() + "?mode=ro",))
        assert connection.execute("SELECT value FROM source.sample").fetchone()[0] == 7
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("DELETE FROM source.sample")
    assert target.is_file()
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connection.execute("SELECT 1")
