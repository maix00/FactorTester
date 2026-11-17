"""Test fixture for comparing native Nautilus market and execution semantics."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from server.services.nautilus_bridge.replay.catalog_replay import (
    ReplayInput,
    _load_input,
    _rss_bytes,
    preflight_catalogs,
    replay_catalog_batches,
)
from server.services.nautilus_bridge.reports import export_backtest_reports
from server.services.nautilus_bridge.version import NAUTILUS_VERSION


@dataclass(frozen=True, slots=True)
class ReplayReceipt:
    schema_version: int
    engine: str
    mode: Literal["market_only", "synthetic_order_probe"]
    factor_claim: str
    input_receipts: tuple[str, ...]
    instrument_ids: tuple[str, ...]
    input_bars: int
    next_bar_open_orders: int
    first_event_ns: int
    last_event_ns: int
    position_cost_basis: str
    position_cost_basis_by_instrument: dict[str, str]
    batch_count: int
    max_batch_bars: int
    max_batch_events: int
    elapsed_ms: float
    process_peak_rss_bytes: int
    native_iterations: int
    native_orders: int
    native_positions: int
    native_settlements: int
    source_inputs: tuple[dict[str, str], ...]
    probe_fill_prices: tuple[str, ...]
    execution_assumptions: tuple[str, ...]
    reports: dict[str, object]


def run_small_catalog_replay(
    inputs: tuple[ReplayInput, ...], output_dir: Path, *,
    max_input_bars: int = 2_000, batch_minutes: int = 20,
    max_batch_bars: int = 250_000,
    max_replay_days: int = 2,
    input_transport: Literal["catalog", "shared"] = "catalog",
    synthetic_order_probe: bool = False,
    daily_settlement_instrument_ids: tuple[str, ...] = (),
    position_cost_basis: str = "WEIGHTED_AVERAGE",
    position_cost_basis_by_instrument: Mapping[str, str] | None = None,
    write_replay_receipt: bool = True,
    report_outputs: frozenset[str] = frozenset(),
) -> ReplayReceipt:
    """Exercise the native engine against a small frozen market fixture."""
    if not inputs or len(inputs) > 2 or not 1 <= max_input_bars <= 10_000:
        raise ValueError("probe requires one or two inputs and a small explicit bar cap")
    if not 1 <= batch_minutes <= 1_000:
        raise ValueError("invalid streaming batch interval")
    if Path(output_dir).exists():
        raise FileExistsError(output_dir)

    from nautilus_trader import __version__ as nt_version
    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig
    from nautilus_trader.execution import ExecutionEngineConfig
    from nautilus_trader.execution import DefaultFillModel
    from nautilus_trader.execution import MakerTakerFeeModel
    from nautilus_trader.model import (
        AccountType,
        Currency,
        InstrumentId,
        Money,
        OmsType,
        PositionCostBasis,
        TraderId,
        Venue,
    )

    if nt_version != NAUTILUS_VERSION:
        raise RuntimeError(f"NautilusTrader pin mismatch: {nt_version}")
    cost_basis = PositionCostBasis.from_str(position_cost_basis)
    opened = tuple(_load_input(item) for item in inputs)
    ids = tuple(row[2]["instrument_id"] for row in opened)
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate instrument")
    raw_basis_overrides = (
        {} if position_cost_basis_by_instrument is None
        else position_cost_basis_by_instrument
    )
    if not isinstance(raw_basis_overrides, Mapping):
        raise ValueError("position_cost_basis_by_instrument must be a mapping")
    unknown_basis_ids = set(raw_basis_overrides) - set(ids)
    if unknown_basis_ids:
        raise ValueError(
            "position-cost-basis exceptions are outside the frozen replay scope: "
            + ", ".join(sorted(map(str, unknown_basis_ids)))
        )
    basis_overrides = {
        instrument_id: PositionCostBasis.from_str(value)
        for instrument_id, value in raw_basis_overrides.items()
    }
    basis_overrides_for_receipt = {
        instrument_id: str(value).rsplit(".", 1)[-1]
        for instrument_id, value in raw_basis_overrides.items()
    }
    if isinstance(max_replay_days, bool) or not isinstance(max_replay_days, int) or max_replay_days <= 0:
        raise ValueError("max_replay_days must be a positive integer")
    preflight_catalogs(opened, max_input_bars=max_input_bars)
    first_ns = min(int(row[2]["first_event_ns"]) for row in opened)
    first_available_ns = min(int(row[2]["first_available_ns"]) for row in opened)
    last_ns = max(int(row[2]["last_event_ns"]) for row in opened)
    if last_ns - first_ns > max_replay_days * 86_400 * 1_000_000_000:
        raise ValueError(f"isolated replay window exceeds {max_replay_days} days")
    venue = Venue("CFFEX")
    started = time.perf_counter()
    engine = BacktestEngine(config=BacktestEngineConfig(
        trader_id=TraderId.from_str("FT-PROBE-001"),
        shutdown_on_error=True,
        exec_engine=ExecutionEngineConfig(
            position_cost_basis=cost_basis,
            position_cost_basis_by_instrument={
                InstrumentId.from_str(instrument_id): basis
                for instrument_id, basis in basis_overrides.items()
            },
        )))
    try:
        # Test-only account settings.  No fee/margin inference from prices.
        engine.add_venue(
            venue=venue, oms_type=OmsType.NETTING,
            account_type=AccountType.MARGIN, base_currency=Currency.from_str("CNY"),
            starting_balances=[Money.from_str("1000000 CNY")],
            fill_model=(DefaultFillModel(
                prob_fill_on_limit=1.0, prob_slippage=0.0,
            ) if synthetic_order_probe else None),
            fee_model=MakerTakerFeeModel(
                maker_rate=Decimal(0), taker_rate=Decimal(0)),
            liquidity_consumption=synthetic_order_probe,
        )
        for _, _, _, instrument in opened:
            engine.add_instrument(instrument)
        if synthetic_order_probe:
            from nautilus_trader.model import BarType, OrderSide, Quantity, TimeInForce
            from nautilus_trader.trading import Strategy

            class ProbeStrategy(Strategy):
                def __new__(cls, *args, **kwargs):
                    return super().__new__(cls)

                def __init__(self, instrument_id: str, bar_type: str):
                    super().__init__()
                    self.instrument_id = instrument_id
                    self.bar_type = BarType.from_str(bar_type)
                    self.seen = 0
                    self.submitted = 0
                    self.pending = False
                    self.expected_fill_prices: list[str] = []

                def on_start(self) -> None:
                    self.subscribe_bars(self.bar_type)

                def on_bar(self, bar) -> None:
                    if self.pending:
                        self.expected_fill_prices.append(str(bar.open))
                        self.pending = False
                    self.seen += 1
                    if self.seen not in (2, 5):
                        return
                    side = (
                        OrderSide.BUY if self.seen == 2 else OrderSide.SELL
                    )
                    order = self.order_factory.market(
                        instrument_id=bar.bar_type.instrument_id,
                        order_side=side,
                        quantity=Quantity.from_str("1"),
                        time_in_force=TimeInForce.AT_THE_OPEN,
                    )
                    self.submit_order(order)
                    self.submitted += 1
                    self.pending = True

            probe_strategy = ProbeStrategy(ids[0], opened[0][2]["bar_type"])
            engine.add_strategy(probe_strategy)
        else:
            probe_strategy = None

        replay = replay_catalog_batches(
            engine, opened, input_transport=input_transport, max_input_bars=max_input_bars,
            batch_minutes=batch_minutes, max_batch_bars=max_batch_bars,
            daily_settlement_instrument_ids=daily_settlement_instrument_ids,
        )
        processed, batches, largest_batch = (replay[key] for key in
                                             ("bars", "batch_count", "max_batch_bars"))
        largest_event_batch = largest_batch
        timeline_first_ns = first_available_ns
        next_bar_open_orders = probe_strategy.submitted if probe_strategy is not None else 0
        expected_probe_fill_prices = probe_strategy.expected_fill_prices if probe_strategy is not None else []
        result = engine.get_result()
        probe_fill_prices: tuple[str, ...] = ()
        if synthetic_order_probe:
            fills = engine.generate_order_fills_report()
            probe_fill_prices = tuple(str(value) for value in fills["avg_px"].tolist())
            expected_prices = tuple(expected_probe_fill_prices)
            if len(probe_fill_prices) != len(expected_prices):
                raise RuntimeError(
                    "next-Bar-open probe did not fill every submitted market order"
                )
            for actual, expected_price in zip(probe_fill_prices, expected_prices, strict=True):
                if Decimal(actual) != Decimal(expected_price):
                    raise RuntimeError(
                        f"next-open fill {actual} differs from opening quote {expected_price}"
                    )
        reports = {}
        if report_outputs:
            reports = export_backtest_reports(
                engine, Path(output_dir), output_requests=report_outputs,
            )
        receipt = ReplayReceipt(
            schema_version=3, engine=f"NautilusTrader {nt_version}",
            mode="synthetic_order_probe" if synthetic_order_probe else "market_only",
            factor_claim="none; no frozen FactorExpr/Job supplied",
            input_receipts=tuple(str(row[0] / "factor_tester_catalog_receipt.json")
                                 for row in opened),
            instrument_ids=ids, input_bars=processed,
            next_bar_open_orders=next_bar_open_orders,
            first_event_ns=timeline_first_ns, last_event_ns=last_ns,
            position_cost_basis=str(cost_basis).rsplit(".", 1)[-1],
            position_cost_basis_by_instrument=basis_overrides_for_receipt,
            batch_count=batches, max_batch_bars=largest_batch,
            max_batch_events=largest_event_batch,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
            process_peak_rss_bytes=_rss_bytes(),
            native_iterations=result.iterations,
            native_orders=result.total_orders,
            native_positions=result.total_positions,
            native_settlements=int(replay.get("settlements", 0)),
            source_inputs=tuple(replay.get("source_inputs", ())),
            probe_fill_prices=probe_fill_prices,
            execution_assumptions=(
                (
                    "Signal is formed in a completed Bar callback; the market order is submitted with AT_THE_OPEN.",
                    "NautilusTrader matches it on the next Bar's native open leg at that Bar.open.",
                    "The native Bar matching book and liquidity_consumption setting cap the open-leg volume shared by orders.",
                    "The timing probe pins Nautilus DefaultFillModel slippage to zero to verify the exact open price; production slippage must be frozen through a compatible FillModel policy.",
                    "This uses NautilusTrader's OHLC volume allocation at the open leg; it is not a configurable whole-Bar participation-rate cap.",
                ) if synthetic_order_probe else (
                    "No order execution requested; source bars are replayed directly without synthetic quotes.",
                )
            ),
            reports=reports,
        )
        if write_replay_receipt:
            if not report_outputs:
                Path(output_dir).mkdir(parents=True)
            (Path(output_dir) / "replay_receipt.json").write_text(
                json.dumps(asdict(receipt), ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                encoding="utf-8",
            )
        return receipt
    finally:
        engine.dispose()
