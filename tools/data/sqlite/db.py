"""Generic SQLite helpers shared by the data mirrors."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd


class _ClosingConnection(sqlite3.Connection):
    """Commit or roll back a context-managed operation, then release its FD."""

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        try:
            return bool(super().__exit__(exc_type, exc_value, traceback))
        finally:
            self.close()


def connect_sqlite(
    db_path: str | Path | None,
    *,
    foreign_keys: bool = False,
    readonly: bool = False,
    uri: bool = False,
    timeout: float = 30.0,
    check_same_thread: bool = True,
) -> sqlite3.Connection:
    """Open a closing connection; None is SQLite's unnamed temporary disk DB.

    ``uri=True`` also enables readonly URI attachments on writable snapshots;
    the destination remains an encoded literal filesystem path.
    Persistent owners may retain the connection and close it explicitly. Sharing
    it across threads requires the caller's synchronization, as in product pages.
    """
    if db_path is None:
        if readonly:
            raise ValueError("an unnamed temporary database cannot be readonly")
        target = ""
    else:
        path = Path(db_path)
        if not readonly:
            path.parent.mkdir(parents=True, exist_ok=True)
        if readonly:
            target = path.absolute().as_uri() + "?mode=ro"
        else:
            target = path.absolute().as_uri() if uri else str(path)
    conn = sqlite3.connect(
        target,
        timeout=timeout,
        factory=_ClosingConnection,
        uri=readonly or uri,
        check_same_thread=check_same_thread,
    )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {max(0, int(timeout * 1000))}")
    if foreign_keys:
        conn.execute("PRAGMA foreign_keys = ON")
    return conn


def safe_ident(value: str, *, max_length: int = 80) -> str:
    value = re.sub(r"[^0-9A-Za-z_]+", "_", value.strip())
    value = re.sub(r"_+", "_", value).strip("_")
    if not value:
        value = "x"
    return value[:max_length]


def replace_dataframe(conn: sqlite3.Connection, table_name: str, df: pd.DataFrame) -> None:
    df.to_sql(table_name, conn, if_exists="replace", index=False)


def replace_rows(conn: sqlite3.Connection, table: str, columns: list[str], rows: list[tuple[Any, ...]]) -> None:
    conn.execute(f"DELETE FROM {table}")
    if not rows:
        return
    placeholders = ", ".join("?" for _ in columns)
    conn.executemany(
        f'INSERT OR REPLACE INTO {table} ({", ".join(columns)}) VALUES ({placeholders})',
        rows,
    )
