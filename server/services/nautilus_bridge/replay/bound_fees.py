"""Resolve content-addressed fees from the exact traded physical source."""

from ..catalog_fees import freeze_fees_from_bound_catalogs
from ..historical_fees import (
    fee_schedules_for_venues, historical_fee_schedule_refs, native_fee_schedule_payload,
)


def complete_bound_fee_schedules(venues, by_strategy, catalogs, *, supplied, binding):
    fee_refs = historical_fee_schedule_refs(venues)
    missing = fee_refs.keys() - supplied.keys()
    traded = {
        str(instrument.id): str(instrument.id.venue)
        for instruments in by_strategy.values() for instrument in instruments
        if str(instrument.id.venue) in missing
    }
    # Deduplicate references to the same exact catalog. Distinct installations
    # may share Bar bytes while their histories differ; keep both for validation.
    receipts = {
        folder: receipt for folder, _catalog, receipt, instrument in catalogs
        if str(instrument.id) in traded
    }
    schedules = freeze_fees_from_bound_catalogs(receipts.values(), binding=binding)
    if set(schedules) != traded.keys():
        raise ValueError("bound fee catalogs do not cover the physical execution instruments")
    payload = {venue: native_fee_schedule_payload(rows) for venue, rows in supplied.items()}
    for venue in missing:
        payload[venue] = native_fee_schedule_payload({
            instrument: schedule for instrument, schedule in schedules.items()
            if traded[instrument] == venue
        })
    return fee_schedules_for_venues(venues, payload)
