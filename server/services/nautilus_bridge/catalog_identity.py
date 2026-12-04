"""Verify staged catalog receipts against their frozen Bundle identities."""

import json
from pathlib import Path

from traderesearch_data.nautilus import CatalogMemberRef, SignalCatalogRef


def catalog_receipt_identity(ref: CatalogMemberRef | SignalCatalogRef) -> dict[str, object]:
    identity = {"bundle_id": ref.bundle_id, "member_id": ref.member_id, "bar_type": ref.bar_type}
    if ref.source_revision is not None:
        identity["source_sha256"] = ref.source_revision
    identity.update({
        field: value for field in (
            "bundle_version", "bundle_fingerprint", "source_manager_id",
            "source_node_id", "source_installation_ref",
        ) if (value := getattr(ref, field))
    })
    if isinstance(ref, SignalCatalogRef):
        identity.update({
            "signal_product_ref": ref.product_ref,
            "series_ref": ref.series_ref,
            "instrument_id": ref.instrument_id,
            "price_basis": ref.price_basis,
        })
        if ref.source_installation_ref:
            identity["source_product_ref"] = ref.source_product_ref
    else:
        identity["contract_uid"] = ref.contract_uid
    return identity


def verify_catalog_receipt_identity(receipt: dict, ref: CatalogMemberRef | SignalCatalogRef) -> None:
    for field, expected in catalog_receipt_identity(ref).items():
        if receipt.get(field) != expected:
            raise ValueError(f"catalog receipt {field} differs from its frozen source reference")


def read_signal_catalog_receipt(ref: SignalCatalogRef) -> dict:
    folder = Path(ref.catalog_dir).resolve(strict=True)
    receipt = json.loads(
        (folder / "factor_tester_signal_catalog_receipt.json").read_text(encoding="utf-8")
    )
    verify_catalog_receipt_identity(receipt, ref)
    if (receipt.get("schema_version", 1) >= 2
            and receipt.get("adjustment_policy") != ref.adjustment_policy.manifest()):
        raise ValueError("signal adjustment policy differs from its typed catalog reference")
    return receipt
