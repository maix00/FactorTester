"""Build Alpha batch-plan inputs from a TradeResearch evaluation context."""

from __future__ import annotations

from tools.factors.adapters.alpha.expression import EvaluateContext


def alpha_batch_plan_context(ctx: EvaluateContext, expressions=()):
    """Expose the host inputs through Alpha's small batch-context protocol."""
    from types import SimpleNamespace
    from tools.factors.adapters.alpha.inputs.batch import alpha_batch_inputs

    preloaded, timeline, term_curves, column_inputs = alpha_batch_inputs(ctx, expressions)
    return SimpleNamespace(
        products=tuple(ctx.products),
        freq=ctx.freq,
        source=ctx.source,
        execution_mode=ctx.execution_mode,
        preloaded=preloaded,
        column_inputs=column_inputs,
        cache=ctx.cache if ctx.cache is not None else {},
        categories=None,
        trading_days=(getattr(timeline, "trading_days", None) if timeline is not None else None),
        timeline=timeline,
        start_dt=ctx.start_dt,
        end_dt=ctx.end_dt,
        warmup_window=ctx.warmup_window,
        run_result=ctx.run_result,
        shared_cache_keys=ctx.shared_cache_keys,
        term_curves=term_curves,
        session_calendar=ctx.session_calendar,
        resolve_adjustment_rolls=ctx.resolve_adjustment_rolls,
    )
