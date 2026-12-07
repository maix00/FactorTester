import pandas as pd

from tools.factors.adapters.alpha.evaluation.time_alignment import align_timestamp_to_reference


def test_naive_timestamp_is_localized_to_reference_timezone():
    timestamp = pd.Timestamp("2026-01-05 09:30")
    reference = pd.Timestamp("2026-01-05 09:31", tz="Asia/Shanghai")

    aligned = align_timestamp_to_reference(timestamp, reference)

    assert aligned.tz == reference.tz
    assert aligned.isoformat() == "2026-01-05T09:30:00+08:00"


def test_aware_timestamp_is_converted_to_reference_timezone():
    timestamp = pd.Timestamp("2026-01-05 09:30", tz="UTC")
    reference = pd.Timestamp("2026-01-05 04:30", tz="America/New_York")

    aligned = align_timestamp_to_reference(timestamp, reference)

    assert aligned.tz == reference.tz
    assert aligned.value == timestamp.value


def test_aware_timestamp_drops_timezone_when_reference_is_naive():
    timestamp = pd.Timestamp("2026-01-05 09:30", tz="Asia/Shanghai")
    reference = pd.Timestamp("2026-01-05 09:31")

    aligned = align_timestamp_to_reference(timestamp, reference)

    assert aligned.tz is None
    assert aligned == pd.Timestamp("2026-01-05 09:30")
