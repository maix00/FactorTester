"""Test helpers for the shared native strategy replay API."""

from server.services.nautilus_bridge.replay.strategy import (
    run_strategy_families_replay,
)


def sizing_execution_plan(
    capital,
    strategy_ids,
    *,
    factor_mode="incremental",
    oms_type="HEDGING",
    data_source_ref="local:T-TL-sizing-fixture",
    source_version="sha256:" + "1" * 64,
    start_utc="2024-01-01T00:00:00Z",
    end_utc="2025-01-01T00:00:00Z",
    venue_native_config=None,
):
    """Freeze the minimal venue/account contract needed for native orders."""
    from server.services.nautilus_bridge.config import (
        compile_frozen_execution_plan,
        freeze_instrument_execution_policy,
    )

    amount = str(capital)
    return compile_frozen_execution_plan(
        {
            "factor_mode": factor_mode,
            # Small local catalogs exercise the adapter contract only; formal
            # Runs still require the Alpha-derived history window.
            "factor_warmup": {"mode": "disabled", "diagnostic_only": True},
            "data_source_ref": data_source_ref,
            "source_version": source_version,
            "product_scope_refs": ["product-group:all"],
            "instrument_execution_policy": freeze_instrument_execution_policy(
                preset="basic",
            ).manifest(),
            "start_utc": start_utc,
            "end_utc": end_utc,
            "bar_end_timestamps": True,
            "execution_price_basis": "open",
            "execution_timing": "next_bar_open",
            "initial_capital_major": amount,
            "base_currency": "CNY",
            "account_model": "one_account_per_venue",
            "execution_model": "one_backtest_engine_per_run",
            "shared_market_data": True,
            "venues": [{
                "name": "CFFEX", "account_type": "MARGIN", "oms_type": oms_type,
                "starting_balances": [f"{amount} CNY"], "base_currency": "CNY",
                "native_config": {"fee_model": {"type": "zero"}, **(venue_native_config or {})},
            }],
            "strategy_venue_bindings": [
                {
                    "strategy_id": identity, "venue_ids": ["CFFEX"],
                    "product_scope_refs": ["product-group:all"],
                }
                for identity in strategy_ids
            ],
        },
        feed_kind="bar",
        adapter_capabilities=frozenset({"native_bar_open_market_orders"}),
    )


def run_strategy_family_replay(
    *, inputs, factor_bindings, factor_refs, family, output_dir,
    max_bars=8, max_total_bars=None, execution_plan=None,
    session_calendar=None, batch_minutes=20, trace_path=None,
    inspect_outputs=False, execution_inputs=None, execution_routes=(),
    factor_mode=None, signal_schedule=None,
    term_curve_catalogs=(), adjustment_ratio_overrides=None,
    adjustment_input_metrics=None, query_memory_limit_bytes=None,
    historical_margin_schedules=None,
    max_batch_bars=250_000, report_outputs=frozenset({"backtest_fills"}),
):
    """Adapt one test family to the canonical multi-strategy runner."""
    if execution_plan is None:
        execution_plan = sizing_execution_plan(
            1_000_000, ("FactorFamily-000",), factor_mode=factor_mode or "incremental",
        )
    strategy_id = str(execution_plan.strategy_venue_bindings[0]["strategy_id"])
    result = run_strategy_families_replay(
        inputs=inputs,
        strategies=[{
            "strategy_id": strategy_id,
            "factor_bindings": factor_bindings,
            "factor_refs": factor_refs,
            "family": family,
        }],
        output_dir=output_dir,
        report_outputs=report_outputs,
        max_bars=max_bars,
        max_total_bars=max_total_bars,
        execution_plan=execution_plan,
        session_calendar=session_calendar,
        batch_minutes=batch_minutes,
        trace_path=trace_path,
        inspect_outputs=inspect_outputs,
        execution_inputs=execution_inputs,
        execution_routes=execution_routes,
        factor_mode=factor_mode,
        signal_schedule=signal_schedule,
        term_curve_catalogs=term_curve_catalogs,
        adjustment_ratio_overrides=adjustment_ratio_overrides,
        adjustment_input_metrics=adjustment_input_metrics,
        historical_margin_schedules=historical_margin_schedules,
        query_memory_limit_bytes=query_memory_limit_bytes,
        max_batch_bars=max_batch_bars,
    )
    slots = result["strategy_output_slots"][strategy_id]
    return {
        **result,
        "factor_roles": sorted(factor_bindings),
        "publications": {role: result["slices"] for role in factor_bindings},
        "factor_refs": dict(factor_refs),
        "factor_output_slots": slots,
    }
