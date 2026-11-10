"""Test helpers for the shared native strategy replay API."""

from server.services.nautilus_bridge.replay.strategy import (
    run_strategy_families_replay,
)


def run_strategy_family_replay(
    *, inputs, factor_bindings, factor_refs, family, output_dir,
    max_bars=8, max_total_bars=None, execution_plan=None,
    session_calendar=None, batch_minutes=20, trace_path=None,
    inspect_outputs=False, execution_inputs=None, execution_routes=(),
    factor_mode=None, signal_schedule=None, term_curve_events=(),
    term_curve_catalogs=(), adjustment_ratio_overrides=None,
    adjustment_input_metrics=None, query_memory_limit_bytes=None,
    max_batch_bars=250_000,
):
    """Adapt one test family to the canonical multi-strategy runner."""
    strategy_id = (
        str(execution_plan.strategy_venue_bindings[0]["strategy_id"])
        if execution_plan is not None else "FactorFamily-000"
    )
    result = run_strategy_families_replay(
        inputs=inputs,
        strategies=[{
            "strategy_id": strategy_id,
            "factor_bindings": factor_bindings,
            "factor_refs": factor_refs,
            "family": family,
        }],
        output_dir=output_dir,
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
        term_curve_events=term_curve_events,
        term_curve_catalogs=term_curve_catalogs,
        adjustment_ratio_overrides=adjustment_ratio_overrides,
        adjustment_input_metrics=adjustment_input_metrics,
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
