"""Shared AST-only inspection for Strategy source submissions."""

from __future__ import annotations

import ast
import hashlib
import re
from typing import Any

# The CLI and Manager can inspect source without importing the engine.
# Runtime parity is checked against the vendored Strategy stub.
STRATEGY_CALLBACKS = frozenset({
    "on_start", "on_stop", "on_resume", "on_reset", "on_dispose",
    "on_degrade", "on_fault", "on_save", "on_load", "on_time_event", "on_data", "on_signal",
    "on_queue_state", "on_socket_state",
    "on_instrument", "on_quote", "on_trade", "on_bar", "on_book_deltas",
    "on_book_depth", "on_book", "on_mark_price", "on_index_price",
    "on_funding_rate", "on_instrument_status", "on_instrument_close",
    "on_option_greeks", "on_option_chain", "on_market_exit", "post_market_exit",
    "on_order_initialized", "on_order_event", "on_order_denied",
    "on_order_emulated", "on_order_released", "on_order_submitted",
    "on_order_rejected", "on_order_accepted", "on_order_expired",
    "on_order_triggered", "on_order_pending_update", "on_order_pending_cancel",
    "on_order_modify_rejected", "on_order_cancel_rejected", "on_order_updated",
    "on_order_canceled", "on_order_filled", "on_order_fill_voided",
    "on_position_opened", "on_position_event", "on_position_changed",
    "on_position_closed", "on_historical_data", "on_historical_book_deltas",
    "on_historical_book_depth", "on_historical_quotes", "on_historical_trades",
    "on_historical_funding_rates", "on_historical_bars",
    "on_historical_mark_prices", "on_historical_index_prices",
})


MAX_SOURCE_BYTES = 1024 * 1024
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_NATIVE_STRATEGIES = frozenset({
    "nautilus_trader.trading.Strategy",
    "nautilus_trader.trading.strategy.Strategy",
})
_NO_EVENT_ARGUMENT = frozenset({
    "on_start", "on_stop", "on_resume", "on_reset", "on_dispose",
    "on_degrade", "on_fault", "on_save", "on_market_exit", "post_market_exit",
})


def normalize_entrypoint(value: object) -> str:
    entrypoint = str(value or "Strategy").strip()
    if not _IDENTIFIER.fullmatch(entrypoint):
        raise ValueError("strategy entrypoint must be a Python identifier")
    return entrypoint


def inspect_source(
    source_code: object,
    entrypoint: object | None = "Strategy",
) -> dict[str, Any]:
    """Parse source once and return bounded hook and callback metadata.

    ``entrypoint=None`` selects the only native Strategy subclass.  A named
    entrypoint preserves the library/configuration behaviour where the caller
    explicitly chooses a class.  No user code is imported or executed here.
    """
    source = _normalize_source(source_code)
    tree = _parse(source)
    classes = {
        node.name: node for node in tree.body if isinstance(node, ast.ClassDef)
    }
    imports = _imported_names(tree)
    candidates = [
        name for name in classes if _inherits_strategy(name, classes, imports, set())
    ]
    requested = None if entrypoint is None or str(entrypoint).strip() == "" else (
        normalize_entrypoint(entrypoint)
    )
    if requested is None:
        if len(candidates) == 1:
            name = candidates[0]
        elif not candidates:
            raise ValueError("strategy source does not define a Strategy subclass")
        else:
            raise ValueError("strategy source has multiple entrypoints; choose one")
    else:
        name = requested
        selected = classes.get(name)
        if selected is None:
            available = ", ".join(classes) or "none"
            raise ValueError(
                f"strategy entrypoint class not found: {name} (available: {available})"
            )
        if name not in candidates:
            raise ValueError(f"strategy entrypoint is not a native Strategy: {name}")

    selected = classes[name]
    declarations = _callback_declarations(name, classes, set())
    invalid = [
        callback for callback, item in declarations.items()
        if callback in STRATEGY_CALLBACKS and not _accepts_native_arguments(callback, item)
    ]
    if invalid:
        raise ValueError("incompatible Nautilus Strategy callback arguments: " + ", ".join(sorted(invalid)))
    return {
        "entrypoint": name,
        "callbacks": sorted(STRATEGY_CALLBACKS & declarations.keys()),
        "unknown_callbacks": sorted(declarations.keys() - STRATEGY_CALLBACKS),
        "hooks": _hooks(selected, source),
        "effective_hooks": _effective_hooks(name, classes, source, set()),
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "source_bytes": len(source.encode("utf-8")),
    }


def _normalize_source(value: object) -> str:
    source = str(value or "")
    if not source.strip():
        raise ValueError("strategy source code is required")
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise ValueError("strategy source code exceeds 1 MiB")
    return source


def _parse(source: str) -> ast.Module:
    try:
        return ast.parse(source, mode="exec")
    except SyntaxError as exc:
        location = f" at line {exc.lineno}" if exc.lineno else ""
        raise ValueError(
            f"strategy source has invalid Python syntax{location}: {exc.msg}"
        ) from exc


def _hooks(
    node: ast.ClassDef,
    source: str,
    *,
    declared_on: str | None = None,
) -> list[dict[str, Any]]:
    lines = source.splitlines()
    hooks: list[dict[str, Any]] = []
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            hook_name = item.name
        elif isinstance(item, ast.Assign) and isinstance(item.value, ast.Lambda):
            hook_name = (
                str(item.targets[0].id)
                if len(item.targets) == 1 and isinstance(item.targets[0], ast.Name)
                else ""
            )
        else:
            continue
        if not hook_name or hook_name.startswith("_"):
            continue
        if hook_name not in STRATEGY_CALLBACKS:
            continue
        start = int(getattr(item, "lineno", 0) or 0)
        end = int(getattr(item, "end_lineno", start) or start)
        hook = {
            "name": hook_name,
            "lineno": start,
            "end_lineno": end,
            "source": "\n".join(lines[start - 1:end]) if start else "",
        }
        if declared_on:
            hook["declared_on"] = declared_on
        hooks.append(hook)
    return hooks


def _effective_hooks(
    name: str,
    classes: dict[str, ast.ClassDef],
    source: str,
    visiting: set[str],
) -> list[dict[str, Any]]:
    """Return source-backed hooks using Python's first-definition precedence."""
    if name in visiting or name not in classes:
        return []
    visiting = {*visiting, name}
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hook in _hooks(classes[name], source, declared_on=name):
        seen.add(hook["name"])
        result.append(hook)
    for base in classes[name].bases:
        for hook in _effective_hooks(_base_name(base), classes, source, visiting):
            if hook["name"] not in seen:
                seen.add(hook["name"])
                result.append(hook)
    return result


def _base_name(value: ast.expr) -> str:
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute):
        return value.attr
    return ""


def _imported_names(tree: ast.Module) -> dict[str, str]:
    imports = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                imports[alias.asname or root] = alias.name if alias.asname else root
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for alias in node.names:
                imports[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return imports


def _qualified_name(value: ast.expr) -> str:
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute):
        prefix = _qualified_name(value.value)
        return f"{prefix}.{value.attr}" if prefix else ""
    return ""


def _inherits_strategy(
    name: str,
    classes: dict[str, ast.ClassDef],
    imports: dict[str, str],
    visiting: set[str],
) -> bool:
    if name in visiting or name not in classes:
        return False
    visiting = {*visiting, name}
    for base in classes[name].bases:
        qualified = _qualified_name(base)
        if qualified in classes:
            if _inherits_strategy(qualified, classes, imports, visiting):
                return True
            continue
        root, _, suffix = qualified.partition(".")
        if root in imports:
            imported = ".".join(part for part in (imports[root], suffix) if part)
            if imported in _NATIVE_STRATEGIES:
                return True
    return False


def _callback_declarations(
    name: str,
    classes: dict[str, ast.ClassDef],
    visiting: set[str],
) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda]:
    if name in visiting or name not in classes:
        return {}
    visiting = {*visiting, name}
    node = classes[name]
    callbacks = {}
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            callback, declaration = item.name, item
        elif (isinstance(item, ast.Assign) and isinstance(item.value, ast.Lambda)
                and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name)):
            callback, declaration = item.targets[0].id, item.value
        else:
            continue
        if callback.startswith("on_") or callback == "post_market_exit":
            callbacks[callback] = declaration
    for base in node.bases:
        for callback, declaration in _callback_declarations(_qualified_name(base), classes, visiting).items():
            callbacks.setdefault(callback, declaration)
    return callbacks


def _accepts_native_arguments(callback: str, declaration: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> bool:
    if isinstance(declaration, ast.AsyncFunctionDef):
        return False
    args = declaration.args
    supplied = 0 if callback in _NO_EVENT_ARGUMENT else 1
    is_static = isinstance(declaration, ast.FunctionDef) and any(
        isinstance(decorator, ast.Name) and decorator.id == "staticmethod"
        for decorator in declaration.decorator_list
    )
    if not is_static:
        supplied += 1
    positional = len(args.posonlyargs) + len(args.args)
    return (
        positional - len(args.defaults) <= supplied
        and (args.vararg is not None or supplied <= positional)
        and all(default is not None for default in args.kw_defaults)
    )
