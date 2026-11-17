"""Alpha Rust factor precompute pass before Nautilus trading replay."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Callable, Mapping, Sequence

from server.services.nautilus_bridge.replay.catalog_replay import replay_catalog_batches
from .budgets import MAX_PRECOMPUTED_FACTOR_BYTES, catalog_query_memory_budget


@dataclass(frozen=True, slots=True)
class FactorPrecomputeResult:
    series: Any | None = None
    replay: Mapping[str, Any] | None = None
    rows: int = 0
    bytes: int = 0
    passes: int = 0


def precompute_factor_series(
    *,
    factor_mode: str,
    build_engine: Callable[[], tuple[Any, Any]],
    spec: Mapping[str, Any],
    products: Sequence[Any],
    signal_bar_types: Sequence[Any],
    session_calendar: Any,
    bar_subscription_params_json: str,
    bar_input_streams_json: str,
    opened: Mapping[Any, Any],
    replay_rows: Sequence[Any],
    input_cap: int,
    max_rows: int,
    query_memory_limit_bytes: int | None,
    input_transport: str,
    batch_minutes: int,
    max_batch_bars: int,
    additional_catalogs: Sequence[Any],
    check_cancelled: Callable[[], None] | None = None,
) -> FactorPrecomputeResult:
    """Compute one bounded Alpha Rust factor series for precomputed mode.

    Physical contract Bars are included only when a continuous-adjustment
    operator needs Nautilus to synthesize adjusted signal Bars. Otherwise the
    pass reads signal catalogs alone; execution catalogs are reserved for the
    later trading replay.
    """
    if factor_mode != "precomputed":
        return FactorPrecomputeResult()

    from nautilus_trader import _libnautilus as native

    pre_engine, _pre_venue = build_engine()
    try:
        needs_physical_bars = bool(spec.get("adjustment_operators"))
        precompute_rows = replay_rows if needs_physical_bars else tuple(opened.values())
        precompute_bar_cap = input_cap if needs_physical_bars else max_rows
        memory_limit_bytes = (
            catalog_query_memory_budget(len(precompute_rows))
            if query_memory_limit_bytes is None
            else query_memory_limit_bytes
        )
        runtime = native.attach_factor_precompute(
            engine=pre_engine,
            plan_json=json.dumps(spec),
            products=list(map(str, products)),
            bar_types=signal_bar_types,
            calendar_json=json.dumps(
                [(item.start_ns, item.end_ns) for item in session_calendar.sessions]
                if session_calendar else []
            ),
            max_rows=max_rows,
            max_bytes=MAX_PRECOMPUTED_FACTOR_BYTES,
            bar_subscription_params_json=bar_subscription_params_json,
            bar_input_streams_json=bar_input_streams_json,
        )
        replay = replay_catalog_batches(
            pre_engine,
            precompute_rows,
            max_input_bars=precompute_bar_cap,
            batch_minutes=batch_minutes,
            query_memory_limit_bytes=memory_limit_bytes,
            input_transport=input_transport,
            max_batch_bars=max_batch_bars,
            additional_catalogs=additional_catalogs,
            check_cancelled=check_cancelled,
        )
        if check_cancelled is not None:
            check_cancelled()
        runtime.ensure_success()
        series = runtime.take_precomputed_series()
        return FactorPrecomputeResult(
            series=series,
            replay=replay,
            rows=series.rows,
            bytes=series.bytes,
            passes=1,
        )
    finally:
        pre_engine.dispose()
