"""Freeze local IC roll-source identities on the node that plans the attempt."""

from __future__ import annotations

from typing import Any


def freeze_ic_roll_sources(spec: dict[str, Any]) -> dict[str, Any]:
    from server.jobs.dispatch.research_runners import _typed_ic_execution_payload
    from server.modules.shared.run_spec_resolution.products import selection_from_request

    execution = _typed_ic_execution_payload(spec)
    if not (execution.get("product_path_selection") or execution.get("paths")
            or execution.get("selected_paths") or execution.get("product_path_selection_id")):
        return {}
    selection = selection_from_request(execution, page_uuid="")
    revisions = {}
    bindings = {}
    for product in selection.products:
        available = getattr(product, "list_available_freqs", None)
        if not callable(available):
            continue
        by_frequency = {}
        for frequency in available():
            view = getattr(product, frequency.name)
            source = view.get_current_source()
            revision = getattr(source, "adjustment_roll_revision", None)
            if not callable(revision):
                continue
            if source.key not in revisions:
                revisions[source.key] = revision()
            by_frequency[frequency.name] = source.key
        if by_frequency:
            bindings[product.name] = by_frequency
    return {"member_revisions": revisions, "product_members": bindings}
