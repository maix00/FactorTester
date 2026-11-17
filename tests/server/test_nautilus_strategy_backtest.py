from __future__ import annotations

from tests.nautilus_runtime import require_nautilus
from tests.nautilus_catalog_fixture import stage_real_contract_catalog
from tests.server.strategy_replay_support import run_strategy_family_replay
from server.services.nautilus_bridge.strategy_families import ThresholdState
from tools.factors.adapters.alpha.columns import CLOSE


def test_real_nautilus_strategy_run(tmp_path):
    require_nautilus()
    import pytest
    pytest.importorskip("pyarrow")
    item = stage_real_contract_catalog(tmp_path, count=8)
    result = run_strategy_family_replay(
        inputs={"T": item},
        factor_bindings={"signal": CLOSE},
        factor_refs={"signal": "factor:v2:" + "a" * 43},
        family=ThresholdState(entry=1, exit=0),
        output_dir=tmp_path / "factor-reports",
        report_outputs=frozenset({"backtest_report", "backtest_orders"}),
        max_bars=8, batch_minutes=3,
    )
    assert result["bars"] == 8
    assert result["factor_roles"] == ["signal"]
    assert result["publications"] == {"signal": 8}
    assert result["factor_plan_nodes"] == 1
    assert result["batch_count"] >= 2
    assert result["max_batch_bars"] <= 3
    # The isolated helper uses a 1m account and the fixture contract carries
    # a 10,000 multiplier, so a valid target can round below one executable
    # lot. The full T/TL acceptance matrix covers non-zero fills with a funded
    # account; this test checks factor, replay, and report wiring.
    assert (tmp_path / "factor-reports" / "tearsheet.html").is_file()
    assert (tmp_path / "factor-reports" / "orders.csv").is_file()
