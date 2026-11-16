"""Write the Nautilus account report without one full-history DataFrame."""

from __future__ import annotations

from itertools import batched
from types import SimpleNamespace
from typing import Any, TextIO


def write_account_ledger(
    engine: Any, venue: Any, output: TextIO, *, batch_size: int = 2048,
) -> None:
    from nautilus_trader.analysis.reporter import ReportProvider

    account = engine.cache.account_for_venue(venue)
    events = account.events if account is not None else []
    del account
    # The binding returns all account events in one list. Keep that single
    # copy and apply Nautilus' balance projection to bounded slices.
    events.sort(key=lambda event: event.ts_event)
    wrote_rows = False
    for batch in batched(events, batch_size):
        frame = ReportProvider.generate_account_report(SimpleNamespace(events=batch))
        if not frame.empty:
            frame.to_csv(output, header=not wrote_rows)
            wrote_rows = True
        del frame
    if not wrote_rows:
        ReportProvider.generate_account_report(SimpleNamespace(events=())).to_csv(output)
