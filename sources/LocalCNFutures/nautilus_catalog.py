"""Source-owned Chinese futures lifecycle, specification and catalog loading.

Activated explicitly through the installed Bundle manifest. No platform
selector needs to know this source's UID syntax or physical data paths.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import logging
from pathlib import Path
import re
import shutil
from typing import Any
from zoneinfo import ZoneInfo

from server.services.nautilus_bridge.catalog import (
    stage_contract_daily_catalog, stage_contract_minute_catalog,
)
from traderesearch_data.nautilus import CatalogLoadRequest, CatalogStagingRequest
from server.services.nautilus_bridge.market_data import FuturesContractSpec
from server.modules.shared.price_services import (
    contract_data_path_for, find_contract_product,
)
from server.services.nautilus_bridge.source_registry import from_server_sources
from .instrument_fields import instrument_fields

logger = logging.getLogger(__name__)


def _finite_decimal(value: Any, name: str, contract_uid: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except (ArithmeticError, TypeError, ValueError) as exc:
        raise ValueError(f"{contract_uid}: {name} is not numeric") from exc
    if not number.is_finite():
        raise ValueError(f"{contract_uid}: {name} must be finite")
    return number


def _physical_lifecycle(contract_uid: str) -> dict[str, Any]:
    from sources.ContractLifecycle.lifecycle import read_contract_lifecycle

    exchange, _, product, month = contract_uid.split("|")
    records = read_contract_lifecycle(
        exchange=exchange, contract_code=product + month, readonly=True,
    )
    if len(records) != 1:
        raise ValueError(f"missing physical contract lifecycle: {contract_uid}")
    record = records.iloc[0]
    try:
        listed = date.fromisoformat(str(record["list_date"]))
        last_trade = date.fromisoformat(str(record["last_trading_date"]))
        if listed > last_trade:
            raise ValueError("listing after last trade")
        zone = ZoneInfo("Asia/Shanghai")
        start = datetime.combine(listed, time.min, tzinfo=zone)
        end = datetime.combine(last_trade + timedelta(days=1), time.min, tzinfo=zone)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"invalid physical contract lifecycle: {contract_uid}") from exc
    return {
        "start_ts": int(start.timestamp()) * 1000,
        "expiration_exclusive_ts": int(end.timestamp()) * 1000,
        "lifecycle_source": f"{record['source_function']} {listed}..{last_trade}",
    }


def build_contract_spec(
    contract_uid: str, *, product: Any, contract_row: dict[str, Any],
    spec_fields: dict[str, Any], source_key: str, frequency: str,
) -> FuturesContractSpec:
    parts = str(contract_uid).split("|")
    if len(parts) != 4 or parts[1] != "F":
        raise ValueError(f"unsupported contract UID: {contract_uid}")
    venue, underlying, month = parts[0], parts[2], parts[3]
    min_tick = _finite_decimal(spec_fields["price_increment"], "price_increment", contract_uid)
    multiplier = _finite_decimal(spec_fields["multiplier"], "multiplier", contract_uid)
    if min_tick <= 0 or multiplier <= 0:
        raise ValueError(f"{contract_uid}: tick and multiplier must be positive")
    precision = max(0, -min_tick.as_tuple().exponent)

    margin_init = _finite_decimal(spec_fields.get("margin_init"), "margin_init", contract_uid)
    margin_maint = _finite_decimal(spec_fields.get("margin_maint"), "margin_maint", contract_uid)
    if margin_init < 0 or margin_maint < 0:
        raise ValueError(f"{contract_uid}: margin ratios must be non-negative")

    resolved_source = from_server_sources().resolve(
        source_key, frequency=frequency, product=product,
    )
    start_ns = int(contract_row["start_ts"]) * 1_000_000
    exclusive_end = contract_row.get("expiration_exclusive_ts")
    if exclusive_end is None:
        exclusive_end = int(contract_row["end_ts"]) + 86_400_000
    end_ns = int(exclusive_end) * 1_000_000 - 1
    provenance = str(spec_fields.get("trading_spec_source") or "run_spec_product_catalog")
    if contract_row.get("lifecycle_source"):
        provenance += f"; lifecycle: {contract_row['lifecycle_source']}"
    return FuturesContractSpec(
        instrument_code=f"{underlying}{month}", venue=venue,
        underlying=underlying,
        price_increment=min_tick, price_precision=precision,
        multiplier=multiplier, currency="CNY",
        activation_ns=start_ns, expiration_ns=end_ns,
        margin_init=margin_init, margin_maint=margin_maint,
        provenance=provenance,
        resolved_source=resolved_source,
        min_quantity=(_finite_decimal(spec_fields["min_quantity"], "min_quantity", contract_uid)
                      if spec_fields.get("min_quantity") is not None else None),
        max_quantity=(_finite_decimal(spec_fields["max_quantity"], "max_quantity", contract_uid)
                      if spec_fields.get("max_quantity") is not None else None),
    )

_SESSION_RE = re.compile(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})")


def _trading_day_map(path: str) -> dict[Any, Any]:
    """Read the source's trading-day labels once and map each to its predecessor."""
    try:
        import pyarrow.dataset as ds
        table = ds.dataset(path, format="parquet").to_table(columns=["TRADING_DAY"])
        values = sorted({
            value.date() if isinstance(value, datetime) else value
            for value in table.column("TRADING_DAY").to_pylist()
            if value is not None
        })
    except Exception:
        return {}
    return dict(zip(values[1:], values[:-1]))


def _session_for_day(product: Any, previous_days: dict[Any, Any] | None = None):
    """Resolve day-session bounds and, when available, the preceding night open."""
    text = str(getattr(product, "trading_day_sessions", "") or "")
    intervals = _SESSION_RE.findall(text)
    if not intervals:
        raise ValueError("DAY1 source product has no trading session schedule")
    start_hour, start_minute = (int(value) for value in intervals[0][:2])
    close_text = str(getattr(product, "trading_day_close_time", "") or "")
    close_match = re.fullmatch(r"(\d{1,2}):(\d{2})", close_text)
    if close_match:
        close_hour, close_minute = (int(value) for value in close_match.groups())
    else:
        close_hour, close_minute = (int(value) for value in intervals[-1][2:])
    night = _SESSION_RE.findall(str(getattr(product, "night_session", "") or ""))
    previous_days = previous_days or {}
    timezone = ZoneInfo("Asia/Shanghai")

    def session(day):
        open_day, open_hour, open_minute = day, start_hour, start_minute
        if night:
            night_hour, night_minute = (int(value) for value in night[0][:2])
            previous = previous_days.get(day)
            if previous is not None:
                open_day, open_hour, open_minute = previous, night_hour, night_minute
        return (
            datetime.combine(open_day, time(open_hour, open_minute), tzinfo=timezone),
            datetime.combine(day, time(close_hour, close_minute), tzinfo=timezone),
        )

    return session


def _contract_requests(request: CatalogLoadRequest) -> tuple[CatalogStagingRequest, ...]:
    """Resolve this Bundle's product references once per execution, not globally."""
    expanded: dict[str, tuple[str, ...]] = {}
    products = None
    result = []
    for selection in request.staging_requests:
        paths = []
        for path in selection.paths:
            if path not in expanded:
                if "/_products/" not in path:
                    parts = path.split("|")
                    if len(parts) != 4 or parts[1] != "F":
                        raise ValueError(f"unsupported source contract reference: {path}")
                    expanded[path] = (path,)
                else:
                    if products is None:
                        from .CNFutures import get_all_futures
                        products = tuple(get_all_futures())
                    name = path.rsplit("/_products/", 1)[-1]
                    matches = [product for product in products
                               if name in {str(product.name), str(getattr(product, "alias", ""))}]
                    if len(matches) != 1:
                        raise ValueError(f"source product reference is missing or ambiguous: {path}")
                    rows = matches[0].get_contract_list(request.start_utc[:10], request.end_utc[:10])
                    contracts = tuple(sorted({str(row["uid"]) for row in rows
                                              if row.get("uid")
                                              and str(row["uid"]).split("|")[-1].isdigit()
                                              and int(str(row["uid"]).split("|")[-1]) >= 1000}))
                    if not contracts:
                        raise ValueError(f"source product has no contracts in run window: {path}")
                    expanded[path] = contracts
            paths.extend(expanded[path])
        result.append(CatalogStagingRequest(tuple(dict.fromkeys(paths))))
    return tuple(result)


@contextmanager
def _staged_catalogs():
    """Remove only catalogs created by this invocation if the batch fails."""
    created: list[Path] = []
    try:
        yield created
    except Exception:
        for target in reversed(created):
            try:
                shutil.rmtree(target)
            except FileNotFoundError:
                pass
            except OSError:
                logger.exception("Failed to clean up staged catalog %s", target)
        raise


def _selected_contracts(request: CatalogLoadRequest) -> tuple[str, ...]:
    return tuple(dict.fromkeys(
        uid for selection in _contract_requests(request) for uid in selection.paths
    ))


def stage_catalogs(request: CatalogLoadRequest) -> dict[str, dict[str, str]]:
    """Adapt staged contracts to the current one-catalog-per-product consumer."""
    contracts = _selected_contracts(request)
    products: dict[str, str] = {}
    for uid in contracts:
        product = uid.split("|")[2]
        if product in products:
            raise ValueError(
                f"{product}: multiple contracts are not supported by the "
                "single-catalog consumer contract"
            )
        products[product] = uid
    staged = _stage_contract_catalogs(request, contracts)
    return {product: staged[uid] for product, uid in products.items()}


def stage_contract_catalogs(request: CatalogLoadRequest) -> dict[str, dict[str, str]]:
    """Stage each physical contract within its listed trading dates and the requested window."""
    return _stage_contract_catalogs(request, _selected_contracts(request))


def _stage_contract_catalogs(
    request: CatalogLoadRequest, contracts: tuple[str, ...],
) -> dict[str, dict[str, str]]:
    frequency = request.frequency
    source_key = request.source_key
    start_ns, end_ns = request.start_ns, request.end_ns
    target_root = request.target_root
    remaining = request.max_input_bars
    bundle_identity = dict(
        bundle_id=request.bundle_id, bundle_version=request.bundle_version,
        bundle_fingerprint=request.bundle_fingerprint, member_id=request.member_id,
    )
    if frequency not in {"MIN1", "DAY1"}:
        raise ValueError(f"{frequency}: unsupported source-owned catalog frequency")
    if "FieldHistory:market_rules:exchange" not in request.related_members:
        raise ValueError(
            "LocalCNFutures market member does not declare its historical rules member"
        )
    target_root.mkdir(parents=True, exist_ok=True)
    catalogs: dict[str, dict[str, str]] = {}
    with _staged_catalogs() as created:
        for contract_uid in contracts:
            product = find_contract_product(contract_uid)
            if product is None:
                raise ValueError(f"contract is not in the product catalog: {contract_uid}")
            parent = product.get_parent_product()
            row = _physical_lifecycle(contract_uid)
            fields = instrument_fields(product)
            if not fields or fields.get("multiplier") is None or fields.get("price_increment") is None:
                raise ValueError(f"contract has no trading specification: {contract_uid}")
            spec = build_contract_spec(
                contract_uid, product=product, contract_row=row,
                spec_fields=fields, source_key=source_key, frequency=frequency,
            )
            target = target_root / str(contract_uid).replace("|", "_")
            clipped_start = max(start_ns, spec.activation_ns)
            clipped_end = min(end_ns, spec.expiration_ns)
            if remaining is not None and remaining <= 0:
                raise ValueError("catalog staging exceeds the total Bar budget")
            budget = min(100_000, remaining) if remaining is not None else 100_000
            if frequency == "MIN1":
                receipt = stage_contract_minute_catalog(
                    contract_data_path_for(contract_uid, product), target,
                    contract_uid=contract_uid, instrument_spec=spec,
                    start_ns=clipped_start, end_ns=clipped_end,
                    max_bars=budget,
                    **bundle_identity,
                )
            else:
                if parent is None:
                    raise ValueError(f"contract has no parent product: {contract_uid}")
                term_path = parent.get_term_structure_path()
                if not term_path:
                    raise ValueError(f"product has no DAY1 term-structure artifact: {contract_uid}")
                codes = tuple(str(value) for value in (
                    parent.name, getattr(parent, "alias", None),
                ) if value)
                receipt = stage_contract_daily_catalog(
                    term_path, target, contract_uid=contract_uid,
                    instrument_spec=spec, start_ns=clipped_start, end_ns=clipped_end,
                    max_bars=budget,
                    product_codes=set(codes),
                    session_for_day=_session_for_day(
                        parent, _trading_day_map(term_path),
                    ),
                    **bundle_identity,
                )
            created.append(target)
            if remaining is not None:
                count = getattr(receipt, 'selected_count', None)
                if type(count) is not int or count <= 0 or count > budget:
                    raise ValueError("catalog receipt exceeds the total Bar budget")
                remaining -= count
            catalogs[contract_uid] = {
                "catalog_dir": str(target), "contract_uid": str(contract_uid),
            }
    return catalogs
