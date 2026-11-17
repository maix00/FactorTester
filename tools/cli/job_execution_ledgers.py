"""Read the retained Nautilus execution ledgers in bounded pages."""

from __future__ import annotations

import csv
import gzip
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

_LEDGER_FILES = {"orders": "orders", "fills": "fills", "events": "order_events"}


def retained_execution_ledgers(artifacts: list[dict[str, Any]]) -> dict[str, str]:
    return _retained_ledgers(artifacts, _LEDGER_FILES)


def retained_account_ledger(artifacts: list[dict[str, Any]]) -> str | None:
    return _retained_ledgers(artifacts, {"account": "account"}).get("account")


def _retained_ledgers(artifacts: list[dict[str, Any]], stems: dict[str, str]) -> dict[str, str]:
    names = {
        item.get("name") for item in artifacts
        if item.get("state", "active") == "active"
    }
    files = {}
    for kind, stem in stems.items():
        for name in (f"{stem}.csv", f"{stem}.csv.gz"):
            if name in names:
                files[kind] = name
                break
    return files


@dataclass(frozen=True, slots=True)
class LedgerPage:
    rows: list[dict[str, str]]
    next_offset: int | None


def execution_ledger_page(
    client, job_id: str, name: str, *,
    limit: int, offset: int = 0, order: str = "", strategy: str = "",
) -> LedgerPage:
    if name not in {
        f"{stem}.{suffix}" for stem in _LEDGER_FILES.values() for suffix in ("csv", "csv.gz")
    }:
        raise ValueError("unregistered execution ledger file")
    return _ledger_page(
        client, job_id, name, limit=limit, offset=offset, required_columns={"client_order_id"},
        matches=lambda row: (not order or row["client_order_id"] == order)
        and (not strategy or row.get("strategy_id") == strategy),
    )


def account_ledger_page(
    client, job_id: str, name: str, *,
    limit: int, offset: int = 0, account: str = "", currency: str = "",
) -> LedgerPage:
    if name not in {"account.csv", "account.csv.gz"}:
        raise ValueError("unregistered account ledger file")
    return _ledger_page(
        client, job_id, name, limit=limit, offset=offset,
        required_columns={"", "account_id", "currency", "total", "locked", "free"},
        matches=lambda row: (not account or row["account_id"] == account)
        and (not currency or row["currency"] == currency),
    )


def _ledger_page(
    client, job_id: str, name: str, *, limit: int, offset: int,
    required_columns: set[str], matches: Callable[[dict[str, str]], bool],
) -> LedgerPage:
    """Verify the artifact once, then read matching rows without materializing the ledger."""
    if limit < 1 or offset < 0:
        raise ValueError("execution ledger requires a positive limit and nonnegative offset")
    with TemporaryDirectory(prefix="traderesearch-execution-ledger-") as directory:
        path = Path(directory) / name
        client.job_artifact_to_path(job_id, name, path)
        opener = gzip.open if name.endswith(".gz") else Path.open
        try:
            with opener(path, "rt" if name.endswith(".gz") else "r", encoding="utf-8", newline="") as stream:
                reader = csv.DictReader(stream, strict=True)
                header = reader.fieldnames
                if header in (None, [], [""]):
                    return LedgerPage([], None)
                if not required_columns.issubset(header) or len(header) != len(set(header)):
                    raise ValueError(f"{name} has an invalid ledger header")

                def matching_rows():
                    for row in reader:
                        if None in row or None in row.values():
                            raise ValueError(f"{name} contains a malformed ledger row")
                        if matches(row):
                            yield row

                rows = list(islice(matching_rows(), offset, offset + limit + 1))
        except (csv.Error, UnicodeError, EOFError, gzip.BadGzipFile, zlib.error) as exc:
            raise ValueError(f"{name} cannot be read as a Nautilus ledger") from exc
    next_offset = offset + limit if len(rows) > limit else None
    return LedgerPage(rows[:limit], next_offset)
