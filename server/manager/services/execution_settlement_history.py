"""Derive the same Alpha history bound for settlement planning and replay."""

from server.jobs.planning.nautilus_strategy_families import freeze_run_strategy_families
from server.services.factor_registry import transient_factor_source_scope
from server.services.nautilus_bridge.catalog_plan import catalog_staging_requests, signal_products_for_staging
from server.services.nautilus_bridge.replay.consumers import resolve_strategy_consumers
from server.services.nautilus_bridge.replay.family_policy import _family_factor_expressions
from server.services.nautilus_bridge.warmup import derive_catalog_history_requirement, freeze_warmup_settings
from tools.data.types.time_freq import DataFreq


def settlement_history_requirement(prepared, *, settings, owner):
    """Compute source history units from the normal frozen strategy consumers."""
    if freeze_warmup_settings(settings.get("factor_warmup")).mode != "auto":
        return None
    run_spec = prepared["run_spec"]
    shared = run_spec["configuration"]["shared"]
    frequencies = {
        row["runtime_adapter"]["frequency"]
        for row in prepared["execution_binding"]["inputs"]
    }
    if len(frequencies) != 1:
        raise ValueError("automatic settlement planning requires one frozen Bar frequency")
    frequency, = frequencies
    local_sources = {
        row["factor_id"]: row["source_code"]
        for row in prepared.get("transient_sources") or ()
    }
    portable_sources = {
        row["canonical_family_ref"]: row
        for row in prepared.get("portable_factor_sources") or ()
    }
    with transient_factor_source_scope(
        owner=owner, overrides=local_sources, portable_overrides=portable_sources,
    ):
        consumers = resolve_strategy_consumers(
            freeze_run_strategy_families(run_spec, shared), shared=shared, owner=owner,
        )
        return derive_catalog_history_requirement(
            _family_factor_expressions(consumers), source_freq=DataFreq(frequency),
            products=signal_products_for_staging(catalog_staging_requests(run_spec)),
            factor_mode=settings.get("factor_mode", "precomputed"),
        )
