"""Convert saved strategy clocks to the native Alpha schedule contract."""

from __future__ import annotations

from typing import Any

from server.services.nautilus_bridge.config import parse_frozen_signal_schedule

SAVED_SIGNAL_SCHEDULE_KEYS = (
    "signal_freq", "basepoint", "daily_basepoint",
    "calendar_frequency", "end_session_skip", "end_session_gap",
)


def freeze_signal_schedule(settings: dict[str, Any]) -> dict[str, Any] | None:
    """Freeze the legacy strategy clock into an explicit native schedule.

    Alpha's Rust Signal node owns the runtime event clock. The bridge only
    binds the authoring fields to the same Alpha signal-plan compiler used by
    FactorExpr nodes; it never samples Bars in Python.
    """
    raw = settings.get("signal_schedule")
    if raw is not None:
        if not isinstance(raw, dict):
            raise ValueError("signal_schedule must be an object")
        frequency = raw.get("frequency")
        basepoint = raw.get("basepoint", "last")
        daily_basepoint = raw.get("daily_basepoint")
        end_session_skip = raw.get("end_session_skip", False)
        end_session_gap = raw.get("end_session_gap", "3h")
        end_session_gap_ns = raw.get("end_session_gap_ns")
        scope_anchor = raw.get("scope_anchor")
    else:
        calendar_frequency = settings.get("calendar_frequency")
        frequency = (
            calendar_frequency
            if calendar_frequency not in (None, "", "auto")
            else settings.get("signal_freq")
        )
        if not any(key in settings for key in SAVED_SIGNAL_SCHEDULE_KEYS):
            return None
        frequency = frequency or "1d"
        basepoint = settings.get("basepoint", "last")
        daily_basepoint = settings.get("daily_basepoint")
        end_session_skip = settings.get("end_session_skip", False)
        end_session_gap = settings.get("end_session_gap", "3h")
        end_session_gap_ns = None
        scope_anchor = None

    frequency = str(frequency or "").strip()
    if not frequency:
        raise ValueError("signal frequency must be explicit")
    try:
        import pandas as pd

        parse_frequency = (
            frequency[:-1] + "D" if frequency.lower().endswith("d") else frequency
        )
        interval = pd.Timedelta(parse_frequency)
    except (TypeError, ValueError) as error:
        raise ValueError("signal frequency must be a positive fixed duration") from error
    if interval <= pd.Timedelta(0):
        raise ValueError("signal frequency must be a positive fixed duration")
    basepoint = str(basepoint or "last").strip().lower()
    if basepoint not in {"last", "first"}:
        raise ValueError("signal basepoint must be 'last' or 'first'")
    if end_session_skip in (False, None, "", 0):
        end_session_skip = False
    elif end_session_skip is not True:
        raise ValueError("end_session_skip must be a boolean")
    daily_frequency = interval % pd.Timedelta(days=1) == pd.Timedelta(0)
    if daily_frequency and end_session_skip:
        # A daily signal already resets on each authoritative trading-day
        # boundary; the intraday gap policy has no additional effect.
        end_session_skip = False
    if end_session_skip:
        if end_session_gap_ns is None:
            try:
                end_session_gap_ns = int(pd.Timedelta(end_session_gap).value)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError("end_session_gap must be a positive duration") from error
    else:
        end_session_gap_ns = None
    frozen = {
        "frequency": frequency,
        "basepoint": basepoint,
        "daily_basepoint": (
            str(daily_basepoint).strip()
            if daily_basepoint not in (None, "") else None
        ),
        "end_session_skip": end_session_skip,
        "scope_anchor": ("end" if daily_frequency else "start")
        if scope_anchor is None else scope_anchor,
    }
    if end_session_skip:
        frozen["end_session_gap_ns"] = end_session_gap_ns
    parsed = parse_frozen_signal_schedule(frozen)
    if parsed is None:
        return None
    return parsed.manifest()
