"""Project an explicit frozen notional margin schedule into native Instrument events."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..native_decimal import is_native_nonnegative_decimal


@dataclass(frozen=True, slots=True)
class NotionalMarginAt:
    effective_ns: int
    initial: Decimal
    maintenance: Decimal

    def __post_init__(self):
        if type(self.effective_ns) is not int or not 0 < self.effective_ns < 2**64:
            raise ValueError("margin schedule requires an effective nanosecond timestamp")
        if any(not isinstance(ratio, Decimal) or not is_native_nonnegative_decimal(ratio)
               for ratio in (self.initial, self.maintenance)):
            raise ValueError("margin schedule ratios must be exact nonnegative native decimals")


def parse_margin_schedules(payload, venues):
    """Decode compact RunSpec margin rows and validate their Venue ownership."""
    if payload is None:
        return {}
    eligible = {venue["name"] for venue in venues if venue.get("account_type") == "MARGIN"}
    if not isinstance(payload, Mapping) or not payload:
        raise ValueError("historical margin schedules must map physical contracts to rows")
    result = {}
    for identity, rows in payload.items():
        if (not isinstance(identity, str) or "." not in identity
                or identity.rsplit(".", 1)[1] not in eligible):
            raise ValueError("historical margin schedule must select a configured MARGIN Venue")
        if not isinstance(rows, (tuple, list)) or not rows:
            raise ValueError(f"{identity}: historical margin schedule is empty")
        parsed = []
        for row in rows:
            if (not isinstance(row, (tuple, list)) or len(row) != 3
                    or any(not isinstance(value, str) or len(value) > 64 for value in row[1:])):
                raise ValueError("historical margin rows require an effective time and exact decimal ratios")
            timestamp, initial, maintenance = row
            if (isinstance(timestamp, str) and 0 < len(timestamp) <= 20
                    and timestamp.isascii() and timestamp.isdecimal()):
                timestamp = int(timestamp)
            try:
                parsed.append(NotionalMarginAt(timestamp, Decimal(initial), Decimal(maintenance)))
            except InvalidOperation as error:
                raise ValueError("invalid historical margin ratio") from error
        if any(left.effective_ns >= right.effective_ns for left, right in zip(parsed, parsed[1:])):
            raise ValueError(f"{identity}: margin changes must be strictly time ordered")
        result[identity] = tuple(parsed)
    return result


def margin_schedule_payload(schedules):
    return {
        identity: [(rule.effective_ns, str(rule.initial), str(rule.maintenance)) for rule in rules]
        for identity, rules in schedules.items()
    }


def margin_instrument_baselines(schedules, rows, by_strategy):
    """Resolve opening requirements and in-window updates for selected instruments."""
    traded = {str(instrument.id) for instruments in by_strategy.values() for instrument in instruments}
    if schedules.keys() - traded:
        raise ValueError("historical margin references a contract outside physical execution routes")
    baselines, changes = {}, {}
    for _folder, _catalog, receipt, instrument in rows:
        identity = str(instrument.id)
        if identity not in schedules or not receipt.get("contract_uid"):
            continue
        sessions = receipt.get("session_summaries")
        if not sessions:
            raise ValueError(f"{identity}: historical margin requires a frozen session clock")
        first = sessions[0]["start_ns"]
        last = receipt["last_available_ns"]
        baseline = None
        updates = []
        for row in schedules[identity]:
            if row.effective_ns <= first:
                baseline = row
            elif row.effective_ns <= last:
                updates.append(row)
        if baseline is None:
            raise ValueError(f"{identity}: no historical margin effective at the first execution Bar")
        baselines[identity] = type(instrument).from_dict({
            **instrument.to_dict(),
            "margin_init": format(baseline.initial, "f"),
            "margin_maint": format(baseline.maintenance, "f"),
        })
        if updates:
            changes[identity] = tuple(updates)
    if baselines.keys() != schedules.keys():
        raise ValueError("historical margin requires the physical clocks of all configured instruments")
    return baselines, changes


def margin_instrument_updates(instrument, changes: Iterable[NotionalMarginAt]):
    """Build sparse FuturesContract updates without changing contract identity."""
    from nautilus_trader.model import FuturesContract

    if not isinstance(instrument, FuturesContract):
        raise TypeError("notional margin replay requires a native FuturesContract")
    baseline = instrument.to_dict()
    previous_ns = 0
    for rule in changes:
        if rule.effective_ns <= previous_ns:
            raise ValueError("margin changes must be strictly time ordered per physical contract")
        if not baseline["activation_ns"] <= rule.effective_ns <= baseline["expiration_ns"]:
            raise ValueError("margin change falls outside the physical contract lifetime")
        previous_ns = rule.effective_ns
        yield FuturesContract.from_dict({
            **baseline,
            "margin_init": format(rule.initial, "f"),
            "margin_maint": format(rule.maintenance, "f"),
            "ts_event": rule.effective_ns, "ts_init": rule.effective_ns,
        })


def stage_margin_update_catalog(instrument, changes: Iterable[NotionalMarginAt], folder: Path):
    """Write a small native definition-event catalog for one physical instrument."""
    from nautilus_trader.persistence import ParquetDataCatalog

    updates = list(margin_instrument_updates(instrument, changes))
    if not updates:
        raise ValueError("margin schedule has no updates")
    folder.mkdir(parents=True, exist_ok=False)
    return ParquetDataCatalog(str(folder)).write_instruments(updates)



def stage_margin_update_streams(instruments, changes, root: Path):
    """Publish bounded typed streams before the market streams at equal clocks."""
    from ..catalog import _sha256_file

    streams, ids = [], []
    for index, (identity, rows) in enumerate(sorted(changes.items())):
        instrument = instruments[identity]
        folder = root / str(index)
        files = stage_margin_update_catalog(instrument, rows, folder)
        streams.append({
            "root": folder, "type_name": "FuturesContract", "instrument_id": identity,
            "count": len(rows), "first_available_ns": rows[0].effective_ns,
            "last_available_ns": rows[-1].effective_ns, "identity": {"instrument_id": identity},
            "receipt": {"catalog_files": [{
                "path": file, "type_name": "FuturesContract", "bytes": (folder / file).stat().st_size,
                "sha256": _sha256_file(folder / file),
            } for file in files]},
        })
        ids.append(instrument.id)
    return tuple(streams), ids
