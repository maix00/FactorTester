from __future__ import annotations

import ast
from pathlib import Path


def test_strategy_policy_domain_does_not_import_the_legacy_backtest_runtime() -> None:
    package = Path(__file__).resolve().parents[3] / "tools" / "strategies" / "policies"
    imports: list[tuple[Path, str]] = []

    for path in package.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module.startswith("tools.testers.backtest"):
                    imports.append((path, module))
            elif isinstance(node, ast.Import):
                imports.extend(
                    (path, alias.name)
                    for alias in node.names
                    if alias.name.startswith("tools.testers.backtest")
                )

    assert imports == []
