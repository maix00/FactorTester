from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_shared_legacy_frontend_fixture_bag_is_retired() -> None:
    assert not (ROOT / "tests" / "scripts" / "fixtures").exists()
