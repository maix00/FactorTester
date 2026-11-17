"""Optional Nautilus feed contract for source-owned adapters.

Only metadata and a loader protocol are defined here. Importing this module
does not load Nautilus, TradeResearch internals, plugins or market data.
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
from types import MappingProxyType
from typing import Literal, Protocol


@dataclass(frozen=True, slots=True)
class NautilusAdapterContract:
    """Source-owned declaration of one verified Nautilus feed adapter.

    The source owns its physical schema and time semantics. The bridge only
    compares this declaration with the catalog projection before admitting it.
    """

    member_key: str
    adapter_id: str
    frequency: str
    sampling_mode: str
    data_kind: str
    market_depth: str
    delivery_mode: str
    timezone: str
    layout: str
    naming_scheme: str
    required_time_columns: tuple[tuple[str, str], ...]
    required_data_columns: tuple[tuple[str, str], ...]
    clock_policy: str
    product_scope: str
    instrument_scope: str = "unspecified"
    bar_time_semantics: str = "unspecified"
    raw_timestamp_unit: str = "unspecified"
    supported_book_types: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CatalogMemberRef:
    """One staged contract catalog with explicit source and product identity."""

    authority: str
    bundle_id: str
    member_id: str
    product_ref: str
    source_product_ref: str
    contract_uid: str
    catalog_dir: Path
    bar_type: str
    source_revision: str | None = None
    bundle_version: str = ""
    bundle_fingerprint: str = ""
    source_manager_id: str = ""
    source_node_id: str = ""
    source_installation_ref: str = ""

    def __post_init__(self) -> None:
        for name in (
            "authority", "bundle_id", "member_id", "product_ref",
            "source_product_ref", "contract_uid", "bar_type",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"catalog member {name} must be a non-empty string")
        if not isinstance(self.catalog_dir, Path):
            raise TypeError("catalog_dir must be a Path")
        for name in (
            "bundle_version", "bundle_fingerprint", "source_manager_id",
            "source_node_id", "source_installation_ref",
        ):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"catalog member {name} must be a string")
        revision = self.source_revision
        if revision is not None and (
            not isinstance(revision, str) or not revision.strip()
        ):
            raise ValueError("source_revision must be a non-empty string or None")


@dataclass(frozen=True, slots=True)
class ContinuousAdjustmentPolicy:
    """Versioned adjustment semantics frozen for a signal data stream."""

    schema_version: int = 1
    method: str = "ratio"
    direction: str = "forward"
    price_basis: str = "previous_trading_day_close"
    anchor: str = "latest_contract"
    ratio_numerator: str | None = "previous_active_contract_end_close"
    ratio_denominator: str | None = "new_contract_previous_trading_day_close"
    provenance: str | None = "sources/LocalCNFutures/scripts/generate_main.py"

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ValueError("unsupported continuous adjustment policy version")
        for name in ("method", "direction", "price_basis", "anchor"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"continuous adjustment {name} must be non-empty")
        for name in ("ratio_numerator", "ratio_denominator", "provenance"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"continuous adjustment {name} must be non-empty or None")

    @classmethod
    def default(cls) -> "ContinuousAdjustmentPolicy":
        """GenerateMain's stored default: front adjusted to the latest contract."""
        return cls()

    @classmethod
    def causal(cls) -> "ContinuousAdjustmentPolicy":
        """Append-stable back adjustment for causal streaming calculations."""
        return cls(direction="backward", anchor="first_contract")

    @classmethod
    def raw(cls) -> "ContinuousAdjustmentPolicy":
        return cls(
            method="none", direction="none", price_basis="raw_close",
            anchor="none", ratio_numerator=None, ratio_denominator=None,
            provenance=None,
        )

    @classmethod
    def from_value(cls, value: object) -> "ContinuousAdjustmentPolicy":
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise ValueError("continuous adjustment policy must be an object")
        allowed = {
            "schema_version", "method", "direction", "price_basis", "anchor",
            "ratio_numerator", "ratio_denominator", "provenance",
        }
        if set(value) - allowed:
            raise ValueError("continuous adjustment policy contains unsupported fields")
        try:
            return cls(**dict(value))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid continuous adjustment policy: {exc}") from exc

    def manifest(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "method": self.method,
            "direction": self.direction,
            "price_basis": self.price_basis,
            "anchor": self.anchor,
            "ratio_numerator": self.ratio_numerator,
            "ratio_denominator": self.ratio_denominator,
            "provenance": self.provenance,
        }


@dataclass(frozen=True, slots=True)
class TermCurveCatalogRef:
    """One source-owned daily curve stream bound to an exact signal product."""

    authority: str
    bundle_id: str
    bundle_version: str
    bundle_fingerprint: str
    signal_member_id: str
    member_id: str
    source_product_ref: str
    product_ref: str
    installation_ref: str
    manager_id: str
    node_id: str
    source_revision: str
    catalog_dir: Path
    columns: tuple[str, ...]
    catalog_files: tuple[tuple[str, str, int, str], ...]
    count: int
    first_available_ns: int
    last_available_ns: int
    type_name: str = "FactorTermCurveSnapshot"

    def __post_init__(self) -> None:
        for name in (
            "authority", "bundle_id", "bundle_version", "signal_member_id",
            "member_id", "source_product_ref", "product_ref", "source_revision",
            "type_name",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"term-curve catalog {name} must be non-empty")
        for name in ("installation_ref", "manager_id", "node_id"):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"term-curve catalog {name} must be a string")
        digest = self.bundle_fingerprint.removeprefix("sha256:")
        if (not isinstance(self.bundle_fingerprint, str)
                or not self.bundle_fingerprint.startswith("sha256:")
                or len(digest) != 64
                or any(char not in "0123456789abcdefABCDEF" for char in digest)):
            raise ValueError("term-curve catalog bundle_fingerprint must be sha256")
        if not isinstance(self.catalog_dir, Path):
            raise TypeError("term-curve catalog_dir must be a Path")
        if not isinstance(self.columns, tuple) or not self.columns or any(
            not isinstance(value, str) or not value.strip() for value in self.columns
        ) or len(set(self.columns)) != len(self.columns):
            raise ValueError("term-curve columns must be a non-empty unique tuple")
        if not isinstance(self.catalog_files, tuple) or not self.catalog_files or any(
            not isinstance(item, tuple) or len(item) != 4
            or not isinstance(item[0], str) or not item[0]
            or PurePosixPath(item[0]).is_absolute()
            or ".." in PurePosixPath(item[0]).parts
            or not isinstance(item[1], str) or not item[1]
            or type(item[2]) is not int or item[2] < 0
            or not isinstance(item[3], str) or len(item[3]) != 64
            or any(char not in "0123456789abcdefABCDEF" for char in item[3])
            for item in self.catalog_files
        ):
            raise ValueError("term-curve catalog files must be relative path/type tuples")
        if type(self.count) is not int or self.count <= 0:
            raise ValueError("term-curve catalog count must be positive")
        if (type(self.first_available_ns) is not int
                or type(self.last_available_ns) is not int
                or self.first_available_ns < 0
                or self.last_available_ns < self.first_available_ns):
            raise ValueError("term-curve catalog availability range is invalid")

    def replay_input(self) -> dict[str, object]:
        return {
            "root": self.catalog_dir,
            "receipt": {"catalog_files": tuple({
                "path": path, "type_name": type_name, "bytes": size,
                "sha256": digest,
            } for path, type_name, size, digest in self.catalog_files)},
            "type_name": self.type_name,
            "count": self.count,
            "first_available_ns": self.first_available_ns,
            "last_available_ns": self.last_available_ns,
            "product_refs": (self.product_ref,),
            "columns": self.columns,
            "identity": {
                "authority": self.authority,
                "bundle_id": self.bundle_id,
                "bundle_version": self.bundle_version,
                "bundle_fingerprint": self.bundle_fingerprint,
                "signal_member_id": self.signal_member_id,
                "member_id": self.member_id,
                "source_product_ref": self.source_product_ref,
                "installation_ref": self.installation_ref,
                "manager_id": self.manager_id,
                "node_id": self.node_id,
                "source_revision": self.source_revision,
            },
        }


@dataclass(frozen=True, slots=True)
class SignalCatalogRef:
    """One source-owned series variant; never an execution instrument.

    ``product_ref`` identifies this factor-axis series, while
    ``source_product_ref`` and ``series_ref`` preserve its underlying product
    and source-declared continuous-series variant.
    """

    authority: str
    bundle_id: str
    member_id: str
    series_ref: str
    product_ref: str
    source_product_ref: str
    instrument_id: str
    catalog_dir: Path
    bar_type: str
    price_basis: str
    source_revision: str | None = None
    adjustment_policy: ContinuousAdjustmentPolicy = field(
        default_factory=ContinuousAdjustmentPolicy.default,
    )
    bundle_version: str = ""
    bundle_fingerprint: str = ""
    source_manager_id: str = ""
    source_node_id: str = ""
    source_installation_ref: str = ""
    term_curve_catalog: TermCurveCatalogRef | None = None

    def __post_init__(self) -> None:
        for name in (
            "authority", "bundle_id", "member_id", "series_ref", "product_ref",
            "source_product_ref", "instrument_id", "bar_type", "price_basis",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"signal catalog {name} must be a non-empty string")
        if not isinstance(self.catalog_dir, Path):
            raise TypeError("signal catalog_dir must be a Path")
        if not isinstance(self.adjustment_policy, ContinuousAdjustmentPolicy):
            raise TypeError("signal adjustment_policy must be a ContinuousAdjustmentPolicy")
        for name in (
            "bundle_version", "bundle_fingerprint", "source_manager_id",
            "source_node_id", "source_installation_ref",
        ):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"signal {name} must be a string")
        if self.term_curve_catalog is not None and not isinstance(
            self.term_curve_catalog, TermCurveCatalogRef,
        ):
            raise TypeError("signal term_curve_catalog must be a TermCurveCatalogRef or None")
        revision = self.source_revision
        if revision is not None and (
            not isinstance(revision, str) or not revision.strip()
        ):
            raise ValueError("signal source_revision must be a non-empty string or None")


@dataclass(frozen=True, slots=True)
class ExecutionRouteRef:
    """Point-in-time route from a logical signal product to a listed contract."""

    signal_ref: SignalCatalogRef
    execution_ref: CatalogMemberRef
    effective_at_ns: int
    observed_at_ns: int
    mapping_ref: str
    availability_basis: Literal["source_timestamp", "first_bar_observation"]

    def __post_init__(self) -> None:
        if not isinstance(self.signal_ref, SignalCatalogRef):
            raise TypeError("execution route signal_ref must be a SignalCatalogRef")
        if not isinstance(self.execution_ref, CatalogMemberRef):
            raise TypeError("execution route execution_ref must be a CatalogMemberRef")
        if not isinstance(self.mapping_ref, str) or not self.mapping_ref.strip():
            raise ValueError("execution route mapping_ref must be a non-empty string")
        if type(self.effective_at_ns) is not int or type(self.observed_at_ns) is not int:
            raise TypeError("execution route timestamps must be integer nanoseconds")
        if self.effective_at_ns < 0 or self.observed_at_ns < 0:
            raise ValueError("execution route timestamps must be non-negative")
        if self.availability_basis not in {"source_timestamp", "first_bar_observation"}:
            raise ValueError("execution route availability basis is unsupported")

    @property
    def product_ref(self) -> str:
        return self.signal_ref.product_ref

    @property
    def contract_uid(self) -> str:
        return self.execution_ref.contract_uid


@dataclass(frozen=True, slots=True)
class CatalogSet:
    """Explicit signal and execution catalogs; never silently drops a contract."""

    refs: tuple[CatalogMemberRef, ...]
    signal_refs: tuple[SignalCatalogRef, ...] = ()
    execution_routes: tuple[ExecutionRouteRef, ...] = ()
    _route_index: Mapping[
        str, tuple[tuple[int, ...], tuple[ExecutionRouteRef, ...]]
    ] = field(default_factory=dict, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.refs, tuple):
            raise TypeError("CatalogSet.refs must be a tuple")
        if any(not isinstance(item, CatalogMemberRef) for item in self.refs):
            raise TypeError("CatalogSet.refs contains a non-CatalogMemberRef")
        if not isinstance(self.signal_refs, tuple) or any(
            not isinstance(item, SignalCatalogRef) for item in self.signal_refs
        ):
            raise TypeError("CatalogSet.signal_refs contains a non-SignalCatalogRef")
        if not isinstance(self.execution_routes, tuple) or any(
            not isinstance(item, ExecutionRouteRef) for item in self.execution_routes
        ):
            raise TypeError("CatalogSet.execution_routes contains an invalid route")
        identities = set()
        catalog_ref_set = set()
        for item in self.refs:
            identity = (
                item.authority, item.bundle_id, item.member_id,
                item.bundle_version, item.bundle_fingerprint,
                item.source_manager_id, item.source_node_id, item.source_installation_ref,
                item.source_product_ref, item.contract_uid, item.bar_type,
            )
            if identity in identities:
                raise ValueError("duplicate catalog member reference")
            identities.add(identity)
            catalog_ref_set.add(item)
        del identities

        signal_identities = set()
        signal_products = set()
        signal_ref_set = set()
        for item in self.signal_refs:
            identity = (
                item.authority, item.bundle_id, item.member_id,
                item.bundle_version, item.bundle_fingerprint,
                item.source_manager_id, item.source_node_id, item.source_installation_ref,
                item.series_ref, item.source_product_ref,
                item.instrument_id, item.bar_type,
            )
            if identity in signal_identities:
                raise ValueError("duplicate signal catalog reference")
            signal_identities.add(identity)
            if item.product_ref in signal_products:
                raise ValueError(
                    "signal product_ref must distinguish same-named products from different sources"
                )
            signal_products.add(item.product_ref)
            signal_ref_set.add(item)
            term = item.term_curve_catalog
            if term is not None and (
                term.authority != item.authority
                or term.bundle_id != item.bundle_id
                or term.bundle_version != item.bundle_version
                or term.bundle_fingerprint != item.bundle_fingerprint
                or term.signal_member_id != item.member_id
                or term.source_product_ref != item.source_product_ref
                or term.product_ref != item.product_ref
                or term.installation_ref != item.source_installation_ref
                or term.manager_id != item.source_manager_id
                or term.node_id != item.source_node_id
            ):
                raise ValueError("term-curve catalog identity differs from its signal product")
        del signal_identities, signal_products

        routes_by_product: dict[str, list[ExecutionRouteRef]] = {}
        for route in self.execution_routes:
            if route.signal_ref not in signal_ref_set:
                raise ValueError("execution route has no matching signal catalog identity")
            if route.execution_ref not in catalog_ref_set:
                raise ValueError("execution route has no matching physical catalog identity")
            routes_by_product.setdefault(route.product_ref, []).append(route)
        del catalog_ref_set, signal_ref_set
        for routes in routes_by_product.values():
            observations = set()
            for route in routes:
                observation = (route.effective_at_ns, route.observed_at_ns)
                if observation in observations:
                    raise ValueError("execution route effective/observed time is ambiguous")
                observations.add(observation)
        route_index = {}
        for product_ref, routes in routes_by_product.items():
            ordered = sorted(
                routes,
                key=lambda item: (
                    max(item.effective_at_ns, item.observed_at_ns),
                    item.effective_at_ns, item.observed_at_ns,
                ),
            )
            availability: list[int] = []
            best_at_prefix: list[ExecutionRouteRef] = []
            best: ExecutionRouteRef | None = None
            for route in ordered:
                availability.append(max(route.effective_at_ns, route.observed_at_ns))
                if best is None or (
                    route.effective_at_ns, route.observed_at_ns
                ) > (best.effective_at_ns, best.observed_at_ns):
                    best = route
                best_at_prefix.append(best)
            route_index[product_ref] = (tuple(availability), tuple(best_at_prefix))
        del routes_by_product
        object.__setattr__(self, "_route_index", MappingProxyType(route_index))

    def products(self) -> tuple[str, ...]:
        # Signal dimensions drive FactorActor. Physical execution contracts stay
        # a separate set and must not duplicate the logical product axis.
        if self.signal_refs:
            return tuple(item.product_ref for item in self.signal_refs)
        return tuple(dict.fromkeys(item.product_ref for item in self.refs))

    def by_product(self, product_ref: str) -> tuple[CatalogMemberRef, ...]:
        return tuple(item for item in self.refs if item.product_ref == product_ref)

    def route_at(self, product_ref: str, available_at_ns: int) -> ExecutionRouteRef:
        """Resolve the best effective, knowable mapping in O(log route count)."""
        if type(available_at_ns) is not int or available_at_ns < 0:
            raise ValueError("signal availability must be non-negative integer nanoseconds")
        index = self._route_index.get(product_ref)
        if index is None:
            raise ValueError(
                f"no point-in-time execution route for {product_ref} at {available_at_ns}"
            )
        availability, best_at_prefix = index
        position = bisect_right(availability, available_at_ns) - 1
        if position < 0:
            raise ValueError(
                f"no point-in-time execution route for {product_ref} at {available_at_ns}"
            )
        return best_at_prefix[position]


@dataclass(frozen=True, slots=True)
class CatalogStagingRequest:
    """One immutable set of source contract references to stage."""

    paths: tuple[str, ...]
    role: Literal["signal", "execution"] = "execution"

    def __post_init__(self) -> None:
        if not isinstance(self.paths, tuple):
            raise TypeError("catalog staging paths must be a tuple")
        if not self.paths or any(
            not isinstance(path, str) or not path.strip() for path in self.paths
        ):
            raise ValueError("catalog staging paths must be non-empty strings")
        if self.role not in {"signal", "execution"}:
            raise ValueError("catalog staging role must be signal or execution")


@dataclass(frozen=True, slots=True)
class CatalogHistoryRequirement:
    """Alpha-derived, source-neutral history units for catalog prefetch."""

    source_bars: int = 0
    trading_days: int = 0
    elapsed_ns: int = 0
    full_partitions: int = 0

    def __post_init__(self) -> None:
        for name in ("source_bars", "trading_days", "elapsed_ns", "full_partitions"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"catalog history {name} must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class CatalogSettlementPin:
    """One physical contract's official settlement coverage and content identity."""

    contract_uid: str
    source_sha256: str
    trading_days: tuple[str, ...]
    settlement_records_sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.contract_uid, str) or not self.contract_uid.strip():
            raise ValueError("invalid settlement contract identity")
        if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
               for value in (self.source_sha256, self.settlement_records_sha256)):
            raise ValueError("invalid frozen settlement hash")
        try:
            days = self.trading_days
            if (not isinstance(days, tuple) or tuple(sorted(set(days))) != days
                    or any(date.fromisoformat(day).isoformat() != day for day in days)):
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise ValueError("invalid frozen settlement dates") from exc
        if not days and self.settlement_records_sha256 != sha256(b"[]").hexdigest():
            raise ValueError("empty settlement coverage requires the empty record hash")

    @classmethod
    def from_manifest(cls, value: Mapping[str, object]) -> CatalogSettlementPin:
        if not isinstance(value, Mapping) or set(value) != {
            "contract_uid", "source_sha256", "trading_days", "settlement_records_sha256",
        } or not isinstance(value["trading_days"], list):
            raise ValueError("invalid settlement pin")
        return cls(
            contract_uid=value["contract_uid"],
            source_sha256=value["source_sha256"],
            trading_days=tuple(value["trading_days"]),
            settlement_records_sha256=value["settlement_records_sha256"],
        )

    def manifest(self) -> dict[str, object]:
        return {
            "contract_uid": self.contract_uid,
            "source_sha256": self.source_sha256,
            "trading_days": list(self.trading_days),
            "settlement_records_sha256": self.settlement_records_sha256,
        }


@dataclass(frozen=True, slots=True)
class CatalogLoadRequest:
    """Immutable request; a loader must enforce the total Bar budget while staging."""

    source_key: str
    frequency: str
    bundle_id: str
    bundle_version: str
    bundle_fingerprint: str
    member_id: str
    related_members: tuple[str, ...]
    staging_requests: tuple[CatalogStagingRequest, ...]
    start_utc: str
    end_utc: str
    start_ns: int
    end_ns: int
    target_root: Path
    max_input_bars: int | None = None
    signal_member_id: str | None = None
    source_authority: str = ""
    source_manager_id: str = ""
    source_node_id: str = ""
    source_installation_ref: str = ""
    term_columns: tuple[str, ...] = ()
    performance_start_ns: int | None = None
    history_requirement: CatalogHistoryRequirement | None = None
    settlement_inputs: Mapping[str, CatalogSettlementPin | None] | None = None
    settlement_rule_set_ref: str | None = None
    settlement_input_provider: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.source_key, str) or not self.source_key:
            raise ValueError("catalog source is required")
        if not isinstance(self.frequency, str) or not self.frequency:
            raise ValueError("catalog frequency is required")
        for name in ("bundle_id", "bundle_version", "member_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"catalog {name} is required")
        if not isinstance(self.bundle_fingerprint, str) or not self.bundle_fingerprint.startswith("sha256:"):
            raise ValueError("catalog bundle_fingerprint must be sha256")
        for name in (
            "source_authority", "source_manager_id", "source_node_id",
            "source_installation_ref",
        ):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"catalog {name} must be a string")
        if not isinstance(self.related_members, tuple) or any(
            not isinstance(value, str) or not value.strip() for value in self.related_members
        ):
            raise TypeError("catalog related_members must be a tuple of non-empty strings")
        if not isinstance(self.staging_requests, tuple) or any(
            not isinstance(value, CatalogStagingRequest) for value in self.staging_requests
        ):
            raise TypeError("catalog staging_requests must be a tuple of requests")
        if not isinstance(self.term_columns, tuple) or any(
            not isinstance(value, str) or not value.strip() for value in self.term_columns
        ) or len(set(self.term_columns)) != len(self.term_columns):
            raise ValueError("catalog term_columns must be a tuple of unique names")
        if type(self.start_ns) is not int or type(self.end_ns) is not int:
            raise TypeError("catalog bounds must be integers")
        if self.start_ns > self.end_ns:
            raise ValueError("catalog range ends before its start")
        if (self.performance_start_ns is not None
                and type(self.performance_start_ns) is not int):
            raise TypeError("catalog performance start must be an integer nanosecond timestamp")
        if (self.performance_start_ns is not None
                and not self.start_ns <= self.performance_start_ns <= self.end_ns):
            raise ValueError("catalog performance start must be inside its input range")
        if (self.history_requirement is not None
                and not isinstance(self.history_requirement, CatalogHistoryRequirement)):
            raise TypeError("catalog history requirement must use CatalogHistoryRequirement")
        if self.settlement_inputs is not None:
            if (not isinstance(self.settlement_rule_set_ref, str)
                    or not self.settlement_rule_set_ref.strip()):
                raise ValueError("catalog settlement inputs require a frozen rule snapshot")
            if not isinstance(self.settlement_inputs, Mapping) or any(
                not isinstance(instrument, str) or not instrument.strip()
                or (pin is not None and not isinstance(pin, CatalogSettlementPin))
                for instrument, pin in self.settlement_inputs.items()
            ):
                raise ValueError("catalog requires typed settlement inputs")
            object.__setattr__(self, "settlement_inputs", MappingProxyType(dict(self.settlement_inputs)))
        elif self.settlement_rule_set_ref is not None:
            raise ValueError("catalog settlement rule snapshot requires frozen inputs")
        if self.settlement_input_provider is not None and (
            self.settlement_inputs is None
            or not isinstance(self.settlement_input_provider, str)
            or ":" not in self.settlement_input_provider
        ):
            raise ValueError("invalid catalog settlement input provider")
        if not isinstance(self.target_root, Path):
            raise TypeError("catalog target_root must be a Path")
        if self.max_input_bars is not None and (type(self.max_input_bars) is not int or self.max_input_bars < 1):
            raise ValueError("catalog total Bar budget must be a positive integer")
        has_signals = any(item.role == "signal" for item in self.staging_requests)
        if has_signals and (
            not isinstance(self.signal_member_id, str) or not self.signal_member_id.strip()
        ):
            raise ValueError("signal staging requires its own source member identity")


# The loader is source-owned; no engine or platform domain objects cross this
# boundary. Paths identify the output catalog, never a centrally guessed input.
class NautilusCatalogLoader(Protocol):
    def __call__(self, request: CatalogLoadRequest) -> CatalogSet: ...


__all__ = [
    "CatalogMemberRef",
    "CatalogSet",
    "CatalogLoadRequest",
    "CatalogSettlementPin",
    "CatalogHistoryRequirement",
    "ContinuousAdjustmentPolicy",
    "CatalogStagingRequest",
    "ExecutionRouteRef",
    "NautilusAdapterContract",
    "NautilusCatalogLoader",
    "SignalCatalogRef",
]
