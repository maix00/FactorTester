"""Receipt-derived trading-session windows for Nautilus replay."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True, slots=True)
class TradingSession:
    trading_day: object
    start_ns: int
    end_ns: int
    bar_count: int

    def __post_init__(self) -> None:
        if self.end_ns <= self.start_ns:
            raise ValueError("session end must follow session start")
        if self.bar_count < 0:
            raise ValueError("session bar count must be non-negative")


class TradingSessionSummary:
    """Bounded daily aggregates; overlapping contracts never multiply bars."""

    def __init__(self) -> None:
        self._groups: dict[tuple[object, object], list[int]] = {}

    def add(
        self, day: object, start_ns: int, end_ns: int, *,
        contract: object = None, count: int = 1,
    ) -> None:
        if day is None or end_ns <= start_ns or count < 1:
            raise ValueError("invalid trading session summary")
        key = (day, contract)
        previous = self._groups.get(key)
        if previous is None:
            self._groups[key] = [start_ns, end_ns, count]
        else:
            previous[0] = min(previous[0], start_ns)
            previous[1] = max(previous[1], end_ns)
            previous[2] += count

    def sessions(self) -> tuple[TradingSession, ...]:
        by_day: dict[object, list[int]] = {}
        for (day, _), (start, end, count) in self._groups.items():
            previous = by_day.get(day)
            if previous is None:
                by_day[day] = [start, end, count]
            else:
                previous[0] = min(previous[0], start)
                previous[1] = max(previous[1], end)
                previous[2] = max(previous[2], count)
        return tuple(sorted(
            (TradingSession(day, *values) for day, values in by_day.items()),
            key=lambda item: item.start_ns,
        ))


class TradingCalendarWindow:
    """Resolve trading-session lookbacks against frozen source summaries."""

    def __init__(
        self, sessions: tuple[TradingSession, ...], *, timezone: str | None = None,
    ) -> None:
        if not sessions:
            raise ValueError("at least one trading session is required")
        ordered = tuple(sorted(sessions, key=lambda item: item.start_ns))
        for previous, current in zip(ordered, ordered[1:]):
            if current.start_ns < previous.end_ns:
                raise ValueError("trading sessions must not overlap")
        self.sessions = ordered
        self.timezone = str(timezone).strip() if timezone else None
        if self.timezone:
            try:
                ZoneInfo(self.timezone)
            except ZoneInfoNotFoundError as error:
                raise ValueError("trading calendar timezone is invalid") from error
        self._starts = tuple(item.start_ns for item in ordered)
        cumulative = [0]
        for session in ordered:
            cumulative.append(cumulative[-1] + session.bar_count)
        self._cumulative = tuple(cumulative)

    def session_index(self, timestamp_ns: int) -> int:
        index = bisect_right(self._starts, int(timestamp_ns)) - 1
        if index < 0 or int(timestamp_ns) > self.sessions[index].end_ns:
            raise ValueError("timestamp is outside the frozen trading calendar")
        return index

    def window_size(self, current_session: int, lookback_sessions: int) -> int:
        if not isinstance(lookback_sessions, int) or lookback_sessions <= 0:
            raise ValueError("lookback_sessions must be a positive integer")
        if not 0 <= current_session < len(self.sessions):
            raise ValueError("current session index is out of range")
        start = max(0, current_session - lookback_sessions + 1)
        return self._cumulative[current_session + 1] - self._cumulative[start]

    def max_window_size(self, lookback_sessions: int) -> int:
        if not isinstance(lookback_sessions, int) or lookback_sessions <= 0:
            raise ValueError("lookback_sessions must be a positive integer")
        return max(
            self.window_size(index, lookback_sessions)
            for index in range(len(self.sessions))
        )

    def window_for_timestamp(
        self, timestamp_ns: int, lookback_sessions: int,
    ) -> tuple[int, int]:
        index = self.session_index(timestamp_ns)
        return index, self.window_size(index, lookback_sessions)

    def eviction_session(
        self, current_session: int, lookback_sessions: int,
    ) -> int | None:
        if not 0 <= current_session < len(self.sessions):
            raise ValueError("current session index is out of range")
        start = current_session - lookback_sessions + 1
        return start - 1 if start > 0 else None
