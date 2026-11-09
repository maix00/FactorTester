"""Normalize persisted factor imports at the source-loading boundary.

Alpha owns FactorExpr, pointwise/operator aliases and expression identity.
TradeResearch keeps data-column references and runtime adapters under
``tools.factors.host``. Historical facade imports are split by ownership while
loading saved source; no ``tools.factors.expr`` runtime package is required.
"""

from __future__ import annotations

import ast


_LEGACY_EXPRESSION_MODULE = "tools.factors.FactorExpr"
_LEGACY_EXPRESSION_MODULES = {
    "core": "tools.factors.host.expression",
    "leaf": "tools.factors.host.refs",
    "presentation": "tools.factors.host.presentation",
    "conditional": "tools.factors.host.conditional",
}
_LEGACY_EXPRESSION_IMPORTS = {
    "FactorExpr": "alpha.factor",
    "ContinuousAdjustmentExpr": "alpha.factor",
    "CANDIDATE": "alpha.factor",
    "CURRENT": "alpha.factor",
    "MatchValueRef": "alpha.factor",
    "CategoryBoolRef": "alpha.factor",
    "expr_max": "tools.factors.host.authoring",
    "expr_min": "tools.factors.host.authoring",
    "where": "tools.factors.host.authoring",
    "DataColumn": "tools.data.types",
    "DataFreq": "tools.data.types",
    "EvaluateContext": "tools.factors.host.expression",
    "ColumnRef": "tools.factors.host.authoring",
    "ConstExpr": "tools.factors.host.authoring",
    "ParamRef": "tools.factors.host.authoring",
    "adjust_column": "tools.factors.host.authoring",
    "bar_distance": "tools.factors.host.authoring",
    "bar_since": "tools.factors.host.authoring",
    "scope_bars": "tools.factors.host.authoring",
    "scope_session": "tools.factors.host.authoring",
    "scope_trading_day": "tools.factors.host.authoring",
    "BarCountScope": "tools.factors.host.scopes.lookback",
    "LookbackScope": "tools.factors.host.scopes.lookback",
    "SessionScope": "tools.factors.host.scopes.lookback",
    "TradingDayScope": "tools.factors.host.scopes.lookback",
    "RollingBuilderAdapter": "tools.factors.host.rolling.builder",
    "WindowBarsExpr": "tools.factors.host.rolling.windows",
    "_resolve_windows": "tools.factors.host.rolling.windows",
    "window_bars": "tools.factors.host.authoring",
    "interval_bars": "tools.factors.host.authoring",
    "SignalAlign": "tools.factors.host.authoring",
    "term_carry_annualized": "tools.factors.host.authoring",
    "term_contango": "tools.factors.host.authoring",
    "term_curvature": "tools.factors.host.authoring",
    "term_log_ratio": "tools.factors.host.authoring",
    "term_rank_value": "tools.factors.host.authoring",
    "term_ratio": "tools.factors.host.authoring",
    "term_slope": "tools.factors.host.authoring",
    "term_slope_segment": "tools.factors.host.authoring",
    "term_spread": "tools.factors.host.authoring",
    "OPEN": "tools.factors.host.columns",
    "HIGH": "tools.factors.host.columns",
    "LOW": "tools.factors.host.columns",
    "CLOSE": "tools.factors.host.columns",
    "VOLUME": "tools.factors.host.columns",
    "TURNOVER": "tools.factors.host.columns",
    "OPEN_INTEREST": "tools.factors.host.columns",
    "VWAP": "tools.factors.host.columns",
    "SETTLE": "tools.factors.host.columns",
    "OPEN_RAW": "tools.factors.host.columns",
    "HIGH_RAW": "tools.factors.host.columns",
    "LOW_RAW": "tools.factors.host.columns",
    "CLOSE_RAW": "tools.factors.host.columns",
    "SMALL_VAL": "tools.factors.host.columns",
    "_to_expr": "tools.factors.host.refs",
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
    if module == "tools.factors.expr":
        return None
    if module.startswith("tools.factors.expr."):
        suffix = module.removeprefix("tools.factors.expr.")
        target = _LEGACY_EXPRESSION_MODULES.get(suffix)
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
                            "import explicit names from alpha.factor or tools.factors.host"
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
                    "import explicit names from alpha.factor or tools.factors.host"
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
