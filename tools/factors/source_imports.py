"""Normalize persisted factor imports at the source-loading boundary.

Alpha owns FactorExpr, operator aliases and expression identity. TradeResearch
keeps data-source references and runtime context adapters under
``tools.factors.host``. Rewrite historical imports while loading saved source
instead of keeping the retired modules in the production package tree.
"""

from __future__ import annotations

import ast


_LEGACY_EXPRESSION_MODULE = "tools.factors.FactorExpr"
_EXPRESSION_MODULE = "tools.factors.expr"
_LEGACY_EXPRESSION_SUBMODULES = {
    "core": "tools.factors.host.expression",
    "leaf": "tools.factors.host.refs",
    "presentation": "tools.factors.host.presentation",
}
_LEGACY_ADAPTER_PREFIX = "tools.factors.adapters"
_HOST_MODULES = {
    "adjustment": "tools.factors.host.adjustment",
    "alpha_operator": "tools.factors.host.alpha_operator",
    "bar_search": "tools.factors.host.bar_search",
    "composite": "tools.factors.host.composite",
    "conditional": "tools.factors.host.conditional",
    "cross_sectional": "tools.factors.host.cross_sectional",
    "groupby_scope": "tools.factors.host.scopes.groupby",
    "host_rolling_op": "tools.factors.host.rolling.op",
    "lookback_scope": "tools.factors.host.scopes.lookback",
    "rolling_builder": "tools.factors.host.rolling.builder",
    "rolling_windows": "tools.factors.host.rolling.windows",
    "shift": "tools.factors.host.shift",
    "signal_align": "tools.factors.host.signal_align",
    "term_structure": "tools.factors.host.term_structure",
}


def _legacy_module_target(module: str) -> str | None:
    if module == _LEGACY_EXPRESSION_MODULE:
        return _EXPRESSION_MODULE
    if module.startswith(_EXPRESSION_MODULE + "."):
        suffix = module.removeprefix(_EXPRESSION_MODULE + ".")
        target = _LEGACY_EXPRESSION_SUBMODULES.get(suffix)
        if target is None:
            raise ValueError(f"unsupported retired factor expression module: {module}")
        return target
    if module == _LEGACY_ADAPTER_PREFIX:
        raise ValueError(
            "imports from tools.factors.adapters need an explicit submodule"
        )
    if module.startswith(_LEGACY_ADAPTER_PREFIX + "."):
        suffix = module.removeprefix(_LEGACY_ADAPTER_PREFIX + ".")
        target = _HOST_MODULES.get(suffix)
        if target is None:
            raise ValueError(f"unsupported legacy factor adapter module: {module}")
        return target
    return None


def normalize_factor_source_imports(source_code: str) -> str:
    """Rewrite supported legacy expression imports without reformatting code.

    Imports from the former expression and host-adapter modules are rewritten
    in place. Bare module imports are rejected because their package-qualified
    attribute semantics cannot be preserved by changing only the module path.
    """
    if not isinstance(source_code, str) or not source_code:
        return source_code

    tree = ast.parse(source_code)
    lines = source_code.splitlines(keepends=True)
    edits: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            target = _legacy_module_target(node.module)
            if target is None:
                continue
            line_index = node.lineno - 1
            line = edits.get(line_index, lines[line_index])
            if node.module not in line:
                raise ValueError("factor source has an unsupported legacy import layout")
            edits[line_index] = line.replace(node.module, target, 1)
            continue

        if not isinstance(node, ast.Import):
            continue
        for alias in node.names:
            target = _legacy_module_target(alias.name)
            if target is None:
                continue
            if not alias.asname:
                if alias.name == _LEGACY_EXPRESSION_MODULE:
                    raise ValueError(
                        "bare import of tools.factors.FactorExpr cannot be migrated; "
                        "import names from tools.factors.expr instead"
                    )
                raise ValueError(
                    f"bare import of {alias.name} cannot be migrated; "
                    "use an explicit from-import"
                )
            line_index = node.lineno - 1
            line = edits.get(line_index, lines[line_index])
            if alias.name not in line:
                raise ValueError("factor source has an unsupported legacy import layout")
            edits[line_index] = line.replace(
                alias.name, target, 1,
            )

    if not edits:
        return source_code
    for line_index, line in edits.items():
        lines[line_index] = line
    return "".join(lines)
