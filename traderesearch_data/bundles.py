"""Engine-neutral installed Bundle metadata. Discovery never imports plugins."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_MODULE = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*$")
_VALUE_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,63}$")
_FACTOR_TOKEN = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,15}$")
_LOCALE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
KINDS = frozenset({"market_data", "instrument_definitions", "historical_rules", "settlement_data"})
MAX_MANIFEST_BYTES = 1_048_576
MAX_BUNDLES = 256
MAX_INVENTORY_BYTES = 16 * MAX_MANIFEST_BYTES
MAX_DATA_COLUMNS_PER_MEMBER = 128

@dataclass(frozen=True, slots=True)
class ProductBinding:
    product_ref: str
    member_id: str
    source_product_ref: str

@dataclass(frozen=True, slots=True)
class UpdatePolicy:
    mode: str
    revision_policy: str
    max_staleness_seconds: int | None
    replay_policy: str

@dataclass(frozen=True, slots=True)
class AdjustmentSemantics:
    state: str
    method: str | None
    direction: str | None
    price_basis: str | None
    anchor: str | None
    ratio_numerator: str | None
    ratio_denominator: str | None
    provenance: str | None

@dataclass(frozen=True, slots=True)
class BundleDataColumn:
    key: str
    value_type: str
    source_column: str | None
    native_column: str | None
    factor_name_token: str | None
    adjustment: AdjustmentSemantics | None
    labels: tuple[tuple[str, str], ...] = ()

@dataclass(frozen=True, slots=True)
class BundleMember:
    id: str
    kind: str
    data_type: str
    frequency: str | None
    related_members: tuple[str, ...]
    update_policy: UpdatePolicy
    integrations: tuple[tuple[str, str], ...]
    data_columns: tuple[BundleDataColumn, ...] = ()
    labels: tuple[tuple[str, str], ...] = ()

@dataclass(frozen=True, slots=True)
class BundleManifest:
    bundle_id: str
    version: str
    label: str
    provisioner: str
    execution_location: str
    entrypoints: tuple[str, ...]
    members: tuple[BundleMember, ...]
    product_bindings: tuple[ProductBinding, ...]
    labels: tuple[tuple[str, str], ...] = ()
    schema_version: int = 1


def bundle_content_fingerprint(bundle: BundleManifest) -> str:
    """Canonical metadata fingerprint; not a market-content revision."""
    payload = json.dumps(
        asdict(bundle), sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _object(
    value: Any, keys: set[str], name: str, *, optional: set[str] | None = None,
) -> dict[str, Any]:
    optional = optional or set()
    if (not isinstance(value, dict) or not keys.issubset(value)
            or set(value) - keys - optional):
        raise ValueError(f"{name}: invalid fields")
    return value


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 2048 or any(ord(c) < 32 for c in value):
        raise ValueError(f"{name}: invalid text")
    return value


def _id(value: Any, name: str) -> str:
    value = _text(value, name)
    if not _ID.fullmatch(value):
        raise ValueError(f"{name}: invalid identifier")
    return value


def _array(value: Any, name: str) -> list[Any]:
    if not isinstance(value, list) or len(value) > 10_000:
        raise ValueError(f"{name}: invalid array")
    return value


def _labels(value: Any, name: str) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, dict) or len(value) > 16:
        raise ValueError(f"{name}: invalid localized labels")
    normalized: dict[str, str] = {}
    for locale, label in value.items():
        if not isinstance(locale, str) or not _LOCALE.fullmatch(locale):
            raise ValueError(f"{name}: invalid locale")
        key = locale.lower()
        if key in normalized:
            raise ValueError(f"{name}: duplicate locale")
        label = _text(label, f"{name}.{locale}")
        if len(label) > 256:
            raise ValueError(f"{name}: localized label exceeds limit")
        normalized[key] = label
    return tuple(sorted(normalized.items()))


def localized_bundle_label(
    labels: tuple[tuple[str, str], ...], language: str | None, fallback: str,
) -> str:
    """Resolve exact language, base language, English, then manifest fallback."""
    available = dict(labels)
    locale = str(language or "").replace("_", "-").lower()
    candidates = [locale]
    if "-" in locale:
        candidates.append(locale.split("-", 1)[0])
    candidates.append("en")
    return next((available[key] for key in candidates if key and available.get(key)), fallback)


def _data_column(raw: Any, *, localized: bool) -> BundleDataColumn:
    keys = {"key", "value_type", "source_column", "native_column", "factor_name_token", "adjustment"}
    item = _object(
        raw,
        keys,
        "data column",
        optional={"labels"} if localized else None,
    )
    key = _id(item["key"], "data column key")
    value_type = _text(item["value_type"], "data column value_type")
    if not _VALUE_TYPE.fullmatch(value_type):
        raise ValueError("invalid data column value_type")
    source_column = item["source_column"]
    native_column = item["native_column"]
    token = item["factor_name_token"]
    if source_column is not None:
        source_column = _text(source_column, "data column source_column")
    if native_column is not None:
        native_column = _id(native_column, "data column native_column")
    if source_column is None and native_column is None:
        raise ValueError("data column requires source_column or native_column")
    if token is not None:
        token = _text(token, "data column factor_name_token")
        if not _FACTOR_TOKEN.fullmatch(token):
            raise ValueError("invalid data column factor_name_token")
    adjustment_raw = item["adjustment"]
    adjustment = None
    if adjustment_raw is not None:
        value = _object(
            adjustment_raw,
            {"state", "method", "direction", "price_basis", "anchor", "provenance"},
            "data column adjustment",
            optional={"ratio_numerator", "ratio_denominator"},
        )
        state = value["state"]
        if not isinstance(state, str) or state not in {"raw", "adjusted"}:
            raise ValueError("invalid data column adjustment state")
        fields = (
            "method", "direction", "price_basis", "anchor",
            "ratio_numerator", "ratio_denominator", "provenance",
        )
        values = {}
        for name in fields:
            field = value.get(name)
            values[name] = None if field is None else _text(field, f"adjustment {name}")
        required_policy = ("method", "direction", "price_basis", "anchor", "provenance")
        selectors = (values["ratio_numerator"], values["ratio_denominator"])
        if state == "raw" and any(values.values()):
            raise ValueError("raw data column cannot declare adjustment policy")
        if state == "adjusted" and not all(values[name] for name in required_policy):
            raise ValueError("adjusted data column requires complete adjustment semantics")
        if any(selectors) and not all(selectors):
            raise ValueError("adjustment ratio selectors must declare numerator and denominator")
        adjustment = AdjustmentSemantics(state=state, **values)
    return BundleDataColumn(
        key=key,
        value_type=value_type,
        source_column=source_column,
        native_column=native_column,
        factor_name_token=token,
        adjustment=adjustment,
        labels=_labels(item["labels"], "data column labels") if "labels" in item else (),
    )


def parse_bundle_manifest(value: Any) -> BundleManifest:
    root_keys = {"schema_version", "bundle_id", "version", "label", "provisioner", "execution_location", "entrypoints", "members", "product_bindings"}
    root = _object(value, root_keys, "bundle", optional={"labels"})
    schema_version = root["schema_version"]
    if type(schema_version) is not int or schema_version not in {1, 2, 3}:
        raise ValueError("unsupported bundle schema_version")
    if schema_version < 3 and "labels" in root:
        raise ValueError("localized Bundle labels require schema_version 3")
    if not isinstance(root["provisioner"], str) or not isinstance(root["execution_location"], str) or root["provisioner"] not in {"platform", "user"} or root["execution_location"] not in {"server", "client"}:
        raise ValueError("invalid Bundle provisioner or execution_location")
    entrypoints = tuple(_text(item, "entrypoint") for item in _array(root["entrypoints"], "entrypoints"))
    if len(set(entrypoints)) != len(entrypoints) or any(not _MODULE.fullmatch(item) for item in entrypoints):
        raise ValueError("invalid or duplicate module entrypoint")
    members = []
    for raw in _array(root["members"], "members"):
        member_keys = {"id", "kind", "data_type", "frequency", "related_members", "integrations", "update_policy"}
        if schema_version >= 2:
            member_keys.add("data_columns")
        item = _object(raw, member_keys, "member", optional={"labels"} if schema_version >= 3 else None)
        if not isinstance(item["kind"], str) or item["kind"] not in KINDS:
            raise ValueError("unknown member kind")
        frequency = None if item["frequency"] is None else _id(item["frequency"], "frequency")
        if item["kind"] != "market_data" and frequency is not None:
            raise ValueError("non-market members cannot declare a Bar frequency")
        data_type = _id(item["data_type"], "data_type")
        if item["kind"] == "market_data" and data_type == "bar" and frequency is None:
            raise ValueError("Bar member requires frequency")
        policy = _object(item["update_policy"], {"mode", "revision_policy", "max_staleness_seconds", "replay_policy"}, "update policy")
        if not isinstance(policy["mode"], str) or policy["mode"] not in {"immutable_snapshot", "mutable_history", "live_stream"}:
            raise ValueError("invalid source update mode")
        if not isinstance(policy["revision_policy"], str) or policy["revision_policy"] not in {"content_digest", "provider_revision", "unversioned"}:
            raise ValueError("invalid source revision policy")
        if not isinstance(policy["replay_policy"], str) or policy["replay_policy"] not in {"frozen_input", "recorded_stream", "not_declared"}:
            raise ValueError("invalid source replay policy")
        staleness = policy["max_staleness_seconds"]
        if staleness is not None and (type(staleness) is not int or staleness < 0):
            raise ValueError("invalid source staleness budget")
        if policy["mode"] == "immutable_snapshot" and policy["revision_policy"] == "unversioned":
            raise ValueError("immutable snapshot requires verifiable revision")
        if policy["mode"] == "live_stream" and policy["replay_policy"] == "frozen_input":
            raise ValueError("live source replay requires a recorded stream")
        update_policy = UpdatePolicy(policy["mode"], policy["revision_policy"], staleness, policy["replay_policy"])
        integrations = item["integrations"]
        if not isinstance(integrations, dict):
            raise ValueError("integrations must be an object")
        parsed_integrations = []
        for name, target in integrations.items():
            _id(name, "integration")
            module, separator, symbol = _text(target, "integration entrypoint").partition(":")
            if not separator or not _MODULE.fullmatch(module) or not _MODULE.fullmatch(symbol):
                raise ValueError("invalid integration entrypoint")
            parsed_integrations.append((name, target))
        raw_data_columns = _array(item.get("data_columns", []), "data_columns")
        if len(raw_data_columns) > MAX_DATA_COLUMNS_PER_MEMBER:
            raise ValueError("data column inventory exceeds per-member limit")
        data_columns = tuple(_data_column(column, localized=schema_version >= 3) for column in raw_data_columns)
        if item["kind"] != "market_data" and data_columns:
            raise ValueError("only market-data members can declare data columns")
        column_keys = [column.key for column in data_columns]
        tokens = [column.factor_name_token for column in data_columns if column.factor_name_token]
        if len(column_keys) != len(set(column_keys)) or len(tokens) != len(set(tokens)):
            raise ValueError("duplicate data column key or factor-name token")
        members.append(BundleMember(
            _id(item["id"], "member.id"), item["kind"], data_type, frequency,
            tuple(_id(ref, "related member") for ref in _array(item["related_members"], "related_members")),
            update_policy, tuple(sorted(parsed_integrations)), data_columns,
            _labels(item["labels"], "member labels") if "labels" in item else (),
        ))
    ids = {member.id for member in members}
    if not members or len(ids) != len(members):
        raise ValueError("empty or duplicate Bundle members")
    for member in members:
        if len(set(member.related_members)) != len(member.related_members) or member.id in member.related_members or not set(member.related_members) <= ids:
            raise ValueError("invalid Bundle member relationship")
    bindings = []
    seen = set()
    for raw in _array(root["product_bindings"], "product_bindings"):
        item = _object(raw, {"product_ref", "member_id", "source_product_ref"}, "product binding")
        binding = ProductBinding(_text(item["product_ref"], "product_ref"), _id(item["member_id"], "member_id"), _text(item["source_product_ref"], "source_product_ref"))
        key = (binding.member_id, binding.source_product_ref)
        if binding.member_id not in ids or key in seen:
            raise ValueError("unknown member or duplicate source product binding")
        seen.add(key)
        bindings.append(binding)
    return BundleManifest(
        _id(root["bundle_id"], "bundle_id"), _text(root["version"], "version"),
        _text(root["label"], "label"), root["provisioner"], root["execution_location"],
        entrypoints, tuple(members), tuple(bindings),
        _labels(root["labels"], "Bundle labels") if "labels" in root else (), schema_version,
    )


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def discover_bundle_manifests(root: Path) -> tuple[BundleManifest, ...]:
    """Inspect one metadata level; no module imports, data probes or activation."""
    root = root.resolve(strict=True)
    paths = sorted(root.glob("*/bundle.json"))
    if len(paths) > MAX_BUNDLES:
        raise ValueError("installed Bundle inventory exceeds limit")
    result = []
    seen = set()
    total_bytes = 0
    for path in paths:
        if not path.resolve(strict=True).is_relative_to(root):
            raise ValueError("Bundle manifest escapes installation root")
        with path.open("rb") as handle:
            data = handle.read(MAX_MANIFEST_BYTES + 1)
        if len(data) > MAX_MANIFEST_BYTES:
            raise ValueError("Bundle manifest exceeds size limit")
        total_bytes += len(data)
        if total_bytes > MAX_INVENTORY_BYTES:
            raise ValueError("Bundle inventory exceeds total metadata size limit")
        manifest = parse_bundle_manifest(json.loads(data, object_pairs_hook=_unique_object))
        if manifest.bundle_id in seen:
            raise ValueError(f"duplicate installed Bundle id: {manifest.bundle_id}")
        seen.add(manifest.bundle_id)
        result.append(manifest)
    return tuple(result)
