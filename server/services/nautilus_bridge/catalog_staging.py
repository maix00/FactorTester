"""Stage frozen RunSpec products into receipt-checked Nautilus catalogs."""

from __future__ import annotations

from datetime import date
from dataclasses import dataclass
import hashlib
from importlib import import_module
import json
from pathlib import Path
import shutil
from typing import Any, cast

from sources.registry import installed_bundles
from traderesearch_data.bundles import bundle_content_fingerprint
from traderesearch_data.execution import BundleInstallation
from traderesearch_data.nautilus import (
    CatalogHistoryRequirement, CatalogLoadRequest, CatalogSet, CatalogStagingRequest,
    NautilusCatalogLoader,
)


def _ns(value: str) -> int:
    from pandas import Timestamp, isna

    stamp = Timestamp(value)
    if isna(stamp):
        raise ValueError("catalog window requires a timestamp")
    # Timestamp.value is UTC nanoseconds, including for a naive UTC stamp.
    return int(stamp.value)


def build_run_spec_session_calendar(
    *, catalogs: Any, timezone: str | None = None,
) -> Any:
    """Reuse day summaries frozen by catalog staging; never reread source Bars."""
    from server.services.nautilus_bridge.session_calendar import (
        TradingCalendarWindow, TradingSessionSummary,
    )

    summary = TradingSessionSummary()
    seen: set[Path] = set()
    if isinstance(catalogs, CatalogSet):
        if not catalogs.signal_refs:
            raise ValueError("typed catalog set has no frozen signal calendars")
        clock_identities = set()
        for value in catalogs.signal_refs:
            folder = Path(value.catalog_dir).resolve(strict=True)
            if folder in seen:
                continue
            seen.add(folder)
            receipt = json.loads(
                (folder / "factor_tester_signal_catalog_receipt.json").read_text()
            )
            if (receipt.get("signal_product_ref") != value.product_ref
                    or receipt.get("series_ref") != value.series_ref
                    or receipt.get("price_basis") != value.price_basis):
                raise ValueError("calendar signal identity differs from frozen input")
            if receipt.get("schema_version", 1) >= 2:
                if receipt.get("adjustment_policy") != value.adjustment_policy.manifest():
                    raise ValueError("calendar adjustment policy differs from frozen input")
            count = receipt.get("selected_count")
            clock = receipt.get("selected_clock_sha256")
            if (type(count) is not int or count < 1 or not isinstance(clock, str)
                    or len(clock) != 64):
                raise ValueError("signal calendar has no verified source clock receipt")
            clock_identities.add((count, clock))
            sessions = receipt.get("session_summaries")
            if not sessions:
                raise ValueError("signal catalog has no frozen session summaries")
            total = 0
            for item in sessions:
                start, end, bars = (
                    int(item[key]) for key in ("start_ns", "end_ns", "bar_count")
                )
                summary.add(
                    date.fromisoformat(item["trading_day"]), start, end,
                    contract=value.product_ref, count=bars,
                )
                total += bars
            if total != count:
                raise ValueError("signal calendar count differs from its frozen receipt")
        if len(clock_identities) != 1:
            raise ValueError(
                "shared FactorActor requires identical signal source clocks; "
                "asynchronous product calendars are not supported"
            )
        return TradingCalendarWindow(summary.sessions(), timezone=timezone)

    for value in catalogs.values():
        folder = Path(value["catalog_dir"]).resolve(strict=True)
        if folder in seen:
            continue
        seen.add(folder)
        receipt = json.loads((folder / "factor_tester_catalog_receipt.json").read_text())
        if receipt.get("contract_uid") != value["contract_uid"]:
            raise ValueError("calendar catalog identity differs from frozen input")
        sessions = receipt.get("session_summaries")
        if not sessions:
            raise ValueError("catalog has no frozen session summaries; restage this input")
        total = 0
        for item in sessions:
            start, end, count = (int(item[key]) for key in ("start_ns", "end_ns", "bar_count"))
            summary.add(date.fromisoformat(item["trading_day"]), start, end,
                        contract=value["contract_uid"], count=count)
            total += count
        if total != int(receipt["selected_count"]):
            raise ValueError("calendar summary count differs from frozen input")
    return TradingCalendarWindow(summary.sessions(), timezone=timezone)


@dataclass(frozen=True, slots=True)
class _BoundSource:
    installation: BundleInstallation
    member_key: str


def _bound_source_inputs(
    execution_binding: dict[str, Any] | None, *, frequency: str, job_owner: str = "",
) -> dict[str, _BoundSource] | None:
    """Resolve each frozen product path to its exact node-local Bundle source."""
    if execution_binding is None:
        return None
    if not isinstance(execution_binding, dict):
        raise ValueError("execution binding must be an object")
    target = execution_binding.get("target")
    inputs = execution_binding.get("inputs")
    if not isinstance(target, dict) or not isinstance(inputs, list) or not inputs:
        raise ValueError("portable catalog staging needs a frozen node and source binding")
    by_product: dict[str, _BoundSource] = {}
    private_owner = job_owner or None
    for item in inputs:
        if not isinstance(item, dict):
            raise ValueError("execution binding contains an invalid input")
        try:
            requirement = item["requirement"]
            installation = BundleInstallation(**item["offer"]["installation"])
            runtime = item["runtime_adapter"]
            if not isinstance(runtime, dict):
                raise TypeError("runtime adapter must be an object")
            member_key = str(runtime["member_key"])
            selected_source_ref = str(item["source_ref"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("execution binding has no exact source installation") from exc
        if (not isinstance(requirement, dict)
                or not isinstance(requirement.get("product_ref"), str)
                or not requirement["product_ref"].strip()):
            raise ValueError("execution binding input has no frozen product ref")
        if (target.get("manager_id") != installation.authority
                or target.get("node_id") != installation.node_id):
            raise ValueError("selected source installation belongs to another execution node")
        if str(runtime.get("frequency", "")).upper() != frequency:
            raise ValueError("selected source adapter frequency differs from the frozen RunSpec")
        if selected_source_ref != installation.source_ref(member_key):
            raise ValueError("selected source ref differs from its Bundle installation")
        if installation.owner != "platform":
            if private_owner is not None and private_owner != installation.owner:
                raise ValueError("selected Bundle installations belong to different owners")
            private_owner = installation.owner
        product_ref = requirement["product_ref"]
        if product_ref in by_product:
            raise ValueError("execution binding repeats a frozen product path")
        by_product[product_ref] = _BoundSource(installation, member_key)
    return by_product


def _load_bundle_catalogs(
    *, bundles: tuple[Any, ...], installation: BundleInstallation | None,
    source_key: str, frequency: str, requests: tuple[CatalogStagingRequest, ...],
    start_utc: str, end_utc: str, start_ns: int, end_ns: int,
    target_root: Path, max_input_bars: int | None,
    term_columns: tuple[str, ...] = (),
    performance_start_ns: int | None = None,
    history_requirement: CatalogHistoryRequirement | None = None,
) -> Any:
    matches = []
    for bundle in bundles:
        if bundle.execution_location != "server":
            continue
        if installation is not None and (
            bundle.bundle_id != installation.bundle_id
            or bundle.version != installation.bundle_version
            or bundle_content_fingerprint(bundle) != installation.bundle_fingerprint
        ):
            continue
        matches.extend((bundle, member) for member in bundle.members
                       if member.id == source_key)
    if len(matches) != 1:
        if installation is not None:
            raise ValueError(
                "selected Bundle installation does not resolve to exactly one local source member: "
                f"{source_key}"
            )
        raise ValueError(f"expected one server-installed source member: {source_key}")
    bundle, member = matches[0]
    if member.kind != "market_data" or member.data_type != "bar" or member.frequency != frequency:
        raise ValueError(f"source member does not provide requested Bar frequency: {source_key}")
    entrypoint = dict(member.integrations).get("nautilus_catalog")
    if not entrypoint:
        raise ValueError(f"source member has no Nautilus catalog loader: {source_key}")
    module_name, _, symbol_path = entrypoint.partition(":")
    loader = import_module(module_name)
    for name in symbol_path.split("."):
        loader = getattr(loader, name)
    if not callable(loader):
        raise ValueError(f"source catalog entrypoint is not callable: {source_key}")
    load_catalog = cast(NautilusCatalogLoader, loader)

    signal_member_id = None
    if any(item.role == "signal" for item in requests):
        signal_resolver = dict(member.integrations).get("nautilus_signal_member")
        if not signal_resolver:
            raise ValueError("source member does not declare its continuous-signal member")
        signal_module, separator, signal_symbol = signal_resolver.partition(":")
        if not separator:
            raise ValueError("continuous-signal member resolver is malformed")
        resolve_signal_member = getattr(import_module(signal_module), signal_symbol)
        if not callable(resolve_signal_member):
            raise ValueError("continuous-signal member resolver is not callable")
        signal_member_id = resolve_signal_member()
        signal_members = [item for item in bundle.members if item.id == signal_member_id]
        if len(signal_members) != 1:
            raise ValueError("source member does not declare one continuous-signal member")
        signal_member = signal_members[0]
        if (signal_member.kind != "market_data" or signal_member.data_type != "bar"
                or signal_member.frequency != frequency):
            raise ValueError("continuous-signal member does not provide the requested Bar frequency")

    request = CatalogLoadRequest(
        source_key=source_key, frequency=frequency,
        bundle_id=bundle.bundle_id, bundle_version=bundle.version,
        bundle_fingerprint=bundle_content_fingerprint(bundle),
        member_id=member.id,
        related_members=tuple(member.related_members),
        staging_requests=requests, start_utc=start_utc, end_utc=end_utc,
        start_ns=start_ns, end_ns=end_ns, target_root=target_root,
        max_input_bars=max_input_bars, signal_member_id=signal_member_id,
        source_authority=installation.installation_ref if installation else "",
        source_manager_id=installation.authority if installation else "",
        source_node_id=installation.node_id if installation else "",
        source_installation_ref=installation.installation_ref if installation else "",
        term_columns=term_columns,
        performance_start_ns=performance_start_ns,
        history_requirement=history_requirement,
    )
    result = load_catalog(request)
    if signal_member_id is not None and (
        not isinstance(result, CatalogSet)
        or not result.signal_refs or not result.refs or not result.execution_routes
    ):
        raise ValueError(
            "signal staging requires typed signal and physical catalogs with execution routes"
        )
    if installation is not None and isinstance(result, CatalogSet):
        _verify_bound_catalog_set(result, request)
    return result


def _verify_bound_catalog_set(result: CatalogSet, request: CatalogLoadRequest) -> None:
    """Require source-owned output to attest the exact authorized installation."""
    root = request.target_root.resolve()
    identity = (
        request.source_authority, request.bundle_id, request.bundle_version,
        request.bundle_fingerprint, request.source_manager_id,
        request.source_node_id, request.source_installation_ref,
    )
    for refs, member_id in (
        (result.refs, request.member_id),
        (result.signal_refs, request.signal_member_id),
    ):
        for ref in refs:
            actual = (
                ref.authority, ref.bundle_id, ref.bundle_version,
                ref.bundle_fingerprint, ref.source_manager_id,
                ref.source_node_id, ref.source_installation_ref,
            )
            if actual != identity or ref.member_id != member_id or ref.source_revision is None:
                raise ValueError("staged catalog differs from the bound Bundle installation")
            if not ref.catalog_dir.resolve().is_relative_to(root):
                raise ValueError("staged catalog escapes the selected source staging root")


def _group_bar_count(result: Any) -> int:
    """Count staged input Bars from small receipts, without reopening catalog data."""
    if isinstance(result, CatalogSet):
        directories = [item.catalog_dir for item in (*result.refs, *result.signal_refs)]
    elif isinstance(result, dict):
        directories = [Path(str(item["catalog_dir"])) for item in result.values()]
    else:
        raise ValueError("Bar budget requires a catalog result with source receipts")
    seen: set[Path] = set()
    total = 0
    for value in directories:
        folder = Path(value).resolve(strict=True)
        if folder in seen:
            continue
        seen.add(folder)
        receipt_path = next((path for path in (
            folder / "factor_tester_signal_catalog_receipt.json",
            folder / "factor_tester_catalog_receipt.json",
        ) if path.is_file()), None)
        if receipt_path is None:
            raise ValueError(f"catalog has no Bar-count receipt: {folder}")
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        count = receipt.get("selected_count")
        if type(count) is not int or count < 0:
            raise ValueError(f"catalog has an invalid selected Bar count: {folder}")
        total += count
    return total


def _merge_catalog_sets(results: list[Any]) -> Any:
    if len(results) == 1:
        return results[0]
    if not all(isinstance(item, CatalogSet) for item in results):
        raise ValueError(
            "multiple Bundle sources require typed CatalogSet results; "
            "legacy physical-only catalogs cannot preserve source identity"
        )
    physical = tuple(ref for result in results for ref in result.refs)
    by_contract: dict[str, Path] = {}
    for ref in physical:
        folder = Path(ref.catalog_dir).resolve()
        previous = by_contract.setdefault(ref.contract_uid, folder)
        if previous != folder:
            from .catalog import same_physical_catalog

            first, second = (
                json.loads((path / "factor_tester_catalog_receipt.json").read_text())
                for path in (previous, folder)
            )
            if not same_physical_catalog(first, second):
                raise ValueError(
                    "multiple selected Bundle sources provide different tapes for the same physical contract "
                    f"{ref.contract_uid}; choose one execution source for that contract"
                )
    return CatalogSet(
        physical,
        tuple(ref for result in results for ref in result.signal_refs),
        tuple(route for result in results for route in result.execution_routes),
    )


def stage_run_spec_catalogs(
    *, staging_requests: list[dict[str, Any]], source_key: str, frequency: str,
    start_utc: str, end_utc: str, target_root: Path, max_input_bars: int | None = None,
    execution_binding: dict[str, Any] | None = None,
    job_owner: str = "",
    term_columns: tuple[str, ...] = (),
    performance_start_utc: str | None = None,
    history_requirement: dict[str, Any] | None = None,
) -> dict[str, dict[str, str]] | CatalogSet:
    """Stage each frozen source group sequentially and preserve its authority."""
    if not isinstance(staging_requests, (list, tuple)) or not staging_requests:
        raise ValueError("catalog staging request has no members")
    if max_input_bars is not None and (
        type(max_input_bars) is not int or max_input_bars < 1
    ):
        raise ValueError("catalog total Bar budget must be a positive integer")
    if not isinstance(term_columns, tuple) or any(
        not isinstance(value, str) or not value.strip() for value in term_columns
    ) or len(set(term_columns)) != len(term_columns):
        raise ValueError("term curve columns must be a tuple of unique names")
    try:
        requests = tuple(
            CatalogStagingRequest(
                tuple(str(path) for path in item.get("paths", ())),
                role=str(item.get("role", "execution")),
            )
            for item in staging_requests
        )
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("invalid catalog staging request") from exc

    bound_sources = _bound_source_inputs(execution_binding, frequency=frequency, job_owner=job_owner)
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    if bound_sources is None:
        groups[("", source_key)] = {
            "installation": None, "member_key": source_key, "paths": {},
        }
        for request in requests:
            role_paths = groups[("", source_key)]["paths"].setdefault(request.role, [])
            role_paths.extend(request.paths)
    else:
        bound_paths = set(bound_sources)
        requested_paths = {path for request in requests for path in request.paths}
        if requested_paths != bound_paths:
            raise ValueError(
                "execution source bindings must cover exactly the frozen catalog paths"
            )
        for request in requests:
            for path in request.paths:
                bound = bound_sources[path]
                key = (bound.installation.installation_ref, bound.member_key)
                group = groups.setdefault(key, {
                    "installation": bound.installation,
                    "member_key": bound.member_key, "paths": {},
                })
                group["paths"].setdefault(request.role, []).append(path)

    source_groups = []
    for key in sorted(groups):
        group = groups[key]
        grouped_requests = tuple(
            CatalogStagingRequest(tuple(dict.fromkeys(paths)), role=role)
            for role, paths in sorted(group["paths"].items()) if paths
        )
        source_groups.append((group["installation"], group["member_key"], grouped_requests))

    start_ns, end_ns = _ns(start_utc), _ns(end_utc)
    if end_ns < start_ns:
        raise ValueError("catalog range ends before its start")
    performance_start_ns = _ns(performance_start_utc or start_utc)
    if not start_ns <= performance_start_ns <= end_ns:
        raise ValueError("formal performance start must be inside the catalog input range")
    typed_history = None
    if history_requirement is not None:
        values = history_requirement.get("combined", history_requirement)
        if not isinstance(values, dict):
            raise ValueError("catalog history requirement must be an object")
        try:
            typed_history = CatalogHistoryRequirement(**{
                name: values.get(name, 0)
                for name in ("source_bars", "trading_days", "elapsed_ns", "full_partitions")
            })
        except (TypeError, ValueError) as error:
            raise ValueError("invalid Alpha catalog history requirement") from error
    bundles = tuple(installed_bundles())
    remaining = max_input_bars
    results: list[Any] = []
    new_group_roots: list[Path] = []
    try:
        for installation, member_key, grouped_requests in source_groups:
            if remaining is not None and remaining <= 0:
                raise ValueError("catalog sources exceed the total Bar budget")
            if installation is None:
                group_root = target_root
                root_preexisting = True
            else:
                identity = f"{installation.installation_ref}\0{member_key}"
                suffix = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
                group_root = target_root / f"source-{suffix}"
                root_preexisting = group_root.exists()
            if installation is not None and not root_preexisting:
                new_group_roots.append(group_root)
            result = _load_bundle_catalogs(
                bundles=bundles, installation=installation,
                source_key=member_key, frequency=frequency, requests=grouped_requests,
                start_utc=start_utc, end_utc=end_utc,
                start_ns=start_ns, end_ns=end_ns,
                target_root=group_root, max_input_bars=remaining,
                term_columns=term_columns,
                performance_start_ns=performance_start_ns,
                history_requirement=typed_history,
            )
            if remaining is not None and (isinstance(result, CatalogSet) or len(source_groups) > 1):
                consumed = _group_bar_count(result)
                if consumed > remaining:
                    raise ValueError("catalog source exceeded the remaining total Bar budget")
                remaining -= consumed
            results.append(result)
        return _merge_catalog_sets(results)
    except Exception:
        for group_root in reversed(new_group_roots):
            try:
                if group_root.is_symlink():
                    group_root.unlink()
                else:
                    shutil.rmtree(group_root)
            except FileNotFoundError:
                pass
        raise
