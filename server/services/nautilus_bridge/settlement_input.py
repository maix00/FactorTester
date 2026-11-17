"""Source-bound official settlement input for staging physical futures catalogs."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from server.jobs.assurance import canonical_hash

from .market_data import (
    DailySettlementRecord,
    DailySettlementRule,
    iter_daily_settlement_records,
)


def settlement_record_payload(
    contract_uid: str, trading_day: date, timestamp_ns: int, price: object,
) -> dict[str, str | int]:
    return {
        "contract_uid": contract_uid,
        "trading_day": trading_day.isoformat(),
        "event_ns": timestamp_ns,
        "settlement_price": str(price),
    }


@dataclass(frozen=True, slots=True)
class SettlementCatalogInput:
    """The source adapter's exact daily prices, calendar and rule snapshot."""

    source_path: Path
    source_sha256: str
    rule_set_ref: str
    product_codes: frozenset[str]
    trading_days: frozenset[date]
    rule_for_day: Callable[[str, date], DailySettlementRule]
    session_for_day: Callable[[str, date], tuple[datetime, datetime]]

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[0-9a-f]{64}", self.source_sha256) or not self.rule_set_ref:
            raise ValueError("settlement input requires frozen source and exchange-rule identities")
        if not isinstance(self.product_codes, frozenset) or not self.product_codes or any(
            not isinstance(code, str) or not code for code in self.product_codes
        ):
            raise ValueError("settlement input requires frozen product codes")
        if not isinstance(self.trading_days, frozenset) or not self.trading_days or any(
            type(day) is not date for day in self.trading_days
        ):
            raise ValueError("settlement input requires frozen trading days")

    def records(
        self, *, contract_uid: str, instrument_id: str, start_ns: int, end_ns: int,
    ) -> Iterator[DailySettlementRecord]:
        source = self.source_path.resolve(strict=True)
        before = source.stat()
        with source.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != self.source_sha256:
            raise ValueError("official settlement source differs from its frozen hash")

        received_days = set()
        for record in iter_daily_settlement_records(
            source, instrument_ids_by_contract_uid={contract_uid: instrument_id},
            product_codes=self.product_codes, trading_days=self.trading_days,
            rule_for_day=self.rule_for_day, session_for_day=self.session_for_day,
            start_ns=start_ns, end_ns=end_ns,
        ):
            if record.rule_set_ref != self.rule_set_ref:
                raise ValueError("official settlement rule differs from its frozen reference")
            received_days.add(record.trading_day)
            yield record
        if received_days != self.trading_days:
            missing = sorted(self.trading_days - received_days)
            raise ValueError(f"{contract_uid}: missing official settlement for {missing[0].isoformat()}")
        after = source.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns,
        ):
            raise RuntimeError("official settlement source changed while staging")

    def manifest(self) -> dict[str, str]:
        return {"source_sha256": self.source_sha256, "rule_set_ref": self.rule_set_ref}


    def freeze_pin(
        self, *, contract_uid: str, instrument_id: str, start_ns: int, end_ns: int,
    ) -> dict[str, object]:
        """Freeze the exact source-owned close times and prices before staging."""
        rows = [
            settlement_record_payload(
                record.contract_uid, record.trading_day, record.timestamp_ns, record.settlement_price,
            )
            for record in self.records(
                contract_uid=contract_uid, instrument_id=instrument_id,
                start_ns=start_ns, end_ns=end_ns,
            )
        ]
        return {
            "contract_uid": contract_uid,
            "source_sha256": self.source_sha256,
            "trading_days": [row["trading_day"] for row in rows],
            "settlement_records_sha256": canonical_hash(rows),
        }
