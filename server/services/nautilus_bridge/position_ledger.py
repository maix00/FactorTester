"""Project bounded native position batches into the Nautilus CSV schema."""

from __future__ import annotations

from typing import Any, TextIO


def write_position_ledger(engine: Any, output: TextIO) -> None:
    from nautilus_trader._libnautilus import position_report
    from nautilus_trader.analysis.reporter import ReportProvider

    cursor = position_report(engine)
    wrote_rows = False
    while True:
        positions, snapshot_ids = cursor.next_batch()
        if not positions:
            break
        frame = ReportProvider.generate_positions_report(positions)
        # Snapshot membership applies to every row for an archived ID,
        # even when its current row is emitted in a different batch.
        frame["is_snapshot"] = frame.index.isin(map(str, snapshot_ids))
        frame.to_csv(output, header=not wrote_rows)
        wrote_rows = True
        del positions, snapshot_ids, frame
    if not wrote_rows:
        ReportProvider.generate_positions_report([]).to_csv(output)
