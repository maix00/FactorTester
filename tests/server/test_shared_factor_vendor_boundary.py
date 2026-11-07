from __future__ import annotations

import ast
from pathlib import Path


def test_shared_factor_parameter_metadata_uses_alpha_expression_types() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    modules = (
        repository_root / "server/modules/shared/factor_param_utils.py",
        repository_root / "server/modules/shared/factor_instance_metadata.py",
    )

    legacy_imports = []
    for path in modules:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "tools.factors.expr":
                legacy_imports.append(f"{path.relative_to(repository_root)}:{node.lineno}")

    assert legacy_imports == []
