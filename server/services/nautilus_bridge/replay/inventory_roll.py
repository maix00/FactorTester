"""Prepare Nautilus trading-day roll events from frozen contract receipts."""

from pathlib import Path

import pyarrow.parquet as pq

from ..catalog import _sha256_file


def stage_inventory_rolls(rows, *, instrument_ids, settled_ids, root: Path) -> tuple[dict, ...]:
    """Schedule receipt-confirmed closes after the last Bar has been processed."""
    from nautilus_trader.model import InstrumentClose, InstrumentCloseType, Price
    from nautilus_trader.persistence import ParquetDataCatalog

    inputs = []
    seen = set()
    for _folder, _catalog, receipt, instrument in rows:
        identity = str(instrument.id)
        if identity not in instrument_ids or not receipt.get("contract_uid"):
            continue
        if identity in seen:
            raise ValueError(f"multiple trading-day clocks for {identity}")
        seen.add(identity)
        sessions = receipt.get("session_summaries") or ()
        closes = receipt.get("trading_day_closes")
        if not sessions or not isinstance(closes, (list, tuple)) or len(closes) != len(sessions) - 1:
            raise ValueError(f"historical commissions require frozen trading-day closes for {identity}")
        official_days = (
            {row["trading_day"] for row in receipt["settlement_records"]}
            if identity in settled_ids else set()
        )
        events = []
        for close, session, following in zip(closes, sessions[:-1], sessions[1:], strict=True):
            day = session["trading_day"]
            end = close["last_available_ns"]
            if close["trading_day"] != day or not session["end_ns"] <= end < following["start_ns"]:
                raise ValueError(f"invalid trading-day close for {identity} on {day}")
            if end + 1 >= following["start_ns"]:
                raise ValueError(f"trading-day close has no ordering gap for {identity} on {day}")
            if day in official_days:
                continue
            price = f"{Price.from_str(close['close_price']).as_decimal():.{instrument.price_precision}f}"
            events.append(InstrumentClose(
                instrument_id=instrument.id,
                close_price=Price.from_str(price),
                close_type=InstrumentCloseType.END_OF_SESSION,
                ts_event=end,
                ts_init=end + 1,
            ))
        if not events:
            continue
        folder = root / str(len(inputs))
        folder.mkdir(parents=True, exist_ok=False)
        path = folder / ParquetDataCatalog(str(folder)).write_instrument_closes(events)
        if (pq.read_schema(path).metadata or {}).get(b"type_name") != b"InstrumentClose":
            raise ValueError("trading-day close was not written as native InstrumentClose")
        inputs.append({
            "root": folder, "type_name": "InstrumentClose",
            "first_available_ns": events[0].ts_init, "last_available_ns": events[-1].ts_init,
            "instrument_id": identity, "identity": {"instrument_id": identity}, "count": len(events),
            "receipt": {"catalog_files": [{
                "path": path.relative_to(folder).as_posix(), "bytes": path.stat().st_size,
                "sha256": _sha256_file(path), "type_name": "InstrumentClose",
            }]},
        })
    if instrument_ids - seen:
        raise ValueError("historical commissions require the physical clocks of all fee instruments")
    return tuple(inputs)
