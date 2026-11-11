from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_python_backtest_framework_and_unwired_projector_are_retired() -> None:
    assert find_spec("tools.testers.backtest") is None
    assert find_spec("server.services.backtest_runs") is None
    assert find_spec(
        "server.modules.single_factor_test.backtest_research_artifacts"
    ) is None
    assert not (ROOT / "tools" / "testers" / "backtest").exists()
    assert not (ROOT / "tests" / "backtest").exists()
    assert not (
        ROOT / "server" / "modules" / "single_factor_test"
        / "backtest_research_artifacts.py"
    ).exists()
