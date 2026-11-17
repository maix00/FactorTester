"""Read the retained Nautilus execution ledgers in bounded pages."""

from __future__ import annotations

import csv
import gzip
import zlib
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

_LEDGER_FILES = {"orders": "orders", "fills": "fills", "events": "order_events"}


def retained_execution_ledgers(artifacts: list[dict[str, Any]]) -> dict[str, str]:
    names = {
        item.get("name") for item in artifacts
        if item.get("state", "active") == "active"
    }
    files = {}
    for kind, stem in _LEDGER_FILES.items():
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
    """Verify the artifact once, then read matching rows without materializing the ledger."""
    if name not in {
        f"{stem}.{suffix}" for stem in _LEDGER_FILES.values() for suffix in ("csv", "csv.gz")
    }:
        raise ValueError("unregistered execution ledger file")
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
                if "client_order_id" not in header or len(header) != len(set(header)):
                    raise ValueError(f"{name} has an invalid ledger header")

                def matches():
                    for row in reader:
                        if None in row or None in row.values():
                            raise ValueError(f"{name} contains a malformed ledger row")
                        if order and row["client_order_id"] != order:
                            continue
                        if strategy and row.get("strategy_id") != strategy:
                            continue
                        yield row

                rows = list(islice(matches(), offset, offset + limit + 1))
        except (csv.Error, UnicodeError, EOFError, gzip.BadGzipFile, zlib.error) as exc:
            raise ValueError(f"{name} cannot be read as a Nautilus execution ledger") from exc
    next_offset = offset + limit if len(rows) > limit else None
    return LedgerPage(rows[:limit], next_offset)
