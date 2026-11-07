"""Import normalization for persisted factor source during runtime loading.

Factor operators live in :mod:`tools.factors.expr`. Older saved source files
may still import the former ``tools.factors.FactorExpr`` module; rewrite that
module name at the source boundary instead of keeping a runtime shim in the
operator package.
"""

from __future__ import annotations

import ast


_LEGACY_EXPRESSION_MODULE = "tools.factors.FactorExpr"
_EXPRESSION_MODULE = "tools.factors.expr"


def normalize_factor_source_imports(source_code: str) -> str:
    """Rewrite supported legacy expression imports without reformatting code.

    ``from tools.factors.FactorExpr import ...`` and aliased module imports are
    rewritten in place. Bare ``import tools.factors.FactorExpr`` is rejected:
    its package-qualified attribute semantics cannot be preserved by changing
    only the imported module path.
    """
    if not isinstance(source_code, str) or not source_code:
        return source_code

    tree = ast.parse(source_code)
    lines = source_code.splitlines(keepends=True)
    edits: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == _LEGACY_EXPRESSION_MODULE:
            line_index = node.lineno - 1
            line = edits.get(line_index, lines[line_index])
            if _LEGACY_EXPRESSION_MODULE not in line:
                raise ValueError("factor source has an unsupported legacy import layout")
            edits[line_index] = line.replace(
                _LEGACY_EXPRESSION_MODULE, _EXPRESSION_MODULE, 1,
            )
            continue

        if not isinstance(node, ast.Import):
            continue
        for alias in node.names:
            if alias.name != _LEGACY_EXPRESSION_MODULE:
                continue
            if not alias.asname:
                raise ValueError(
                    "bare import of tools.factors.FactorExpr cannot be migrated; "
                    "import names from tools.factors.expr instead"
                )
            line_index = node.lineno - 1
            line = edits.get(line_index, lines[line_index])
            if _LEGACY_EXPRESSION_MODULE not in line:
                raise ValueError("factor source has an unsupported legacy import layout")
            edits[line_index] = line.replace(
                _LEGACY_EXPRESSION_MODULE, _EXPRESSION_MODULE, 1,
            )

    if not edits:
        return source_code
    for line_index, line in edits.items():
        lines[line_index] = line
    return "".join(lines)
