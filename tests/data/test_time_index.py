from __future__ import annotations

import pandas as pd

from tools.data.types.time_index import signal_time_value


def test_signal_time_value_extracts_the_final_multi_index_level() -> None:
    signal = pd.Timestamp("2026-01-02T09:31:00+08:00")
    assert signal_time_value(("CFFEX|F|T|2403", signal)) == signal


def test_signal_time_value_preserves_single_level_values() -> None:
    signal = pd.Timestamp("2026-01-02T09:31:00+08:00")
    assert signal_time_value(signal) is signal
