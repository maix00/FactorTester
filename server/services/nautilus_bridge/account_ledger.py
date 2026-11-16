"""Write the Nautilus account report without one full-history DataFrame."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, TextIO


def write_account_ledger(
    engine: Any, venue: Any, output: TextIO,
) -> None:
    from nautilus_trader._libnautilus import account_report
    from nautilus_trader.analysis.reporter import ReportProvider

    cursor = account_report(engine, venue)
    wrote_rows = False
    while True:
        batch = cursor.next_batch()
        if not batch:
            break
        frame = ReportProvider.generate_account_report(SimpleNamespace(events=batch))
        if not frame.empty:
            frame.to_csv(output, header=not wrote_rows)
            wrote_rows = True
        del frame, batch
    if not wrote_rows:
        ReportProvider.generate_account_report(SimpleNamespace(events=())).to_csv(output)
