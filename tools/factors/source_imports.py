"""Normalize persisted factor imports at the source-loading boundary.

Alpha owns FactorExpr, pointwise/operator aliases and expression identity.
TradeResearch keeps data-column references and runtime adapters under
``tools.factors.adapters.alpha``. Historical facade imports are split by ownership while
loading saved source; no ``tools.factors.expr`` runtime package is required.
"""

from __future__ import annotations

import ast


_LEGACY_EXPRESSION_MODULE = "tools.factors.FactorExpr"
_LEGACY_EXPRESSION_MODULES = {
    "core": "tools.factors.adapters.alpha.expression",
    "leaf": "tools.factors.adapters.alpha.refs",
    "presentation": "tools.factors.adapters.alpha.presentation",
    "conditional": "tools.factors.adapters.alpha.conditional",
}
_LEGACY_EXPRESSION_IMPORTS = {
    "FactorExpr": "alpha.factor",
    "ContinuousAdjustmentExpr": "alpha.factor",
    "CANDIDATE": "alpha.factor",
    "CURRENT": "alpha.factor",
    "MatchValueRef": "alpha.factor",
    "CategoryBoolRef": "alpha.factor",
    "expr_max": "tools.factors.authoring",
    "expr_min": "tools.factors.authoring",
    "where": "tools.factors.authoring",
    "DataColumn": "tools.data.types",
    "DataFreq": "tools.data.types",
    "EvaluateContext": "tools.factors.adapters.alpha.expression",
    "ColumnRef": "tools.factors.authoring",
    "ConstExpr": "tools.factors.authoring",
    "ParamRef": "tools.factors.authoring",
    "adjust_column": "tools.factors.authoring",
    "bar_distance": "tools.factors.authoring",
    "bar_since": "tools.factors.authoring",
    "scope_bars": "tools.factors.authoring",
    "scope_session": "tools.factors.authoring",
    "scope_trading_day": "tools.factors.authoring",
    "BarCountScope": "tools.factors.adapters.alpha.scopes.lookback",
    "LookbackScope": "tools.factors.adapters.alpha.scopes.lookback",
    "SessionScope": "tools.factors.adapters.alpha.scopes.lookback",
    "TradingDayScope": "tools.factors.adapters.alpha.scopes.lookback",
    "RollingBuilderAdapter": "tools.factors.adapters.alpha.rolling.builder",
    "WindowBarsExpr": "tools.factors.adapters.alpha.rolling.windows",
    "_resolve_windows": "tools.factors.adapters.alpha.rolling.windows",
    "window_bars": "tools.factors.authoring",
    "interval_bars": "tools.factors.authoring",
    "SignalAlign": "tools.factors.authoring",
    "term_carry_annualized": "tools.factors.authoring",
    "term_contango": "tools.factors.authoring",
    "term_curvature": "tools.factors.authoring",
    "term_log_ratio": "tools.factors.authoring",
    "term_rank_value": "tools.factors.authoring",
    "term_ratio": "tools.factors.authoring",
    "term_slope": "tools.factors.authoring",
    "term_slope_segment": "tools.factors.authoring",
    "term_spread": "tools.factors.authoring",
    "OPEN": "tools.factors.adapters.alpha.columns",
    "HIGH": "tools.factors.adapters.alpha.columns",
    "LOW": "tools.factors.adapters.alpha.columns",
    "CLOSE": "tools.factors.adapters.alpha.columns",
    "VOLUME": "tools.factors.adapters.alpha.columns",
    "TURNOVER": "tools.factors.adapters.alpha.columns",
    "OPEN_INTEREST": "tools.factors.adapters.alpha.columns",
    "VWAP": "tools.factors.adapters.alpha.columns",
    "SETTLE": "tools.factors.adapters.alpha.columns",
    "OPEN_RAW": "tools.factors.adapters.alpha.columns",
    "HIGH_RAW": "tools.factors.adapters.alpha.columns",
    "LOW_RAW": "tools.factors.adapters.alpha.columns",
    "CLOSE_RAW": "tools.factors.adapters.alpha.columns",
    "SMALL_VAL": "tools.factors.adapters.alpha.columns",
    "_to_expr": "tools.factors.adapters.alpha.refs",
}
_ALPHA_ADAPTER_PREFIX = "tools.factors.adapters.alpha"
_LEGACY_ADAPTER_PREFIXES = (
    "tools.factors.host",
    "tools.factors.adapters",
)
_ADAPTER_MODULES = {
    "adjustment": "tools.factors.adapters.alpha.adjustment",
    "alpha_operator": "tools.factors.adapters.alpha.alpha_operator",
    "authoring": "tools.factors.authoring",
    "bar_search": "tools.factors.adapters.alpha.bar_search",
    "composite": "tools.factors.adapters.alpha.composite",
    "conditional": "tools.factors.adapters.alpha.conditional",
    "cross_sectional": "tools.factors.adapters.alpha.cross_sectional",
    "groupby_scope": "tools.factors.adapters.alpha.scopes.groupby",
    "host_rolling_op": "tools.factors.adapters.alpha.rolling.op",
    "lookback_scope": "tools.factors.adapters.alpha.scopes.lookback",
    "rolling_builder": "tools.factors.adapters.alpha.rolling.builder",
    "rolling_windows": "tools.factors.adapters.alpha.rolling.windows",
    "shift": "tools.factors.adapters.alpha.shift",
    "signal_align": "tools.factors.adapters.alpha.signal_align",
    "term_structure": "tools.factors.adapters.alpha.term_structure",
}
_HOST_MODULES = {
    "adjustment": "tools.factors.adapters.alpha.adjustment",
    "alpha_operator": "tools.factors.adapters.alpha.alpha_operator",
    "authoring": "tools.factors.authoring",
    "bar_search": "tools.factors.adapters.alpha.bar_search",
    "columns": "tools.factors.adapters.alpha.columns",
    "composite": "tools.factors.adapters.alpha.composite",
    "conditional": "tools.factors.adapters.alpha.conditional",
    "cross_sectional": "tools.factors.adapters.alpha.cross_sectional",
    "expression": "tools.factors.adapters.alpha.expression",
    "presentation": "tools.factors.adapters.alpha.presentation",
    "refs": "tools.factors.adapters.alpha.refs",
    "rolling.builder": "tools.factors.adapters.alpha.rolling.builder",
    "rolling.op": "tools.factors.adapters.alpha.rolling.op",
    "rolling.windows": "tools.factors.adapters.alpha.rolling.windows",
    "scopes.groupby": "tools.factors.adapters.alpha.scopes.groupby",
    "scopes.lookback": "tools.factors.adapters.alpha.scopes.lookback",
    "shift": "tools.factors.adapters.alpha.shift",
    "signal_align": "tools.factors.adapters.alpha.signal_align",
    "term_structure": "tools.factors.adapters.alpha.term_structure",
}


def _legacy_module_target(module: str) -> str | None:
    if module == "tools.factors.formula_identity":
        return "tools.cli.identities.factor"
    if module == "tools.factors.adapters.alpha.authoring":
        return "tools.factors.authoring"
    if module == _ALPHA_ADAPTER_PREFIX or module.startswith(_ALPHA_ADAPTER_PREFIX + "."):
        return None
    if module == "tools.factors.expr":
        return None
    if module.startswith("tools.factors.expr."):
        suffix = module.removeprefix("tools.factors.expr.")
        target = _LEGACY_EXPRESSION_MODULES.get(suffix)
        if target is None:
            raise ValueError(f"unsupported retired factor expression module: {module}")
        return target
    for prefix in _LEGACY_ADAPTER_PREFIXES:
        if module == prefix:
            raise ValueError(
                f"imports from {prefix} need an explicit adapter submodule"
            )
        if module.startswith(prefix + "."):
            suffix = module.removeprefix(prefix + ".")
            if prefix == "tools.factors.adapters" and suffix.startswith("alpha."):
                return None
            target = (
                _HOST_MODULES.get(suffix)
                if prefix == "tools.factors.host"
                else _ADAPTER_MODULES.get(suffix)
            )
            if target is None:
                raise ValueError(f"unsupported legacy factor adapter module: {module}")
            return target
    return None


def normalize_factor_source_imports(source_code: str) -> str:
    """Rewrite only the retired import statements and module names."""
    if not isinstance(source_code, str) or not source_code:
        return source_code

    tree = ast.parse(source_code)
    # Python's AST columns count UTF-8 bytes, including text before an inline import.
    source = source_code.encode("utf-8")
    lines = source.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))

    def span(node):
        return (
            starts[node.lineno - 1] + node.col_offset,
            starts[node.end_lineno - 1] + node.end_col_offset,
        )

    edits: list[tuple[int, int, bytes]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0:
            start, end = span(node)
            if node.module in {"tools.factors.expr", _LEGACY_EXPRESSION_MODULE}:
                grouped: dict[str, list[str]] = {}
                for imported in node.names:
                    if imported.name == "*":
                        raise ValueError(
                            f"wildcard import from {node.module} cannot be migrated; "
                            "import explicit names from alpha.factor or "
                            "tools.factors.adapters.alpha"
                        )
                    target = _LEGACY_EXPRESSION_IMPORTS.get(imported.name)
                    if target is None:
                        raise ValueError(
                            f"unsupported legacy factor expression name {imported.name!r}; "
                            "import the owning Alpha or TradeResearch host module directly"
                        )
                    name = imported.name
                    if imported.asname:
                        name += f" as {imported.asname}"
                    grouped.setdefault(target, []).append(name)
                prefix = lines[node.lineno - 1][:node.col_offset].decode("utf-8")
                suffix = lines[node.end_lineno - 1][node.end_col_offset:]
                if prefix.strip() or suffix.lstrip().startswith(b";"):
                    replacement = "; ".join(
                        f"from {target} import {', '.join(names)}"
                        for target, names in grouped.items()
                    )
                else:
                    statements = []
                    for target, names in grouped.items():
                        if len(names) == 1:
                            statements.append(f"from {target} import {names[0]}")
                        else:
                            statements.extend([
                                f"from {target} import (",
                                *(f"    {name}," for name in names),
                                ")",
                            ])
                    replacement = ("\n" + prefix).join(statements)
                edits.append((start, end, replacement.encode("utf-8")))
                continue
            target = _legacy_module_target(node.module)
            if target is not None:
                old = node.module.encode("utf-8")
                module_start = source.find(old, start, end)
                if module_start == -1:
                    raise ValueError("factor source has an unsupported legacy import layout")
                edits.append((module_start, module_start + len(old), target.encode("utf-8")))
            continue

        if not isinstance(node, ast.Import):
            continue
        for alias in node.names:
            if alias.name in {"tools.factors.expr", _LEGACY_EXPRESSION_MODULE}:
                raise ValueError(
                    f"bare import of {alias.name} cannot be migrated; "
                    "import explicit names from alpha.factor or "
                    "tools.factors.adapters.alpha"
                )
            target = _legacy_module_target(alias.name)
            if target is None:
                continue
            if not alias.asname:
                raise ValueError(
                    f"bare import of {alias.name} cannot be migrated; "
                    "use an explicit from-import"
                )
            start, _ = span(alias)
            old = alias.name.encode("utf-8")
            edits.append((start, start + len(old), target.encode("utf-8")))

    for start, end, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[end:]
    return source.decode("utf-8")
