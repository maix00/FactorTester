"""Source-bound official settlement input for staging physical futures catalogs."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import orjson

from .market_data import (
    DailySettlementRecord,
    DailySettlementRule,
    iter_daily_settlement_records,
)


_digest_scope: ContextVar[dict | None] = ContextVar("settlement_digest_scope", default=None)


@contextmanager
def settlement_digest_scope():
    """Reuse one verified digest per source revision inside a planning/staging batch."""
    token = _digest_scope.set({})
    try:
        yield
    finally:
        _digest_scope.reset(token)


def _revision(stat: os.stat_result) -> tuple[int, ...]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _source_digest(path: Path, revision: tuple[int, ...]) -> str:
    cache = _digest_scope.get()
    key = (path, revision)
    if cache is not None and key in cache:
        return cache[key]
    with path.open("rb") as handle:
        if _revision(os.fstat(handle.fileno())) != revision:
            raise RuntimeError("official settlement source changed before hashing")
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if _revision(os.fstat(handle.fileno())) != revision or _revision(path.stat()) != revision:
            raise RuntimeError("official settlement source changed while hashing")
    if cache is not None:
        cache[key] = digest
    return digest


def settlement_source_digest(path: Path) -> str:
    source = path.resolve(strict=True)
    return _source_digest(source, _revision(source.stat()))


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
        if not isinstance(self.trading_days, frozenset) or any(
            type(day) is not date for day in self.trading_days
        ):
            raise ValueError("settlement input requires frozen trading days")

    def records(
        self, *, contract_uid: str, instrument_id: str, start_ns: int, end_ns: int,
    ) -> Iterator[DailySettlementRecord]:
        yield from self._verified_records(
            {contract_uid: instrument_id}, start_ns=start_ns, end_ns=end_ns,
        )

    def _verified_records(
        self, instruments: Mapping[str, str], *, start_ns: int, end_ns: int,
        trading_days_by_contract: Mapping[str, frozenset[date]] | None = None,
    ) -> Iterator[DailySettlementRecord]:
        source = self.source_path.resolve(strict=True)
        revision = _revision(source.stat())
        if _source_digest(source, revision) != self.source_sha256:
            raise ValueError("official settlement source differs from its frozen hash")

        expected = (
            dict.fromkeys(instruments, self.trading_days)
            if trading_days_by_contract is None else trading_days_by_contract
        )
        if not any(expected.values()):
            if _revision(source.stat()) != revision:
                raise RuntimeError("official settlement source changed while staging")
            return
        received_days: dict[str, set[date]] = {uid: set() for uid in instruments}
        for record in iter_daily_settlement_records(
            source, instrument_ids_by_contract_uid=instruments,
            product_codes=self.product_codes, trading_days_by_contract=expected,
            rule_for_day=self.rule_for_day, session_for_day=self.session_for_day,
            start_ns=start_ns, end_ns=end_ns,
        ):
            if record.rule_set_ref != self.rule_set_ref:
                raise ValueError("official settlement rule differs from its frozen reference")
            days = received_days[record.contract_uid]
            if record.trading_day in days:
                raise ValueError(f"{record.contract_uid}: duplicate official settlement")
            days.add(record.trading_day)
            yield record
        for uid, dates in received_days.items():
            if missing_days := expected[uid] - dates:
                missing = min(missing_days)
                raise ValueError(f"{uid}: missing official settlement for {missing.isoformat()}")
        if _revision(source.stat()) != revision:
            raise RuntimeError("official settlement source changed while staging")

    def manifest(self) -> dict[str, str]:
        return {"source_sha256": self.source_sha256, "rule_set_ref": self.rule_set_ref}


    def freeze_pin(
        self, *, contract_uid: str, instrument_id: str, start_ns: int, end_ns: int,
    ) -> dict[str, object]:
        return self.freeze_pins(
            {contract_uid: instrument_id}, start_ns=start_ns, end_ns=end_ns,
        )[instrument_id]

    def freeze_pins(
        self, instruments: Mapping[str, str], *, start_ns: int, end_ns: int,
        trading_days_by_contract: Mapping[str, frozenset[date]] | None = None,
    ) -> dict[str, dict[str, object]]:
        """Pin contracts sharing this source in one scan, including staggered lifecycles."""
        if (not instruments or any(
            not isinstance(uid, str) or not uid or not isinstance(instrument, str) or not instrument
            for uid, instrument in instruments.items()
        ) or len(set(instruments.values())) != len(instruments)):
            raise ValueError("settlement pinning requires distinct non-empty contract and instrument identities")
        if trading_days_by_contract is None:
            trading_days_by_contract = dict.fromkeys(instruments, self.trading_days)
        elif (trading_days_by_contract.keys() != instruments.keys()
                or any(
                    not isinstance(days, frozenset) or not days <= self.trading_days
                    for days in trading_days_by_contract.values()
                )):
            raise ValueError("settlement days must cover every contract within the frozen calendar")
        # Stream the same canonical JSON array hashed by the catalog receipt.
        digests = {uid: hashlib.sha256(b"[") for uid in instruments}
        started: set[str] = set()
        for record in self._verified_records(
            instruments, start_ns=start_ns, end_ns=end_ns,
            trading_days_by_contract=trading_days_by_contract,
        ):
            uid = record.contract_uid
            digest = digests[uid]
            if uid in started:
                digest.update(b",")
            started.add(uid)
            row = settlement_record_payload(uid, record.trading_day, record.timestamp_ns, record.settlement_price)
            digest.update(orjson.dumps(row, option=orjson.OPT_SORT_KEYS))
        result = {}
        for uid, instrument in instruments.items():
            digest = digests[uid]
            digest.update(b"]")
            result[instrument] = {
                "contract_uid": uid,
                "source_sha256": self.source_sha256,
                "trading_days": sorted(day.isoformat() for day in trading_days_by_contract[uid]),
                "settlement_records_sha256": digest.hexdigest(),
            }
        return result
