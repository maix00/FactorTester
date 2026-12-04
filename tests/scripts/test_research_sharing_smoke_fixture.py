from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_manual_smoke_fixture_is_colocated_with_its_runner() -> None:
    runner = ROOT / "tests" / "scripts" / "research_sharing_keycloak_smoke.py"
    fixture = runner.with_name("research_sharing_keycloak_smoke.tsx")

    assert fixture.is_file()
    assert "research_sharing_keycloak_smoke.tsx" in runner.read_text(encoding="utf-8")
