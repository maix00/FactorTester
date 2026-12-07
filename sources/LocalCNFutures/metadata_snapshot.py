"""Explicit bounded source metadata export; never clone the mixed application DB.

The output is a derivative read view. It preserves source clocks and missing
lifecycle rows, and is not another authority or evidence of historical availability.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from tools.data.sqlite.db import connect_sqlite

TABLES = ("local_cnfutures_products", "src_contract_lifecycle", "historical_field_values")
_READABLE = frozenset((*TABLES, "src_local_cnfutures_discovered_products",
                       "src_local_cnfutures_observed_sessions", "src_local_cnfutures_sectors",
                       "derived_artifact_coverage",
                       "sqlite_master", "sqlite_schema"))
MAX_BYTES = 16 * 1024**2
MAX_ROWS = 100_000


def export_snapshot(source: Path, output: Path, *, max_bytes: int = MAX_BYTES,
                    max_rows: int = MAX_ROWS) -> dict:
    if type(max_bytes) is not int or not 4096 <= max_bytes <= MAX_BYTES or max_bytes % 4096:
        raise ValueError("metadata budget must be 4 KiB pages within 16 MiB")
    if type(max_rows) is not int or not 1 <= max_rows <= MAX_ROWS:
        raise ValueError("invalid source metadata row budget")
    source, output = Path(source).resolve(strict=True), Path(output).absolute()
    if source == output.resolve() or output.exists() or output.is_symlink():
        raise FileExistsError("new source metadata snapshot path required")
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".source-metadata-", suffix=".sqlite", dir=output.parent)
    os.close(fd)
    db = None
    try:
        db = connect_sqlite(temporary, timeout=5, uri=True)
        db.isolation_level = None
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024**2)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 128)
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute(f"PRAGMA max_page_count={max_bytes // 4096}")
        db.execute("ATTACH DATABASE ? AS source", (source.as_uri() + "?mode=ro",))

        def authorize(action, first, _second, database, _origin):
            if action == sqlite3.SQLITE_READ and database == "source" and first not in _READABLE:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db.set_authorizer(authorize)
        db.execute("BEGIN")
        schema_version = db.execute("PRAGMA source.schema_version").fetchone()[0]
        counts = {}
        for table in TABLES:
            # Materialize the source-owned view too, without copying its DDL,
            # triggers, accounts, credentials, Jobs or unrelated dependencies.
            db.execute(f'CREATE TABLE main."{table}" AS SELECT * FROM source."{table}" LIMIT ?',
                       (max_rows + 1,))
            counts[table] = db.execute(f'SELECT count(*) FROM main."{table}"').fetchone()[0]
            if counts[table] > max_rows:
                raise ValueError("source metadata row budget exceeded")
        db.execute("COMMIT")
        if db.execute("PRAGMA main.quick_check").fetchone()[0] != "ok":
            raise ValueError("source metadata snapshot integrity failed")
        db.close()
        db = None
        snapshot = Path(temporary)
        if snapshot.stat().st_size > max_bytes:
            raise ValueError("source metadata byte budget exceeded")
        with snapshot.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        snapshot.chmod(0o400)
        # Atomic no-replace publication, including a concurrent creator.
        os.link(snapshot, output)
        return {"schema_version": 1, "tables": counts, "size_bytes": output.stat().st_size,
                "sha256": digest, "source_schema_version": schema_version,
                "captured_at_utc": datetime.now(timezone.utc).isoformat(),
                "source_modified": False, "historical_availability_claimed": False,
                "lifecycle_rows_present": counts["src_contract_lifecycle"] > 0,
                "authority": "source-owned derivative read view"}
    finally:
        if db is not None:
            db.close()
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(temporary + suffix).unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export_snapshot(args.source, args.output), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
