"""Native workbook results must be numeric evidence, not empty fallback cells."""
import numpy as np
import pandas as pd
import pytest

from tests.calc.window_audit import window_audit_series


@pytest.mark.parametrize("operation", ["shift", "rolling_mean"])
def test_window_workbook_native_results_match_independent_formulas(synthetic_main_workbook, operation):
    fixture = synthetic_main_workbook
    windows = [("10min", "10min"), ("5bar", 5), ("day", "1day"), ("mixed", "1d30min")]
    results = window_audit_series(fixture.product, windows, list(fixture.times), operation=operation)
    values = pd.Series(fixture.prices)
    for name, bars in [("10min", 10), ("5bar", 5), ("day", 345), ("mixed", 375)]:
        expected = values.shift(bars) if operation == "shift" else values.rolling(bars, min_periods=max(1, bars // 2)).mean()
        np.testing.assert_allclose(results[name].to_numpy(), expected.to_numpy(), rtol=1e-12, atol=1e-12, equal_nan=True)
        assert results[name].notna().any()


@pytest.mark.parametrize("module", ["test_4a_shift", "test_4b_rolling_mean"])
def test_window_workbook_does_not_swallow_native_compute_failure(monkeypatch, synthetic_main_workbook, module):
    import importlib
    from openpyxl import Workbook

    target = importlib.import_module("tests.calc." + module)
    def fail(*args, **kwargs):
        raise RuntimeError("native audit failed")
    monkeypatch.setattr(target, "window_audit_series", fail)
    wb = Workbook()
    try:
        with pytest.raises(RuntimeError, match="native audit failed"):
            target._write_backend_sheet(wb.active, synthetic_main_workbook.product, list(synthetic_main_workbook.times))
    finally:
        wb.close()


def test_manual_audit_imports_do_not_require_a_local_price_installation(tmp_path):
    import os
    import subprocess
    import sys

    code = "import tests.calc.test_3b_ic_returns, tests.calc.test_3c_ic_excel, tests.calc.test_4a_shift, tests.calc.test_4b_rolling_mean"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env=dict(os.environ, GTHT_SOURCE_DATA_DIR_LOCALCNFUTURES=str(tmp_path / "no-source")))
    assert result.returncode == 0, result.stderr
