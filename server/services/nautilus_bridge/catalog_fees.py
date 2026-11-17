"""Freeze source-owned fee notices using the clock of a verified physical catalog."""

from collections.abc import Iterator, Mapping
from datetime import date
from typing import Any

import pandas as pd

from traderesearch_data.rules import EffectiveTradingFieldProvider

from .historical_fees import FeeRuleAt, freeze_fee_schedule_from_history
from .trading_fields import HistoricalTradingFieldBinding, TradingFieldEvent


def _catalog_clock(receipt: Mapping[str, Any]) -> Iterator[TradingFieldEvent]:
    sessions = receipt.get("session_summaries")
    if not isinstance(sessions, (list, tuple)) or not sessions:
        raise ValueError("physical fee catalog has no observed trading sessions")
    previous_end, previous_day = -1, date.min
    bar_count = 0
    for session in sessions:
        if not isinstance(session, Mapping) or set(session) != {
            "start_ns", "end_ns", "trading_day", "bar_count",
        }:
            raise ValueError("physical fee catalog has an invalid trading session")
        start, end, count = session["start_ns"], session["end_ns"], session["bar_count"]
        day = date.fromisoformat(session["trading_day"])
        if (type(start) is not int or type(end) is not int or type(count) is not int
                or not previous_end < start < end or previous_day >= day or count < 1):
            raise ValueError("physical fee catalog trading sessions must be ordered and distinct")
        if previous_end == -1 and not start < receipt["first_event_ns"] <= end:
            raise ValueError("physical fee catalog start is outside its first trading session")
        yield TradingFieldEvent(pd.Timestamp(start, tz="UTC"), day)
        yield TradingFieldEvent(pd.Timestamp(end, tz="UTC"), day)
        previous_end, previous_day = end, day
        bar_count += count
    if previous_end != receipt["last_event_ns"] or bar_count != receipt["selected_count"]:
        raise ValueError("physical fee catalog trading sessions do not cover its selected bars")


def freeze_catalog_fee_schedule(
    *, binding: HistoricalTradingFieldBinding, receipt: Mapping[str, Any],
) -> tuple[FeeRuleAt, ...]:
    """Prepare the fee table from a previously verified physical market receipt."""
    if receipt.get("member_id") != binding.source.member_key:
        raise ValueError("physical fee catalog and historical rules must bind the same market member")
    instrument = receipt.get("instrument_id")
    if not isinstance(instrument, str) or not instrument or not receipt.get("contract_uid"):
        raise ValueError("physical fee catalog has no contract identity")
    if not isinstance(binding.provider, EffectiveTradingFieldProvider):
        raise ValueError(f"{binding.provider_ref} does not expose effective fee boundaries")
    return freeze_fee_schedule_from_history(
        source=binding.source, instrument=instrument,
        events=_catalog_clock(receipt), provider=binding.provider,
    )
