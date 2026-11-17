"""Derive the catalog staging requests frozen into one Nautilus RunSpec."""

from __future__ import annotations

import os
from typing import Any

from server.services.strategy_scopes import execution_groups


def configured_catalog_bar_budget() -> int:
    budget = int(os.environ.get("TR_MAX_INPUT_BARS", "1000000"))
    if not 1 <= budget <= 10_000_000:
        raise ValueError("invalid node Bar input budget")
    return budget


def catalog_staging_requests(run_spec: dict[str, Any]) -> list[dict[str, Any]]:
    configuration = run_spec.get("configuration")
    if not isinstance(configuration, dict):
        raise ValueError("Nautilus RunSpec has no configuration")
    shared = configuration.get("shared")
    selections = shared.get("product_selections") if isinstance(shared, dict) else None
    if not isinstance(selections, dict):
        raise ValueError("Nautilus RunSpec has no product selections")
    analyses = configuration.get("analyses") or {}
    backtest = analyses.get("backtest") or {}
    groups = execution_groups(backtest)
    by_scope: dict[str, dict[str, Any]] = {}
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("Nautilus strategy group must be an object")
        scope = str(
            group.get("product_path_selection_id")
            or group.get("product_scope_ref")
            or ""
        ).strip()
        if not scope:
            raise ValueError("Nautilus strategy group has no product scope")
        selection = selections.get(scope)
        if not isinstance(selection, dict):
            raise ValueError(f"Nautilus product scope is not frozen: {scope}")
        paths = selection.get("paths") or selection.get("selected_paths")
        if not isinstance(paths, list) or not paths:
            raise ValueError(f"Nautilus product scope has no frozen paths: {scope}")
        if any(not isinstance(path, str) or not path.strip() for path in paths):
            raise ValueError(f"Nautilus product scope contains an invalid path: {scope}")
        entry = by_scope.setdefault(scope, {
            "scope_ref": scope, "signal_paths": set(), "execution_paths": set(),
            "strategy_ids": set(),
        })
        # A source product path identifies the logical continuous signal.
        # The same path also asks its source loader to expand the physical
        # execution contracts for this frozen window. Explicit contract paths
        # are execution-only and cannot stand in for a signal catalog.
        entry["signal_paths"].update(path for path in paths if "/_products/" in path)
        entry["execution_paths"].update(paths)
        strategy_id = str(group.get("id") or "").strip()
        if strategy_id:
            entry["strategy_ids"].add(strategy_id)
    result = []
    for scope in sorted(by_scope):
        entry = by_scope[scope]
        if not entry["signal_paths"]:
            raise ValueError(
                f"Nautilus product scope has no continuous signal product path: {scope}"
            )
        result.extend((
            {"scope_ref": scope, "role": "signal", "paths": sorted(entry["signal_paths"]),
             "strategy_ids": sorted(entry["strategy_ids"])},
            {"scope_ref": scope, "role": "execution", "paths": sorted(entry["execution_paths"]),
             "strategy_ids": sorted(entry["strategy_ids"])},
        ))
    return result



def signal_products_for_staging(requests):
    return tuple(dict.fromkeys(
        str(path)
        for request in requests
        if isinstance(request, dict) and request.get("role") == "signal"
        for path in request.get("paths", ())
    ))
