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
    "expr_max": "tools.factors.adapters.alpha.authoring",
    "expr_min": "tools.factors.adapters.alpha.authoring",
    "where": "tools.factors.adapters.alpha.authoring",
    "DataColumn": "tools.data.types",
    "DataFreq": "tools.data.types",
    "EvaluateContext": "tools.factors.adapters.alpha.expression",
    "ColumnRef": "tools.factors.adapters.alpha.authoring",
    "ConstExpr": "tools.factors.adapters.alpha.authoring",
    "ParamRef": "tools.factors.adapters.alpha.authoring",
    "adjust_column": "tools.factors.adapters.alpha.authoring",
    "bar_distance": "tools.factors.adapters.alpha.authoring",
    "bar_since": "tools.factors.adapters.alpha.authoring",
    "scope_bars": "tools.factors.adapters.alpha.authoring",
    "scope_session": "tools.factors.adapters.alpha.authoring",
    "scope_trading_day": "tools.factors.adapters.alpha.authoring",
    "BarCountScope": "tools.factors.adapters.alpha.scopes.lookback",
    "LookbackScope": "tools.factors.adapters.alpha.scopes.lookback",
    "SessionScope": "tools.factors.adapters.alpha.scopes.lookback",
    "TradingDayScope": "tools.factors.adapters.alpha.scopes.lookback",
    "RollingBuilderAdapter": "tools.factors.adapters.alpha.rolling.builder",
    "WindowBarsExpr": "tools.factors.adapters.alpha.rolling.windows",
    "_resolve_windows": "tools.factors.adapters.alpha.rolling.windows",
    "window_bars": "tools.factors.adapters.alpha.authoring",
    "interval_bars": "tools.factors.adapters.alpha.authoring",
    "SignalAlign": "tools.factors.adapters.alpha.authoring",
    "term_carry_annualized": "tools.factors.adapters.alpha.authoring",
    "term_contango": "tools.factors.adapters.alpha.authoring",
    "term_curvature": "tools.factors.adapters.alpha.authoring",
    "term_log_ratio": "tools.factors.adapters.alpha.authoring",
    "term_rank_value": "tools.factors.adapters.alpha.authoring",
    "term_ratio": "tools.factors.adapters.alpha.authoring",
    "term_slope": "tools.factors.adapters.alpha.authoring",
    "term_slope_segment": "tools.factors.adapters.alpha.authoring",
    "term_spread": "tools.factors.adapters.alpha.authoring",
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
    "authoring": "tools.factors.adapters.alpha.authoring",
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
    """Rewrite old expression and adapter imports, preserving other source text."""
    if not isinstance(source_code, str) or not source_code:
        return source_code

    tree = ast.parse(source_code)
    lines = source_code.splitlines(keepends=True)
    edits: dict[tuple[int, int], str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            if node.module in {"tools.factors.expr", "tools.factors.FactorExpr"}:
                grouped: dict[str, list[ast.alias]] = {}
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
                    grouped.setdefault(target, []).append(imported)
                replacement = []
                for target, names in grouped.items():
                    if len(names) == 1:
                        rendered = names[0].name
                        if names[0].asname:
                            rendered += f" as {names[0].asname}"
                        replacement.append(f"from {target} import {rendered}")
                    else:
                        replacement.append(f"from {target} import (")
                        replacement.extend(
                            "    " + name.name
                            + (f" as {name.asname}" if name.asname else "") + ","
                            for name in names
                        )
                        replacement.append(")")
                prefix = lines[node.lineno - 1][:node.col_offset]
                replacement = [prefix + line for line in replacement]
                edits[(node.lineno - 1, node.end_lineno)] = "\n".join(replacement) + "\n"
                continue
            target = _legacy_module_target(node.module)
            if target is None:
                continue
            line_index = node.lineno - 1
            line = lines[line_index]
            if node.module not in line:
                raise ValueError("factor source has an unsupported legacy import layout")
            new_line = line.replace(node.module, target, 1)
            edits[(line_index, node.end_lineno)] = new_line
            continue

        if not isinstance(node, ast.Import):
            continue
        for alias in node.names:
            if alias.name in {"tools.factors.expr", "tools.factors.FactorExpr"}:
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
            line_index = node.lineno - 1
            line = lines[line_index]
            if alias.name not in line:
                raise ValueError("factor source has an unsupported legacy import layout")
            edits[(line_index, node.end_lineno)] = line.replace(alias.name, target, 1)

    if not edits:
        return source_code
    for (start, end), replacement in sorted(edits.items(), reverse=True):
        lines[start:end] = [replacement]
    return "".join(lines)
