"""Raw physical-contract signal projections; no continuous product is created."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from .contract_files import catalog_minute_contract_path, classifier_contract_uid


def physical_signal_selection(path: str) -> dict[str, str] | None:
    uid = classifier_contract_uid(path)
    if uid is None:
        if "/" in path or "|" not in path:
            return None
        catalog_minute_contract_path(path)  # Strict source-owned identity validation.
        uid = path
    source = catalog_minute_contract_path(uid).resolve(strict=True)
    return {
        "source_product_ref": path, "series_ref": path,
        "backing_product_name": uid, "price_basis": "raw",
        "source_path": str(source), "physical_contract_uid": uid,
    }


def iter_physical_signal_groups(selections, *, start_ns: int, end_ns: int):
    """Read bounded physical rows and retain their exact source clocks and IDs."""
    from server.services.nautilus_bridge.market_data import iter_minute_bars

    first = selections[0]
    uid = first["physical_contract_uid"]
    source = Path(first["source_path"]).resolve(strict=True)
    if any(item.get("physical_contract_uid") != uid
           or item.get("price_basis") != "raw"
           or Path(item["source_path"]).resolve(strict=True) != source
           for item in selections):
        raise ValueError("physical signal scan must share one exact raw contract")
    for bar in iter_minute_bars(source, start_ns=start_ns, end_ns=end_ns, expected_contract_uid=uid):
        if bar.contract_uid != uid:
            raise ValueError("physical signal row differs from its selected contract UID")
        yield tuple(replace(bar, signal_product_ref=item["series_ref"]) for item in selections)
