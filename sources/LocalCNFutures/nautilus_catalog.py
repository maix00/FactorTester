"""Source-owned Chinese futures lifecycle, specification and catalog loading.

Activated explicitly through the installed Bundle manifest. No platform
selector needs to know this source's UID syntax or physical data paths.
"""
from __future__ import annotations

from bisect import bisect_right
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_EVEN
import hashlib
from importlib import import_module
import json
import logging
from pathlib import Path
import re
import shutil
from typing import Any
from zoneinfo import ZoneInfo

from server.jobs.assurance import canonical_hash
from server.services.nautilus_bridge.catalog import (
    stage_contract_daily_catalog, stage_contract_minute_catalog,
    SignalCatalogWriteRequest, stage_signal_minute_catalog_group,
)
from traderesearch_data.nautilus import (
    CatalogHistoryRequirement, CatalogLoadRequest, CatalogMemberRef, CatalogSet,
    CatalogStagingRequest, ContinuousAdjustmentPolicy, ExecutionRouteRef,
    SignalCatalogRef, TermCurveCatalogRef,
)
from server.services.nautilus_bridge.market_data import (
    FuturesContractSpec, MarketBar, daily_clock, minute_clock,
)
from server.services.nautilus_bridge.settlement_input import SettlementCatalogInput, settlement_digest_scope
from server.services.nautilus_bridge.source_registry import from_server_sources
from .contract_files import catalog_minute_contract_path, classifier_contract_uid, find_catalog_contract
from .instrument_fields import instrument_fields
from .treasury_sessions import final_treasury_session

logger = logging.getLogger(__name__)
_MAX_SIGNAL_ROW_GROUP_ROWS = 100_000
_MAX_SIGNAL_CATALOG_BARS = 250_000


def signal_member_id() -> str:
    """Return the Bundle member that owns LocalCNFutures continuous signals."""
    return "LocalCNFuturesMIN1"


def _finite_decimal(
    value: Any, name: str, contract_uid: str, *, optional: bool = False,
) -> Decimal | None:
    if value is None and optional:
        return None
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
    trading_end = final_treasury_session(exchange, product, last_trade)
    if trading_end is None:
        trading_limit = {}
    else:
        close_ns, rule_source = trading_end
        trading_limit = {"trading_end_ns": close_ns, "trading_end_source": rule_source}
    return {
        "start_ts": int(start.timestamp()) * 1000,
        "expiration_exclusive_ts": int(end.timestamp()) * 1000,
        "lifecycle_source": f"{record['source_function']} {listed}..{last_trade}",
        **trading_limit,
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


def _signal_selection(path: str) -> dict[str, str]:
    """Resolve an independent series-product ref or its legacy nested path."""
    from .physical_signal_catalog import physical_signal_selection

    physical = physical_signal_selection(str(path))
    if physical is not None:
        return physical
    value = str(path)
    product_prefix = "Product/Futures/ContinuousSeries/_products/"
    legacy_root = "Product/Futures/CNFutures"
    if value.startswith(product_prefix):
        identity = value.removeprefix(product_prefix)
        base, separator, variant = identity.rpartition("::")
        if not separator:
            raise ValueError(f"invalid LocalCNFutures series product reference: {path}")
    else:
        root, marker, suffix = value.partition("/_products/")
        if not marker or root != legacy_root:
            raise ValueError(f"unsupported LocalCNFutures signal reference: {path}")
        base, series_marker, variant = suffix.partition("/_series/")
        if not series_marker:
            variant = "primary_raw"
    if (not base or "/" in base
            or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9]+(?:@[A-Za-z0-9_.-]+)?", base)):
        raise ValueError(f"invalid LocalCNFutures source product reference: {path}")
    if "/" in variant or not re.fullmatch(r"[a-z0-9_]+", variant):
        raise ValueError(f"invalid LocalCNFutures series variant: {path}")
    variants = {
        "primary_raw": (base, "raw"),
        "primary_adjusted": (base, "front_adjusted_future_dependent"),
        "primary_causal_back_adjusted": (base, "causal_back_adjusted"),
        "secondary_raw": (base.replace(".", "_S.", 1), "raw"),
        "secondary_adjusted": (
            base.replace(".", "_S.", 1), "front_adjusted_future_dependent",
        ),
        "secondary_causal_back_adjusted": (
            base.replace(".", "_S.", 1), "causal_back_adjusted",
        ),
    }
    resolved = variants.get(variant)
    if resolved is None:
        raise ValueError(f"unsupported LocalCNFutures signal series variant: {variant}")
    backing_name, price_basis = resolved
    from .CNFutures import data_dir_min

    data_root = Path(data_dir_min).resolve(strict=True)
    source = (data_root / f"{backing_name}.parquet").resolve(strict=True)
    if not source.is_relative_to(data_root):
        raise ValueError("continuous signal source escapes the declared MIN1 directory")
    series_ref = f"Product/Futures/ContinuousSeries/_products/{base}::{variant}"
    return {
        "source_product_ref": f"{legacy_root}/_products/{base}",
        "backing_product_name": backing_name,
        "series_ref": series_ref,
        "price_basis": price_basis,
        "source_path": str(source),
    }


def _adjustment_policy_for_series(price_basis: str) -> ContinuousAdjustmentPolicy:
    if price_basis == "raw":
        return ContinuousAdjustmentPolicy.raw()
    if price_basis == "causal_back_adjusted":
        return ContinuousAdjustmentPolicy.causal()
    if price_basis == "front_adjusted_future_dependent":
        return ContinuousAdjustmentPolicy.default()
    raise ValueError(f"unsupported signal adjustment basis: {price_basis}")


_TERM_CURVE_MEMBER_ID = "LocalCNFuturesContractDAY1"
_MAX_TERM_CURVE_ROWS = 1_000_000


def _stage_term_curve_catalog(
    request: CatalogLoadRequest, selection: dict[str, str], signal_ref: SignalCatalogRef,
    product: Any, target: Path,
) -> TermCurveCatalogRef:
    """Freeze source-owned daily contract curves as an as-of Nautilus stream."""
    if not request.term_columns:
        raise ValueError("term curve staging requires at least one frozen column")
    if _TERM_CURVE_MEMBER_ID not in request.related_members:
        raise ValueError(
            "continuous signal Bundle does not declare its listed-contract curve member"
        )
    if not callable(getattr(product, "get_term_structure_path", None)):
        raise ValueError("signal source product has no listed-contract curve capability")

    import hashlib
    import math
    import pyarrow.dataset as ds
    from zoneinfo import ZoneInfo
    from tools.products.AdjustableTermStructure import (
        TERM_DAYS_TO_MATURITY_COL, TERM_PRODUCT_COL, TERM_RANK_COL,
        TERM_TRADING_DAY_COL,
    )
    from server.services.nautilus_bridge.term_curve_data import (
        make_term_curve_snapshot, write_term_curve_catalog,
    )

    term_path = Path(product.get_term_structure_path()).resolve(strict=True)
    initial_stat = term_path.stat()
    digest = hashlib.sha256()
    with term_path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    source_revision = "sha256:" + digest.hexdigest()

    aliases = {
        "OPEN_ADJUSTED": "OPEN", "HIGH_ADJUSTED": "HIGH",
        "LOW_ADJUSTED": "LOW", "CLOSE_ADJUSTED": "CLOSE",
    }
    columns = tuple(sorted({aliases.get(value, value) for value in request.term_columns}))
    dataset = ds.dataset(term_path, format="parquet")
    names = set(dataset.schema.names)
    required = {
        TERM_PRODUCT_COL, TERM_TRADING_DAY_COL, TERM_RANK_COL,
        TERM_DAYS_TO_MATURITY_COL, *columns,
    }
    missing = required - names
    if missing:
        raise ValueError(
            f"{_TERM_CURVE_MEMBER_ID} is missing requested term-curve columns: "
            f"{sorted(missing)}"
        )

    timezone = ZoneInfo("Asia/Shanghai")
    start_day = datetime.fromtimestamp(
        request.start_ns / 1_000_000_000, timezone,
    ).date() - timedelta(days=45)
    end_day = datetime.fromtimestamp(
        request.end_ns / 1_000_000_000, timezone,
    ).date()
    term_product = (product.name if "physical_contract_uid" in selection else
                    re.sub(r"(?:_S|-S)(?=\.)", "", selection["backing_product_name"]))
    scanner = dataset.scanner(
        columns=sorted(required),
        filter=(
            ds.field(TERM_PRODUCT_COL).isin([term_product])
            & (ds.field(TERM_TRADING_DAY_COL) >= start_day)
            & (ds.field(TERM_TRADING_DAY_COL) <= end_day)
        ),
        batch_size=2_048, use_threads=False,
    )

    session_for_day = _session_for_day(product)

    def events_for_day(trading_day, daily_rows):
        ranks = [item[0] for item in daily_rows]
        if ranks != list(range(len(ranks))):
            raise ValueError(f"{trading_day}: term-curve ranks must start at zero without gaps")
        maturities = [item[1] for item in daily_rows]
        if any(right < left for left, right in zip(maturities, maturities[1:])):
            raise ValueError(f"{trading_day}: term-curve maturities are not ordered")
        session_open, session_close = session_for_day(trading_day)
        clock = daily_clock(
            trading_day, session_open=session_open, session_close=session_close,
        )
        # The daily observation becomes usable immediately after its close bar.
        available_at = clock.available_at_ns + 2
        if available_at > request.end_ns:
            return ()
        result = []
        for column_index, column in enumerate(columns):
            values = [item[2][column_index] for item in daily_rows]
            result.append(make_term_curve_snapshot(
                product_ref=signal_ref.product_ref,
                column=column,
                days_to_maturity=maturities,
                values=values,
                ts_event=clock.available_at_ns + 1,
                ts_init=available_at,
            ))
        return result

    def event_stream():
        # The normalized source artifact is ordered by product/day/maturity.
        # Retain one day of contract points at a time and let the catalog writer
        # flush bounded Arrow batches; memory does not grow with run length.
        current_day = None
        daily_rows = []
        last_rank = -1
        selected_rows = 0
        for batch in scanner.to_batches():
            for row in batch.to_pylist():
                raw_day = row[TERM_TRADING_DAY_COL]
                trading_day = raw_day.date() if isinstance(raw_day, datetime) else raw_day
                if not isinstance(trading_day, date):
                    raise ValueError("term-curve source has an invalid trading-day label")
                if trading_day != current_day:
                    if current_day is not None:
                        if trading_day < current_day:
                            raise ValueError("term-curve source is not ordered by trading day")
                        yield from events_for_day(current_day, daily_rows)
                        daily_rows.clear()
                    current_day, last_rank = trading_day, -1
                rank = int(row[TERM_RANK_COL])
                if rank <= last_rank:
                    raise ValueError("term-curve ranks are duplicated or out of order")
                last_rank = rank
                try:
                    maturity = float(row[TERM_DAYS_TO_MATURITY_COL])
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ValueError("term-curve maturity is not numeric") from exc
                if not math.isfinite(maturity):
                    raise ValueError("term-curve maturity must be finite")
                values = []
                for column in columns:
                    value = row[column]
                    if value is None:
                        values.append(None)
                        continue
                    try:
                        number = float(value)
                    except (TypeError, ValueError, OverflowError) as exc:
                        raise ValueError(f"term-curve {column} value is not numeric") from exc
                    values.append(number if math.isfinite(number) else None)
                daily_rows.append((rank, maturity, tuple(values)))
                selected_rows += 1
                if selected_rows > _MAX_TERM_CURVE_ROWS:
                    raise ValueError(
                        "selected term-curve rows exceed the 1,000,000 row budget"
                    )
        if current_day is not None:
            yield from events_for_day(current_day, daily_rows)

    receipt = write_term_curve_catalog(event_stream(), target)
    final_stat = term_path.stat()
    if (initial_stat.st_size, initial_stat.st_mtime_ns) != (
        final_stat.st_size, final_stat.st_mtime_ns,
    ):
        shutil.rmtree(target, ignore_errors=True)
        raise RuntimeError("term-curve source changed while its catalog was staged")
    files = tuple(
        (
            str(item["path"]), str(item["type_name"]),
            int(item["bytes"]), str(item["sha256"]),
        )
        for item in receipt["receipt"]["catalog_files"]
    )
    return TermCurveCatalogRef(
        authority=signal_ref.authority,
        bundle_id=request.bundle_id,
        bundle_version=request.bundle_version,
        bundle_fingerprint=request.bundle_fingerprint,
        signal_member_id=signal_ref.member_id,
        member_id=_TERM_CURVE_MEMBER_ID,
        source_product_ref=signal_ref.source_product_ref,
        product_ref=signal_ref.product_ref,
        installation_ref=request.source_installation_ref,
        manager_id=request.source_manager_id,
        node_id=request.source_node_id,
        source_revision=source_revision,
        catalog_dir=Path(receipt["root"]),
        columns=tuple(request.term_columns),
        catalog_files=files,
        count=int(receipt["count"]),
        first_available_ns=int(receipt["first_available_ns"]),
        last_available_ns=int(receipt["last_available_ns"]),
    )


def _backward_adjustments(
    product_names: set[str],
) -> dict[str, dict[str, tuple[tuple[date, ...], tuple[tuple[date, date, Decimal], ...]]]]:
    """Load selected causal factors indexed by product, UID and lifecycle dates."""
    if not product_names:
        return {}
    from sources.LocalCNFutures import ROLLER_INFO_PATH
    import pyarrow.dataset as ds

    dataset = ds.dataset(ROLLER_INFO_PATH, format="parquet")
    required = {"PRODUCT", "CONTRACT_UID", "STARTDATE", "ENDDATE", "BACKWARD_FACTOR"}
    missing = required - set(dataset.schema.names)
    if missing:
        raise ValueError(f"roller_info missing causal factors: {sorted(missing)}")
    scanner = dataset.scanner(
        columns=["PRODUCT", "CONTRACT_UID", "STARTDATE", "ENDDATE", "BACKWARD_FACTOR"],
        filter=ds.field("PRODUCT").isin(sorted(product_names)),
        batch_size=4096, use_threads=False,
    )
    rows_by_product: dict[str, dict[str, set[tuple[date, date, Decimal]]]] = {
        name: {} for name in product_names
    }
    for batch in scanner.to_batches():
        for row in batch.to_pylist():
            product = str(row["PRODUCT"] or "")
            uid = str(row["CONTRACT_UID"] or "")
            value = row["BACKWARD_FACTOR"]
            if product not in rows_by_product or not uid or value is None:
                continue
            number = _finite_decimal(value, "BACKWARD_FACTOR", uid)
            if number <= 0:
                continue
            raw_start, raw_end = row["STARTDATE"], row["ENDDATE"]
            if raw_start is None or raw_end is None:
                continue
            start_day = raw_start.date() if isinstance(raw_start, datetime) else raw_start
            end_day = raw_end.date() if isinstance(raw_end, datetime) else raw_end
            if not isinstance(start_day, date) or not isinstance(end_day, date) or start_day > end_day:
                raise ValueError(f"{product}/{uid}: invalid causal factor date range")
            rows_by_product[product].setdefault(uid, set()).add(
                (start_day, end_day, number),
            )
    factors = {}
    for product, uid_rows in rows_by_product.items():
        factors[product] = {}
        for uid, rows in uid_rows.items():
            ordered = tuple(sorted(rows, key=lambda item: (item[0], item[1], item[2])))
            for index, (start_day, end_day, number) in enumerate(ordered):
                if any(
                    start_day <= prior_end and prior_start <= end_day
                    and number != prior_number
                    for prior_start, prior_end, prior_number in ordered[:index]
                ):
                    raise ValueError(f"{product}/{uid}: overlapping causal factor intervals")
            factors[product][uid] = (
                tuple(item[0] for item in ordered), ordered,
            )
    return factors


def _iter_signal_bars(
    selection: dict[str, str], *, start_ns: int, end_ns: int,
    backward_factors: dict[
        str, dict[str, tuple[tuple[date, ...], tuple[tuple[date, date, Decimal], ...]]]
    ],
):
    """Compatibility iterator for one projection of a bounded source scan."""
    for row in _iter_signal_bar_groups(
        (selection,), start_ns=start_ns, end_ns=end_ns,
        backward_factors=backward_factors,
    ):
        yield row[0]


def _selected_signal_rows(parquet, source: Path, *, columns, start_ms: int, end_ms: int):
    """Bound Arrow rows independently of legacy Parquet row-group sizes."""
    import numpy as np
    offset = 0
    previous_ms = None
    index = parquet.schema_arrow.get_field_index('trade_timestamp')
    for group in range(parquet.metadata.num_row_groups):
        metadata = parquet.metadata.row_group(group)
        stats = metadata.column(index).statistics
        if stats is not None and stats.has_min_max and (stats.max < start_ms or stats.min > end_ms):
            offset += metadata.num_rows
            continue
        group_offset = 0
        for batch in parquet.iter_batches(batch_size=2048, row_groups=[group], columns=sorted(columns), use_threads=False):
            timestamps = batch.column(batch.schema.get_field_index('trade_timestamp')).to_numpy(zero_copy_only=False)
            if len(timestamps):
                if ((previous_ms is not None and timestamps[0] <= previous_ms)
                        or np.any(timestamps[1:] <= timestamps[:-1])):
                    raise ValueError(f'{source.name} trade_timestamp is not strictly increasing')
                previous_ms = int(timestamps[-1])
            lower = int(np.searchsorted(timestamps, start_ms, side='left'))
            upper = int(np.searchsorted(timestamps, end_ms, side='right'))
            for selected_index, row in enumerate(batch.slice(lower, upper - lower).to_pylist()):
                yield offset + group_offset + lower + selected_index + 1, row
            group_offset += batch.num_rows
        offset += metadata.num_rows


def _iter_signal_bar_groups(
    selections: tuple[dict[str, str], ...], *, start_ns: int, end_ns: int,
    backward_factors: dict[
        str, dict[str, tuple[tuple[date, ...], tuple[tuple[date, date, Decimal], ...]]]
    ],
):
    """Scan one MIN1 Parquet once and fan out bounded rows to series variants."""
    from .physical_signal_catalog import iter_physical_signal_groups
    if selections and any("physical_contract_uid" in item for item in selections):
        yield from iter_physical_signal_groups(selections, start_ns=start_ns, end_ns=end_ns)
        return
    import pyarrow.parquet as pq

    if not selections or len(selections) > 6:
        raise ValueError("continuous series scan group must contain 1..6 variants")
    source = Path(selections[0]["source_path"]).resolve(strict=True)
    if any(Path(item["source_path"]).resolve(strict=True) != source for item in selections):
        raise ValueError("continuous series scan group must share one source file")
    parquet = pq.ParquetFile(source)
    columns = {
        "trade_time", "trade_timestamp", "trading_day", "contract_uid",
        "instrument_id", "open_price", "highest_price", "lowest_price",
        "close_price", "volume", "open_interest",
    }
    if any(
        item["price_basis"] == "front_adjusted_future_dependent"
        for item in selections
    ):
        columns.update(("adjustment_mul", "adjustment_add"))
    supported_bases = {
        "raw", "causal_back_adjusted", "front_adjusted_future_dependent",
    }
    if any(item["price_basis"] not in supported_bases for item in selections):
        raise ValueError("continuous signal scan has an unsupported price basis")
    missing = columns - set(parquet.schema_arrow.names)
    if missing:
        raise ValueError(f"{source.name} missing signal fields: {sorted(missing)}")
    start_ms = (start_ns + 999_999) // 1_000_000
    end_ms = end_ns // 1_000_000
    if start_ms > end_ms:
        return
    time_column_index = parquet.schema_arrow.get_field_index("trade_timestamp")
    if time_column_index < 0:
        raise ValueError(f"{source.name} has no trade_timestamp column")
    factors_by_selection = tuple(
        backward_factors.get(item["backing_product_name"], {})
        for item in selections
    )
    factor_caches: tuple[dict[str, tuple[date, date, Decimal]], ...] = tuple(
        {} for _item in selections
    )
    previous_ns: int | None = None
    source_path = str(source)
    for row_number, row in _selected_signal_rows(
        parquet, source, columns=columns, start_ms=start_ms, end_ms=end_ms,
    ):
        uid = str(row["contract_uid"] or "")
        if not uid:
            raise ValueError("continuous signal row has no physical contract mapping")
        clock = minute_clock(
            row["trade_time"], int(row["trade_timestamp"]), raw_unit="ms",
        )
        if previous_ns is not None and clock.interval_end_ns <= previous_ns:
            raise ValueError("continuous signal rows are duplicated or out of order")
        previous_ns = clock.interval_end_ns
        if not start_ns <= clock.available_at_ns <= end_ns:
            continue
        raw_day = row["trading_day"]
        trading_day = raw_day.date() if isinstance(raw_day, datetime) else raw_day
        bars = []
        for index, selection in enumerate(selections):
            basis = selection["price_basis"]
            if basis == "causal_back_adjusted":
                factor_cache = factor_caches[index]
                cached_interval = factor_cache.get(uid)
                if cached_interval is not None and cached_interval[0] <= trading_day <= cached_interval[1]:
                    multiplier = cached_interval[2]
                else:
                    indexed = factors_by_selection[index].get(uid)
                    intervals = () if indexed is None else indexed[1]
                    factor_index = -1 if indexed is None else bisect_right(
                        indexed[0], trading_day,
                    ) - 1
                    if (factor_index < 0 or factor_index >= len(intervals)
                            or trading_day > intervals[factor_index][1]):
                        multiplier = None
                    else:
                        cached_interval = intervals[factor_index]
                        factor_cache[uid] = cached_interval
                        multiplier = cached_interval[2]
                if multiplier is None:
                    raise ValueError(
                        f"{selection['backing_product_name']}/{uid}/{trading_day}: missing causal factor"
                    )
                additive = Decimal(0)
            elif basis == "front_adjusted_future_dependent":
                multiplier = _finite_decimal(
                    row["adjustment_mul"], "adjustment_mul", uid,
                )
                additive = _finite_decimal(
                    row.get("adjustment_add") or 0, "adjustment_add", uid,
                )
            else:
                multiplier, additive = Decimal(1), Decimal(0)
            if multiplier <= 0:
                raise ValueError(
                    f"{uid}: signal adjustment multiplier must be positive"
                )

            def adjusted(field: str) -> Decimal:
                value = _finite_decimal(row[field], field, uid) * multiplier + additive
                return value.quantize(
                    Decimal("0.000000001"), rounding=ROUND_HALF_EVEN,
                )

            bars.append(MarketBar(
                contract_uid=uid,
                instrument_code=str(row["instrument_id"] or uid),
                trading_day=trading_day,
                clock=clock,
                open=adjusted("open_price"), high=adjusted("highest_price"),
                low=adjusted("lowest_price"), close=adjusted("close_price"),
                volume=_finite_decimal(row["volume"], "volume", uid),
                open_interest=_finite_decimal(
                    row.get("open_interest"), "open_interest", uid, optional=True,
                ),
                source_path=source_path, row_number=row_number,
                continuous_product=selection["series_ref"],
            ))
        yield tuple(bars)

_SESSION_RE = re.compile(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})")


def _trading_day_map(path: str) -> dict[Any, Any]:
    """Read the source's trading-day labels once and map each to its predecessor."""
    try:
        import pyarrow.dataset as ds
        scanner = ds.dataset(path, format="parquet").scanner(
            columns=["TRADING_DAY"], batch_size=4096, use_threads=False,
        )
        unique_days = set()
        for batch in scanner.to_batches():
            unique_days.update(
                value.date() if isinstance(value, datetime) else value
                for value in batch.column("TRADING_DAY").to_pylist()
                if value is not None
            )
        values = sorted(unique_days)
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
    products_by_name: dict[str, list[Any]] | None = None
    result = []
    for selection in request.staging_requests:
        if selection.role == "signal":
            result.append(selection)
            continue
        paths = []
        for selected_path in selection.paths:
            # A continuous-series product is independent of its parent
            # product. Only its execution scope expands through the explicitly
            # bound source_product_ref; signal loading retains the series ID.
            path = (
                _signal_selection(selected_path)["source_product_ref"]
                if ("/ContinuousSeries/_products/" in selected_path
                    or "/_series/" in selected_path)
                else selected_path
            )
            if path not in expanded:
                contract_uid = classifier_contract_uid(path)
                if contract_uid is not None:
                    expanded[path] = (contract_uid,)
                elif "/_products/" not in path:
                    parts = path.split("|")
                    if len(parts) != 4 or parts[1] != "F":
                        raise ValueError(f"unsupported source contract reference: {path}")
                    expanded[path] = (path,)
                else:
                    if products_by_name is None:
                        from .CNFutures import get_all_futures
                        products_by_name = {}
                        for product in get_all_futures():
                            for name in {
                                str(product.name), str(getattr(product, "alias", "")),
                            }:
                                products_by_name.setdefault(name, []).append(product)
                    name = path.rsplit("/_products/", 1)[-1]
                    matches = products_by_name.get(name, ())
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
        result.append(CatalogStagingRequest(
            tuple(dict.fromkeys(paths)), role=selection.role,
        ))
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


def _selected_paths(request: CatalogLoadRequest, *, role: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(
        path for selection in request.staging_requests if selection.role == role
        for path in selection.paths
    ))


def _selected_contracts(request: CatalogLoadRequest) -> tuple[str, ...]:
    return tuple(dict.fromkeys(
        uid for selection in _contract_requests(request)
        if selection.role == "execution" for uid in selection.paths
    ))


def _catalog_receipt(directory: Path, name: str) -> dict[str, Any]:
    receipt = json.loads((directory / name).read_text(encoding="utf-8"))
    if not isinstance(receipt, dict):
        raise ValueError(f"invalid frozen catalog receipt: {directory}")
    return receipt


def _execution_contracts_for_routes(
    request: CatalogLoadRequest,
    observations: list[tuple[SignalCatalogRef, dict[str, Any]]],
    execution_candidates: tuple[str, ...],
) -> tuple[str, ...]:
    """Keep observed contracts inside the explicitly selected execution scope.

    Product catalog date queries can omit a listed far contract while a
    continuous secondary series is already routed to it. An explicit product
    path authorizes resolving that route against the physical lifecycle; an
    explicit contract path still restricts execution to its exact UID.
    """
    candidates = set(execution_candidates)
    product_scopes = {
        (_signal_selection(path)["source_product_ref"]
         if ("/ContinuousSeries/_products/" in path or "/_series/" in path)
         else path)
        for path in _selected_paths(request, role="execution")
        if "/_products/" in path and classifier_contract_uid(path) is None
    }
    routed = tuple(dict.fromkeys(
        str(item["contract_uid"]) for _ref, item in observations
    ))
    routed_set = set(routed)
    out_of_scope = {
        str(item["contract_uid"])
        for ref, item in observations
        if str(item["contract_uid"]) not in candidates
        and ref.source_product_ref not in product_scopes
    }
    if out_of_scope:
        raise ValueError(
            "signal mapping references physical contracts outside the frozen execution scope: "
            + ", ".join(sorted(out_of_scope))
        )
    selected = tuple(uid for uid in execution_candidates if uid in routed_set)
    return selected + tuple(uid for uid in routed if uid not in candidates)


def _signal_history_start(
    source_path: str, *, start_ns: int, anchor_ns: int,
    requirement: CatalogHistoryRequirement | None,
) -> int:
    """Resolve Alpha's history units against this source's trading-day index."""
    import numpy as np
    if requirement is None:
        return start_ns
    alpha_requirement = {
        "combined": {
            "source_bars": requirement.source_bars,
            "trading_days": requirement.trading_days,
            "elapsed_ns": requirement.elapsed_ns,
            "full_partitions": requirement.full_partitions,
            "blockers": [],
        }
    }
    if not (requirement.source_bars or requirement.trading_days
            or requirement.full_partitions):
        return min(start_ns, anchor_ns - requirement.elapsed_ns)

    import pyarrow.parquet as pq
    from alpha.factor import required_history_start

    source = Path(source_path).resolve(strict=True)
    parquet = pq.ParquetFile(source)
    schema = parquet.schema_arrow
    timestamp_index = schema.get_field_index("trade_timestamp")
    day_index = schema.get_field_index("trading_day")
    if timestamp_index < 0 or day_index < 0:
        raise ValueError(f"{source.name} lacks the history timestamp/trading_day index")
    anchor_ms = (anchor_ns + 999_999) // 1_000_000

    # Exclude the possibly partial trading day containing the formal start.
    anchor_day = None
    for group_index in range(parquet.num_row_groups):
        metadata = parquet.metadata.row_group(group_index)
        column = metadata.column(timestamp_index)
        stats = column.statistics
        if stats is not None and stats.has_min_max and int(stats.max) < anchor_ms:
            continue
        if metadata.num_rows > _MAX_SIGNAL_ROW_GROUP_ROWS:
            raise ValueError(
                f"{source.name} row group {group_index} exceeds the bounded history index limit"
            )
        table = parquet.read_row_group(
            group_index, columns=["trade_timestamp", "trading_day"],
            use_threads=False,
        )
        timestamps = np.asarray(
            table.column("trade_timestamp").to_numpy(zero_copy_only=False),
            dtype=np.int64,
        )
        offset = int(np.searchsorted(timestamps, anchor_ms, side="left"))
        if offset < len(timestamps):
            raw_day = table.column("trading_day")[offset].as_py()
            anchor_day = raw_day.date() if isinstance(raw_day, datetime) else raw_day
            if not isinstance(anchor_day, date):
                raise ValueError(f"{source.name} has an invalid trading_day index")
            break

    completed: dict[date, list[int]] = {}
    current_day: date | None = None
    current: list[int] | None = None
    previous_group_first_ns: int | None = None

    def finish_current() -> int | None:
        nonlocal current_day, current
        if current_day is not None and current is not None:
            completed[current_day] = current
        current_day, current = None, None
        return resolved_if_sufficient()

    def resolved_if_sufficient() -> int | None:
        day_count = requirement.trading_days + requirement.full_partitions
        ordered = sorted(completed.values(), key=lambda item: item[0])
        if len(ordered) < day_count:
            return None
        earlier = ordered[:len(ordered) - day_count] if day_count else ordered
        if sum(item[2] for item in earlier) < requirement.source_bars:
            return None
        return required_history_start(
            alpha_requirement, trading_start_ns=anchor_ns,
            sessions=[tuple(item) for item in ordered],
        )

    for group_index in range(parquet.num_row_groups - 1, -1, -1):
        metadata = parquet.metadata.row_group(group_index)
        if metadata.num_rows > _MAX_SIGNAL_ROW_GROUP_ROWS:
            raise ValueError(
                f"{source.name} row group {group_index} exceeds the bounded history index limit"
            )
        stats = metadata.column(timestamp_index).statistics
        if stats is not None and stats.has_min_max and int(stats.min) >= anchor_ms:
            continue
        table = parquet.read_row_group(
            group_index, columns=["trade_timestamp", "trading_day"],
            use_threads=False,
        )
        timestamps = np.asarray(
            table.column("trade_timestamp").to_numpy(zero_copy_only=False),
            dtype=np.int64,
        )
        if len(timestamps) > 1 and np.any(timestamps[1:] <= timestamps[:-1]):
            raise ValueError(f"{source.name} history timestamps are not strictly increasing")
        upper = int(np.searchsorted(timestamps, anchor_ms, side="left"))
        selected = timestamps[:upper]
        if not len(selected):
            continue
        if (previous_group_first_ns is not None
                and int(selected[-1]) * 1_000_000 >= previous_group_first_ns):
            raise ValueError(f"{source.name} history row groups are out of order")
        previous_group_first_ns = int(selected[0]) * 1_000_000
        days = table.column("trading_day").slice(0, upper).to_pylist()
        for timestamp_ms, raw_day in zip(selected[::-1], reversed(days), strict=True):
            trading_day = raw_day.date() if isinstance(raw_day, datetime) else raw_day
            if not isinstance(trading_day, date):
                raise ValueError(f"{source.name} has an invalid trading_day index")
            if anchor_day is not None and trading_day == anchor_day:
                continue
            if current_day is not None and trading_day > current_day:
                raise ValueError(f"{source.name} trading_day index is not chronological")
            if current_day is not None and trading_day != current_day:
                resolved = finish_current()
                if resolved is not None:
                    return min(start_ns, resolved)
                current = None
            timestamp_ns = int(timestamp_ms) * 1_000_000
            if current_day != trading_day:
                current_day = trading_day
                current = [timestamp_ns - 60_000_000_000, timestamp_ns, 1]
            else:
                assert current is not None
                current[0] = min(current[0], timestamp_ns - 60_000_000_000)
                current[1] = max(current[1], timestamp_ns)
                current[2] += 1

    finish_current()
    return min(start_ns, required_history_start(
        alpha_requirement, trading_start_ns=anchor_ns,
        sessions=[tuple(item) for item in sorted(completed.values(), key=lambda row: row[0])],
    ))


def _daily_history_start(
    term_path: str | Path, product: Any, contract_uid: str, *,
    request: CatalogLoadRequest,
) -> int:
    """Resolve DAY1 history from source-owned dates and session boundaries."""
    requirement = request.history_requirement
    anchor_ns = request.performance_start_ns or request.start_ns
    if requirement is None:
        return request.start_ns
    if not (requirement.source_bars or requirement.trading_days
            or requirement.elapsed_ns or requirement.full_partitions):
        return min(request.start_ns, anchor_ns)
    if not (requirement.source_bars or requirement.trading_days
            or requirement.full_partitions):
        return min(request.start_ns, anchor_ns - requirement.elapsed_ns)
    import pyarrow.dataset as ds
    from alpha.factor import required_history_start

    source = Path(term_path).resolve(strict=True)
    dataset = ds.dataset(source, format="parquet")
    required = {"TRADING_DAY", "CONTRACT_UID"}
    missing = required - set(dataset.schema.names)
    if missing:
        raise ValueError(f"{source.name} lacks DAY1 history fields: {sorted(missing)}")
    scanner = dataset.scanner(
        columns=["TRADING_DAY", "CONTRACT_UID"],
        filter=ds.field("CONTRACT_UID") == contract_uid,
        batch_size=2048, use_threads=False,
    )
    days: set[date] = set()
    for batch in scanner.to_batches():
        for raw_day in batch.column("TRADING_DAY").to_pylist():
            trading_day = raw_day.date() if isinstance(raw_day, datetime) else raw_day
            if isinstance(trading_day, date):
                days.add(trading_day)
    previous_days = _trading_day_map(str(source))
    session_for_day = _session_for_day(product, previous_days)
    sessions = []
    for trading_day in sorted(days):
        opened, closed = session_for_day(trading_day)
        start_ns = int(opened.timestamp() * 1_000_000_000)
        end_ns = int(closed.timestamp() * 1_000_000_000)
        sessions.append((start_ns, end_ns, 1))
    return min(request.start_ns, required_history_start(
        {
            "combined": {
                "source_bars": requirement.source_bars,
                "trading_days": requirement.trading_days,
                "elapsed_ns": requirement.elapsed_ns,
                "full_partitions": requirement.full_partitions,
                "blockers": [],
            }
        },
        trading_start_ns=anchor_ns, sessions=sessions,
    ))


def _stage_signal_execution_catalogs(request: CatalogLoadRequest) -> CatalogSet:
    if request.frequency != "MIN1":
        raise ValueError("LocalCNFutures continuous signals currently support MIN1 only")
    if not request.signal_member_id:
        raise ValueError("signal staging requires its own Bundle member identity")
    signal_paths = _selected_paths(request, role="signal")
    execution_candidates = _selected_contracts(request)
    if not signal_paths or not execution_candidates:
        raise ValueError("dual-plane staging requires signal paths and physical execution paths")
    request.target_root.mkdir(parents=True, exist_ok=True)
    authority = request.source_authority or request.bundle_id
    staged_signals: list[SignalCatalogRef] = []
    observations: list[tuple[SignalCatalogRef, dict[str, Any]]] = []
    with _staged_catalogs() as created:
        signal_root = request.target_root / "_signals"
        if not signal_root.exists():
            signal_root.mkdir()
            created.append(signal_root)
        selections = [(path, _signal_selection(path)) for path in signal_paths]
        for _path, selection in selections:
            selection["signal_member_id"] = (
                request.member_id if "physical_contract_uid" in selection else request.signal_member_id
            )
        effective_policies = []
        for _path, selection in selections:
            effective_policies.append(
                _adjustment_policy_for_series(selection["price_basis"])
            )
        backward_factors = _backward_adjustments({
            selection["backing_product_name"] for _path, selection in selections
            if selection["price_basis"] == "causal_back_adjusted"
        })
        remaining = request.max_input_bars
        grouped: dict[str, list[tuple[int, str, dict[str, str]]]] = {}
        for index, (path, selection) in enumerate(selections):
            source = str(Path(selection["source_path"]).resolve(strict=True))
            grouped.setdefault(source, []).append((index, path, selection))
        staged_by_index = {}
        history_starts: dict[str, int] = {}
        for source, group in grouped.items():
            if remaining is not None and remaining <= 0:
                raise ValueError("signal catalogs exceed the total Bar budget")
            signal_start_ns = _signal_history_start(
                source, start_ns=request.start_ns,
                anchor_ns=request.performance_start_ns or request.start_ns,
                requirement=request.history_requirement,
            )
            history_starts[source] = signal_start_ns
            targets = []
            requests = []
            for index, _path, selection in group:
                product_ref = (
                    f"{authority}/{request.bundle_id}@{request.bundle_version}/"
                    f"{selection['signal_member_id']}/{selection['series_ref']}"
                )
                target = signal_root / hashlib.sha256(
                    product_ref.encode("utf-8")
                ).hexdigest()[:24]
                targets.append(target)
                requests.append(SignalCatalogWriteRequest(
                    target_dir=target, signal_product_ref=product_ref,
                    series_ref=selection["series_ref"],
                    price_basis=selection["price_basis"],
                    bundle_id=request.bundle_id,
                    bundle_version=request.bundle_version,
                    bundle_fingerprint=request.bundle_fingerprint,
                    member_id=selection["signal_member_id"],
                    source_manager_id=request.source_manager_id,
                    source_node_id=request.source_node_id,
                    source_installation_ref=request.source_installation_ref,
                    source_product_ref=selection["source_product_ref"],
                    adjustment_policy=effective_policies[index],
                ))
            receipts = stage_signal_minute_catalog_group(
                source, tuple(requests),
                _iter_signal_bar_groups(
                    tuple(item[2] for item in group),
                    start_ns=signal_start_ns, end_ns=request.end_ns,
                    backward_factors=backward_factors,
                ),
                max_bars=_MAX_SIGNAL_CATALOG_BARS,
                max_total_bars=remaining,
                batch_bars=min(
                    4_096,
                    max(1, remaining) if remaining is not None else 4_096,
                ),
            )
            created.extend(targets)
            if remaining is not None:
                remaining -= sum(item.selected_count for item in receipts)
            for (index, _path, selection), target, receipt, write_request in zip(
                group, targets, receipts, requests, strict=True,
            ):
                ref = SignalCatalogRef(
                    authority=authority, bundle_id=request.bundle_id,
                    member_id=selection["signal_member_id"],
                    series_ref=selection["series_ref"],
                    product_ref=write_request.signal_product_ref,
                    source_product_ref=selection["source_product_ref"],
                    instrument_id=receipt.instrument_id, catalog_dir=target,
                    bar_type=receipt.bar_type, price_basis=receipt.price_basis,
                    source_revision=receipt.source_sha256,
                    adjustment_policy=receipt.adjustment_policy,
                    bundle_version=request.bundle_version,
                    bundle_fingerprint=request.bundle_fingerprint,
                    source_manager_id=request.source_manager_id,
                    source_node_id=request.source_node_id,
                    source_installation_ref=request.source_installation_ref,
                )
                staged_by_index[index] = (ref, receipt)

        for index in range(len(selections)):
            ref, receipt = staged_by_index[index]
            staged_signals.append(ref)
            observations.extend((ref, item) for item in receipt.route_observations)

        if request.term_columns:
            term_root = request.target_root / "_term_curves"
            if not term_root.exists():
                term_root.mkdir()
                created.append(term_root)
            term_refs: dict[str, TermCurveCatalogRef] = {}
            for signal_ref, observation in observations:
                if signal_ref.product_ref in term_refs:
                    continue
                contract = find_catalog_contract(str(observation["contract_uid"]))
                parent = contract.get_parent_product() if contract is not None else None
                if parent is None:
                    raise ValueError(
                        "term curve input has no listed-contract parent for its signal product"
                    )
                selection = next(
                    item for item in selections
                    if item[1]["source_product_ref"] == signal_ref.source_product_ref
                    and item[1]["series_ref"] == signal_ref.series_ref
                )[1]
                curve_target = term_root / hashlib.sha256(
                    signal_ref.product_ref.encode("utf-8")
                ).hexdigest()[:24]
                created.append(curve_target)
                term_refs[signal_ref.product_ref] = _stage_term_curve_catalog(
                    replace(
                        request,
                        start_ns=history_starts[str(Path(selection["source_path"]).resolve(strict=True))],
                    ),
                    selection, signal_ref, parent, curve_target,
                )
            staged_signals = [
                replace(item, term_curve_catalog=term_refs.get(item.product_ref))
                for item in staged_signals
            ]
            observations = [
                (replace(ref, term_curve_catalog=term_refs.get(ref.product_ref)), item)
                for ref, item in observations
            ]

        contracts = _execution_contracts_for_routes(
            request, observations, execution_candidates,
        )
        if not contracts:
            raise ValueError("selected signal window has no physical execution routes")
        if remaining is not None and remaining < 1:
            raise ValueError("physical catalogs exceed the total Bar budget")
        physical_request = replace(
            request,
            start_ns=min(history_starts.values()),
            performance_start_ns=request.performance_start_ns or request.start_ns,
            max_input_bars=remaining,
        )
        staged_physical = _stage_contract_catalogs(physical_request, contracts)
        physical_dirs = {uid: Path(value["catalog_dir"]) for uid, value in staged_physical.items()}
        created.extend(physical_dirs.values())

        source_products_by_uid: dict[str, set[str]] = {}
        for ref, item in observations:
            source_products_by_uid.setdefault(str(item["contract_uid"]), set()).add(
                ref.source_product_ref,
            )
        physical_refs: list[CatalogMemberRef] = []
        physical_by_source_and_uid: dict[tuple[str, str], CatalogMemberRef] = {}
        for uid in contracts:
            directory = physical_dirs[uid]
            receipt = _catalog_receipt(directory, "factor_tester_catalog_receipt.json")
            if receipt.get("contract_uid") != uid:
                raise ValueError("physical catalog receipt identity differs from its frozen contract")
            for source_product_ref in sorted(source_products_by_uid.get(uid, ())):
                product_ref = (
                    f"{authority}/{request.bundle_id}@{request.bundle_version}/"
                    f"{request.member_id}/{source_product_ref}"
                )
                physical_ref = CatalogMemberRef(
                    authority=authority, bundle_id=request.bundle_id,
                    member_id=request.member_id, product_ref=product_ref,
                    source_product_ref=source_product_ref, contract_uid=uid,
                    catalog_dir=directory, bar_type=str(receipt["bar_type"]),
                    source_revision=str(receipt["source_sha256"]),
                    bundle_version=request.bundle_version,
                    bundle_fingerprint=request.bundle_fingerprint,
                    source_manager_id=request.source_manager_id,
                    source_node_id=request.source_node_id,
                    source_installation_ref=request.source_installation_ref,
                )
                physical_refs.append(physical_ref)
                physical_by_source_and_uid[(source_product_ref, uid)] = physical_ref

        routes = []
        for signal_ref, observation in observations:
            uid = str(observation["contract_uid"])
            execution_ref = physical_by_source_and_uid.get((signal_ref.source_product_ref, uid))
            if execution_ref is None:
                raise ValueError(f"no frozen physical catalog for signal route {uid}")
            routes.append(ExecutionRouteRef(
                signal_ref=signal_ref, execution_ref=execution_ref,
                effective_at_ns=int(observation["effective_at_ns"]),
                observed_at_ns=int(observation["observed_at_ns"]),
                mapping_ref=str(observation["mapping_ref"]),
                availability_basis=observation.get("availability_basis", "first_bar_observation"),
            ))
        return CatalogSet(
            tuple(physical_refs), tuple(staged_signals), tuple(routes),
        )


def stage_catalogs(request: CatalogLoadRequest) -> CatalogSet:
    """Stage the typed signal and listed-contract routes required by a RunSpec."""
    return _stage_signal_execution_catalogs(request)


def read_adjustment_inputs(
    *, offer, column_ref: dict[str, Any], contract_uids: list[str],
    start_date: str, end_date: str, max_rows: int,
) -> dict[str, Any]:
    """Read exact source-owned daily values; Alpha Rust evaluates the plan."""
    import pyarrow.dataset as ds

    from sources.LocalCNFutures import ROLLER_INFO_PATH, TERM_STRUCTURE_PATH

    first_day = date.fromisoformat(start_date)
    last_day = date.fromisoformat(end_date)
    if not isinstance(column_ref, dict):
        raise ValueError("LocalCNFutures adjustment column reference must be an object")
    native_column = column_ref.get("kind") == "native_column"
    if native_column:
        if column_ref.get("product_ref") != offer.product_ref:
            raise ValueError("LocalCNFutures native adjustment column belongs to another product")
    elif column_ref.get("member_id") != offer.member_id:
        raise ValueError("LocalCNFutures adjustment column is not bound to its offered member")
    selection_ref = str(
        column_ref.get("series_ref") or column_ref.get("product_ref") or "",
    ).removeprefix("product:")
    if "::" not in selection_ref:
        selection_ref += "::primary_raw"
    product_name = str(_signal_selection(selection_ref)["backing_product_name"])
    normalized_products = {
        product_name,
        re.sub(r"(?:_S|-S)(?=\.)", "", product_name),
    }
    selected_uids = set(contract_uids)

    term = ds.dataset(TERM_STRUCTURE_PATH, format="parquet")
    if native_column:
        native_fields = {
            "OPEN", "HIGH", "LOW", "CLOSE", "VWAP",
            "SETTLEMENT_PRICE", "PRE_SETTLEMENT_PRICE",
        }
        column = column_ref.get("column")
        if not isinstance(column, str) or column not in native_fields:
            raise ValueError(f"LocalCNFutures has no native adjustment column {column!r}")
    else:
        # A Bundle column can have its own price semantics even when its
        # presentation maps to a native column such as VWAP.
        column = column_ref.get("source_column")
    if not isinstance(column, str) or column not in term.schema.names:
        raise ValueError(f"LocalCNFutures adjustment source column {column!r} is missing")
    physical = column

    roller = ds.dataset(ROLLER_INFO_PATH, format="parquet")
    required = {"PRODUCT", "CONTRACT_UID", "STARTDATE", "ENDDATE"}
    if missing := required - set(roller.schema.names):
        raise ValueError(f"roller_info lacks adjustment calendar fields: {sorted(missing)}")
    scanner = roller.scanner(
        columns=sorted(required),
        filter=(ds.field("PRODUCT").isin(sorted(normalized_products))
                & ds.field("CONTRACT_UID").isin(sorted(selected_uids))),
        batch_size=2048, use_threads=False,
    )
    interval_by_uid = {}
    for batch in scanner.to_batches():
        for row in batch.to_pylist():
            uid = str(row.get("CONTRACT_UID") or "")
            start = row.get("STARTDATE")
            end = row.get("ENDDATE")
            start = start.date() if isinstance(start, datetime) else start
            end = end.date() if isinstance(end, datetime) else end
            if uid not in selected_uids or not isinstance(start, date):
                continue
            candidate = {
                "contract_uid": uid, "start_day": start.isoformat(),
                "end_day": end.isoformat() if isinstance(end, date) else None,
            }
            current = interval_by_uid.get(uid)
            if current is None or candidate["start_day"] < current["start_day"]:
                interval_by_uid[uid] = candidate
    if set(interval_by_uid) != selected_uids:
        missing_uids = sorted(selected_uids - set(interval_by_uid))
        raise ValueError(
            "LocalCNFutures has no source contract calendar for "
            + ", ".join(missing_uids[:8])
        )

    term_required = {"PRODUCT", "TRADING_DAY", "CONTRACT_UID", physical}
    if missing := term_required - set(term.schema.names):
        raise ValueError(f"term structure lacks adjustment fields: {sorted(missing)}")
    term_products = {
        re.sub(r"(?:_S|-S)(?=\.)", "", value)
        for value in normalized_products
    }
    term_scanner = term.scanner(
        columns=["PRODUCT", "TRADING_DAY", "CONTRACT_UID", physical],
        filter=(ds.field("PRODUCT").isin(sorted(term_products))
                & ds.field("CONTRACT_UID").isin(sorted(selected_uids))
                & (ds.field("TRADING_DAY") >= first_day)
                & (ds.field("TRADING_DAY") <= last_day)),
        batch_size=2048, use_threads=False,
    )
    rows = []
    seen = set()
    for batch in term_scanner.to_batches():
        for row in batch.to_pylist():
            uid = str(row.get("CONTRACT_UID") or "")
            trading_day = row.get("TRADING_DAY")
            trading_day = trading_day.date() if isinstance(trading_day, datetime) else trading_day
            if uid not in selected_uids or not isinstance(trading_day, date):
                continue
            if not first_day <= trading_day <= last_day:
                continue
            key = (uid, trading_day)
            if key in seen:
                raise ValueError(f"duplicate source adjustment value for {uid}/{trading_day}")
            seen.add(key)
            value = row.get(physical)
            if value is None:
                continue
            number = _finite_decimal(value, physical, uid)
            rows.append({
                "contract_uid": uid,
                "trading_day": trading_day.isoformat(),
                "value": str(number),
            })
            if len(rows) > max_rows:
                raise ValueError("LocalCNFutures adjustment history exceeds row budget")
    rows.sort(key=lambda item: (item["contract_uid"], item["trading_day"]))
    return {
        "contract_intervals": [interval_by_uid[key] for key in sorted(interval_by_uid)],
        "rows": rows,
    }


def stage_contract_catalogs(request: CatalogLoadRequest) -> dict[str, dict[str, str]]:
    """Stage each physical contract within its listed trading dates and the requested window."""
    contracts = _selected_contracts(request)
    if not contracts:
        raise ValueError("catalog staging request has no physical execution paths")
    if request.history_requirement is not None:
        starts = []
        for uid in contracts:
            product = find_catalog_contract(uid)
            if product is None:
                raise ValueError(f"contract is not in the product catalog: {uid}")
            parent = product.get_parent_product()
            if request.frequency == "MIN1":
                source_path = catalog_minute_contract_path(uid)
                starts.append(_signal_history_start(
                    str(source_path), start_ns=request.start_ns,
                    anchor_ns=request.performance_start_ns or request.start_ns,
                    requirement=request.history_requirement,
                ))
            elif request.frequency == "DAY1":
                if parent is None:
                    raise ValueError(f"contract has no parent product: {uid}")
                term_path = parent.get_term_structure_path()
                if not term_path:
                    raise ValueError(f"product has no DAY1 term-structure artifact: {uid}")
                starts.append(_daily_history_start(
                    term_path, parent, uid, request=request,
                ))
            else:
                raise ValueError(
                    f"automatic history prefetch is unsupported for {request.frequency}"
                )
        request = replace(request, start_ns=min(starts, default=request.start_ns))
    return _stage_contract_catalogs(request, contracts)


def _official_settlement_input(
    request: CatalogLoadRequest, contract_uid: str, spec: FuturesContractSpec,
    *, start_ns: int, end_ns: int,
) -> SettlementCatalogInput | None:
    if request.settlement_inputs is None:
        return None
    instrument_id = f"{spec.instrument_code}.{spec.venue}"
    if instrument_id not in request.settlement_inputs:
        raise ValueError(f"{instrument_id}: physical contract has no frozen settlement eligibility")
    pin = request.settlement_inputs[instrument_id]
    if pin is None:
        return None
    if pin.contract_uid != contract_uid:
        raise ValueError(f"{instrument_id}: frozen settlement contract identity changed")
    module, _, name = (request.settlement_input_provider or "").partition(":")
    if not module or not name:
        raise ValueError(f"{request.member_id}: no registered official settlement input provider")
    provider = getattr(import_module(module), name)
    source = provider(
        pin=pin, rule_set_ref=request.settlement_rule_set_ref,
        start_ns=start_ns, end_ns=end_ns,
    )
    if (not isinstance(source, SettlementCatalogInput)
            or source.source_sha256 != pin.source_sha256
            or source.rule_set_ref != request.settlement_rule_set_ref
            or sorted(day.isoformat() for day in source.trading_days) != list(pin.trading_days)):
        raise ValueError(f"{instrument_id}: settlement provider input differs from the frozen pin")
    return source


def _stage_contract_catalogs(
    request: CatalogLoadRequest, contracts: tuple[str, ...],
) -> dict[str, dict[str, str]]:
    from .FeeData import reuse_latest_contract_fees

    frequency = request.frequency
    source_key = request.source_key
    start_ns, end_ns = request.start_ns, request.end_ns
    target_root = request.target_root
    remaining = request.max_input_bars
    bundle_identity = dict(
        bundle_id=request.bundle_id, bundle_version=request.bundle_version,
        bundle_fingerprint=request.bundle_fingerprint, member_id=request.member_id,
        source_manager_id=request.source_manager_id, source_node_id=request.source_node_id,
        source_installation_ref=request.source_installation_ref,
    )
    if frequency not in {"MIN1", "DAY1"}:
        raise ValueError(f"{frequency}: unsupported source-owned catalog frequency")
    if "FieldHistory:market_rules:exchange" not in request.related_members:
        raise ValueError(
            "LocalCNFutures market member does not declare its historical rules member"
        )
    target_root.mkdir(parents=True, exist_ok=True)
    catalogs: dict[str, dict[str, str]] = {}
    with settlement_digest_scope(), reuse_latest_contract_fees(), _staged_catalogs() as created:
        for contract_uid in contracts:
            product = find_catalog_contract(contract_uid)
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
            performance_start = request.performance_start_ns or start_ns
            clipped_end = min(end_ns, spec.expiration_ns)
            trading_end_ns = row.get("trading_end_ns") if frequency == "MIN1" else None
            last_bar_bound = clipped_end if trading_end_ns is None else min(clipped_end, trading_end_ns)
            active_start = performance_start if performance_start <= last_bar_bound else start_ns
            clipped_start = max(active_start, spec.activation_ns)
            if trading_end_ns is not None and clipped_start <= trading_end_ns <= clipped_end:
                spec = replace(spec, provenance=(
                    f"{spec.provenance}; final trading session: {row['trading_end_source']}"
                ))
            if remaining is not None and remaining <= 0:
                raise ValueError("catalog staging exceeds the total Bar budget")
            budget = min(100_000, remaining) if remaining is not None else 100_000
            settlement_input = _official_settlement_input(
                request, contract_uid, spec,
                start_ns=max(clipped_start, request.performance_start_ns or clipped_start),
                end_ns=clipped_end,
            )
            if frequency == "MIN1":
                receipt = stage_contract_minute_catalog(
                    catalog_minute_contract_path(contract_uid), target,
                    contract_uid=contract_uid, instrument_spec=spec,
                    start_ns=clipped_start, end_ns=clipped_end,
                    max_bars=budget, settlement_input=settlement_input,
                    **({"trading_end_ns": trading_end_ns} if trading_end_ns is not None else {}),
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
                    max_bars=budget, settlement_input=settlement_input,
                    product_codes=set(codes),
                    session_for_day=_session_for_day(
                        parent, _trading_day_map(term_path),
                    ),
                    **bundle_identity,
                )
            created.append(target)
            if settlement_input is not None:
                pin = request.settlement_inputs[receipt.instrument_id]
                if canonical_hash(receipt.settlement_records) != pin.settlement_records_sha256:
                    raise ValueError(f"{receipt.instrument_id}: staged settlement records differ from the frozen pin")
            if remaining is not None:
                count = getattr(receipt, 'selected_count', None)
                if type(count) is not int or count <= 0 or count > budget:
                    raise ValueError("catalog receipt exceeds the total Bar budget")
                remaining -= count
            catalogs[contract_uid] = {
                "catalog_dir": str(target), "contract_uid": str(contract_uid),
            }
    return catalogs
