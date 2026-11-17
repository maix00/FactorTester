"""Convert historical configuration payloads to the active schema."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from server.services.research_configurations import SCHEMA_VERSION, validate_payload

from .legacy_group_setting_keys import LEGACY_GROUP_SETTING_KEYS


def legacy_snapshot_to_payload(
    snapshot: dict, *, factor_family_alias: str, owner: str,
) -> dict[str, Any]:
    """One-time migration adapter. Runtime APIs never call this function."""
    source = deepcopy(snapshot)
    backtest = deepcopy(source)
    setting_keys = LEGACY_GROUP_SETTING_KEYS
    execution_settings = deepcopy(source.get("local_settings") or source.get("settings") or {})
    for key in setting_keys:
        if key in source and key not in execution_settings:
            execution_settings[key] = deepcopy(source[key])
        backtest.pop(key, None)
    backtest.pop("local_settings", None)
    backtest.pop("settings", None)
    backtest["execution"] = {"settings": execution_settings}
    group_settings = source.get("group_settings")
    if isinstance(group_settings, dict):
        groups = group_settings.get("groups")
        if isinstance(groups, list):
            submissions = {
                str(item.get("id") or ""): item
                for item in (source.get("submissions") or []) if isinstance(item, dict)
            }
            normalized = []
            selections = {}
            for item in groups:
                if not isinstance(item, dict):
                    continue
                group = deepcopy(item)
                if "splitCount" not in group and "groupCount" in group:
                    group["splitCount"] = int(group["groupCount"])
                    group["groupIndex"] = int(group.get("groupIndex") or 0) + 1
                submission = submissions.get(str(group.get("testerId") or ""))
                if not isinstance(group.get("product_path_selection"), dict) and submission:
                    selection = deepcopy(submission)
                    sid = str(selection.get("product_path_selection_id") or selection.get("id") or group.get("testerId") or "")
                    selection["product_path_selection_id"] = sid
                    group["product_path_selection"] = selection
                    selections[sid] = selection
                normalized.append(group)
            backtest["groups"] = normalized
            if selections:
                backtest["product_selections"] = selections
        if isinstance(group_settings.get("lsConfigs"), list):
            backtest["ls_configs"] = deepcopy(group_settings["lsConfigs"])
    factor_aliases: set[str] = set()
    for group in backtest.get("groups") or []:
        if isinstance(group, dict):
            candidates = group.get("factorAliases")
            if candidates is None:
                candidates = group.get("factor_aliases")
            if candidates is None:
                candidates = [group.get("factorAlias") or group.get("factor_alias")]
            if not isinstance(candidates, list):
                candidates = [candidates]
            factor_aliases.update(
                str(alias).strip() for alias in candidates if str(alias or "").strip()
            )
    for candidate in source.get("factor_candidates") or []:
        if isinstance(candidate, dict):
            alias = str(candidate.get("alias") or "").strip()
            if alias:
                factor_aliases.add(alias)
    for key in ("factor_alias", "factorAlias"):
        alias = str(source.get(key) or "").strip()
        if alias:
            factor_aliases.add(alias)
    from server.services.factor_revisions import _load_revision_definition
    from tools.factors.formula_identity import freeze_factor_identity

    frozen_by_alias: dict[str, dict[str, Any]] = {}
    aliases_by_family: dict[str, list[str]] = {}
    for alias in sorted(factor_aliases):
        family = alias.split("|", 1)[0] or factor_family_alias
        aliases_by_family.setdefault(family, []).append(alias)
    for family, aliases in aliases_by_family.items():
        definition = _load_revision_definition(
            family_ref=family,
            factor_aliases=aliases,
            owner=owner,
        )
        for resolved in definition["resolved_factors"]:
            alias = str(resolved["factor_alias"])
            frozen_by_alias[alias] = freeze_factor_identity(
                owner_ref=str(definition["factor_owner_ref"]),
                family_alias=str(definition["factor_family_alias"]),
                factor_alias=alias,
                family_formula_fingerprint=str(
                    definition["family_formula_fingerprint"]
                ),
                self_formula_fingerprint=str(
                    resolved["self_formula_fingerprint"]
                ),
                params=resolved["params"],
            )
    refs_by_alias = {
        alias: record["ref"] for alias, record in frozen_by_alias.items()
    }
    for group in backtest.get("groups") or []:
        if not isinstance(group, dict):
            continue
        aliases = group.pop("factorAliases", None)
        if aliases is None:
            aliases = group.pop("factor_aliases", None)
        primary = group.pop("factorAlias", None) or group.pop("factor_alias", None)
        values = aliases if isinstance(aliases, list) else [primary]
        group["factor_candidate_refs"] = [
            refs_by_alias[str(alias).strip()]
            for alias in values if str(alias or "").strip() in refs_by_alias
        ]
    backtest.pop("factor", None)
    backtest.pop("factor_alias", None)
    backtest.pop("factorAlias", None)
    execution_settings.pop("factor", None)
    execution_settings.pop("factor_candidates", None)
    backtest["execution"] = {"settings": execution_settings}
    return {
        "schema_version": SCHEMA_VERSION,
        "shared": {
            "factors": [frozen_by_alias[alias] for alias in sorted(frozen_by_alias)],
        },
        "analyses": {"backtest": backtest},
        "ui": source,
    }


def _repair_registered_backtest_settings(payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Repair canonical records produced by the pre-scope migration."""
    value = deepcopy(payload)
    backtest = (value.get("analyses") or {}).get("backtest")
    if not isinstance(backtest, dict):
        return value, False
    execution = deepcopy(backtest.get("execution") or {})
    execution_settings = deepcopy(
        execution.get("settings") or backtest.get("local_settings") or backtest.get("settings") or {}
    )
    changed = "local_settings" in backtest or "settings" in backtest
    for key in LEGACY_GROUP_SETTING_KEYS:
        if key not in backtest:
            continue
        if key not in execution_settings:
            execution_settings[key] = deepcopy(backtest[key])
        backtest.pop(key, None)
        changed = True
    if changed:
        backtest.pop("local_settings", None)
        backtest.pop("settings", None)
        backtest["execution"] = {"settings": execution_settings}
        validate_payload(value)
    return value, changed


def migrate_execution_settings_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Convert one editable schema-v2 payload to the schema-v3 execution shape."""
    value = deepcopy(payload)
    analyses = value.get("analyses")
    if not isinstance(analyses, dict):
        analyses = {}
        value["analyses"] = analyses
    for analysis in analyses.values():
        if not isinstance(analysis, dict):
            continue
        execution = deepcopy(analysis.get("execution") or {})
        settings = deepcopy(execution.get("settings") or {})
        for legacy_key in ("local_settings", "settings"):
            legacy = analysis.pop(legacy_key, None)
            if isinstance(legacy, dict):
                for key, item in legacy.items():
                    settings.setdefault(key, deepcopy(item))
        execution["settings"] = settings
        analysis["execution"] = execution
    value["schema_version"] = SCHEMA_VERSION
    return validate_payload(value)
