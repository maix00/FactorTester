from server.services.nautilus_bridge.session_calendar import (
    TradingCalendarWindow,
    TradingSession,
    TradingSessionSummary,
)


def _calendar():
    return TradingCalendarWindow(tuple(
        TradingSession(day, day * 10_000, day * 10_000 + 9_000,
                       200 if day % 2 else 300)
        for day in range(1, 261)
    ))


def test_250_sessions_have_variable_minute_bar_count():
    window = _calendar()
    assert window.window_size(259, 250) == 125 * 300 + 125 * 200
    assert window.window_size(10, 250) == sum(
        (300 if day % 2 == 0 else 200) for day in range(1, 12)
    )


def test_night_session_is_labelled_by_next_trading_day():
    sessions = (
        TradingSession("2025-02-03", 0, 1_000, 10),
        TradingSession("2025-02-04", 2_000, 3_000, 20),
        TradingSession("2025-02-05", 4_000, 5_000, 30),
    )
    window = TradingCalendarWindow(sessions)
    assert window.window_for_timestamp(2_500, 2) == (1, 30)
    assert window.window_for_timestamp(4_500, 2) == (2, 50)
    assert window.eviction_session(2, 2) == 0


def test_frozen_summary_merges_night_and_day_into_one_session():
    summary = TradingSessionSummary()
    day = "2025-02-04"
    summary.add(day, 0, 10)
    summary.add(day, 20, 30)
    summary.add("2025-02-05", 40, 50)
    sessions = summary.sessions()
    assert sessions[0].trading_day == day
    assert sessions[0].start_ns == 0
    assert sessions[0].end_ns == 30
    assert sessions[0].bar_count == 2


def test_contract_bars_use_max_count_not_sum():
    summary = TradingSessionSummary()
    summary.add("2026-01-05", 1, 2, contract="a")
    summary.add("2026-01-05", 2, 3, contract="a")
    summary.add("2026-01-05", 1, 4, contract="b")
    summary.add("2026-01-06", 5, 6, contract="a")
    calendar = TradingCalendarWindow(summary.sessions())
    assert [session.bar_count for session in calendar.sessions] == [2, 1]
