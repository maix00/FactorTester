"""LocalCNFutures exchange calendar snapshots for official settlement."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import json
import re
from zoneinfo import ZoneInfo

from server.services.nautilus_bridge.market_data import DailySettlementRule, daily_clock
from tools.data.artifacts.storage import artifact_path

_MAX_SNAPSHOT_BYTES = 8 * 1024**2
_RULE_REF = re.compile(r"settlement-rules:sha256:([0-9a-f]{64})")


@dataclass(frozen=True, slots=True)
class SettlementSession:
    opened: datetime
    closed: datetime
    opened_ns: int
    closed_ns: int
    rule: DailySettlementRule | None

    @property
    def settlement_ns(self) -> int | None:
        if self.rule is None:
            return None
        return self.closed_ns + self.rule.publication_delay_ns


@dataclass(frozen=True, slots=True)
class ProductSettlementCalendar:
    first_day: date
    last_day: date
    timezone: ZoneInfo
    sessions: dict[date, SettlementSession]

    def eligible_during(self, start_ns: int, end_ns: int) -> bool:
        return any(
            session.rule is not None and session.opened_ns <= end_ns
            and session.settlement_ns >= start_ns
            for session in self.sessions.values()
        )


def _read_bounded(path, *, maximum):
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("official settlement calendar exceeds its byte budget")
    return raw


def active_rule_ref() -> str:
    """Read the execution node's configured snapshot identity."""
    path = artifact_path("LocalCNFutures", "settlement_rules/active")
    try:
        reference = _read_bounded(path, maximum=128).decode("ascii").strip()
    except FileNotFoundError as exc:
        raise ValueError("LocalCNFutures has no active official settlement calendar") from exc
    if _RULE_REF.fullmatch(reference) is None:
        raise ValueError("invalid active official settlement calendar reference")
    return reference


def read_rule_snapshot(reference: str, products: frozenset[str]) -> dict[str, ProductSettlementCalendar]:
    """Resolve exact exchange evidence by hash, independently of the active pointer."""
    match = _RULE_REF.fullmatch(reference)
    if match is None:
        raise ValueError("invalid official settlement rule reference")
    digest = match.group(1)
    path = artifact_path("LocalCNFutures", f"settlement_rules/{digest}.json")
    raw = _read_bounded(path, maximum=_MAX_SNAPSHOT_BYTES)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("official settlement calendar does not match its frozen hash")
    document = json.loads(raw)
    if (not isinstance(document, dict) or set(document) != {"version", "products"}
            or type(document["version"]) is not int or document["version"] not in {1, 2}
            or not isinstance(document["products"], dict)):
        raise ValueError("invalid official settlement calendar schema")
    version = document["version"]
    fields = {"day", "open", "close", "eligible"}
    if version == 2:
        fields.add("available_at")
    result = {}
    for product in sorted(products):
        rows = document["products"].get(product)
        if not isinstance(rows, dict) or set(rows) != {
            "first_day", "last_day", "timezone", "authority", "source_key", "sessions",
        }:
            raise ValueError(f"{product}: official settlement calendar is missing or invalid")
        first, last = date.fromisoformat(rows["first_day"]), date.fromisoformat(rows["last_day"])
        zone = ZoneInfo(rows["timezone"])
        authority, source_key = rows["authority"], rows["source_key"]
        if (first > last or authority not in {"exchange_calendar", "exchange_notice"}
                or not isinstance(source_key, str) or not source_key.strip()
                or not isinstance(rows["sessions"], list) or not rows["sessions"]):
            raise ValueError(f"{product}: official settlement calendar coverage is invalid")
        sessions = {}
        for row in rows["sessions"]:
            if not isinstance(row, dict) or set(row) != fields:
                raise ValueError(f"{product}: invalid official settlement session")
            day = date.fromisoformat(row["day"])
            opened = datetime.fromisoformat(row["open"])
            closed = datetime.fromisoformat(row["close"])
            if (opened.tzinfo is None or closed.tzinfo is None
                    or not first <= day <= last or day in sessions
                    or opened >= closed or closed.astimezone(zone).date() != day
                    or type(row["eligible"]) is not bool):
                raise ValueError(f"{product}/{day}: invalid official settlement session")
            delay_ns = 0
            if version == 2 and row["eligible"]:
                available_at = datetime.fromisoformat(row["available_at"])
                if available_at.tzinfo is None:
                    raise ValueError(f"{product}/{day}: official settlement availability needs a timezone")
                delay = available_at.astimezone(timezone.utc) - closed.astimezone(timezone.utc)
                delay_ns = (delay.days * 86_400 + delay.seconds) * 10**9 + delay.microseconds * 1000
            elif version == 2 and row["available_at"] is not None:
                raise ValueError(f"{product}/{day}: ineligible settlement has an availability timestamp")
            opened, closed = opened.astimezone(zone), closed.astimezone(zone)
            rule = DailySettlementRule(
                True, "settlement_price", closed.time(), rows["timezone"],
                authority, source_key, reference, publication_delay_ns=delay_ns,
            ) if row["eligible"] else None
            clock = daily_clock(day, session_open=opened, session_close=closed, timezone=zone)
            sessions[day] = SettlementSession(
                opened, closed, clock.interval_open_ns, clock.interval_end_ns, rule,
            )
        result[product] = ProductSettlementCalendar(first, last, zone, sessions)
    return result
