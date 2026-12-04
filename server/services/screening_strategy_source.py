"""Read-only explicit local provider binding; no mutable latest or client path."""

from copy import deepcopy
from datetime import datetime
import hashlib, json, os, re, zipfile
from pathlib import Path

# Installed adapter implementation v1. Only these audited source-owned bytes execute.
SOURCE_CODE = {
    "src/core/selection/pools.py": "40d0a37c24eb39eb789b897e9c080f0ad4b7a1be2b9c9af5c2239d16d7440cdc",
    "src/core/selection/contracts.py": "032c228f2692c2ccf55935da12df5a7e57557e31886d06a810b18050ed147435",
    "src/fund_selection/screening/pool_runtime.py": "9bd0063fa84d5755fb98d06e3af7d54e524ab711fe5d5bca68d4208e555046d6",
    "src/scrape/fund_data/bundle/adapter.py": "14f3597d6e19f12d839778f8ea492cf1a1f764a31aa73b5ba9da3707e20ee9b2",
}


def digest(v):
    return hashlib.sha256(
        json.dumps(
            v,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def file_hash(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify_modules(modules):
    if set(modules) != set(SOURCE_CODE):
        raise ValueError("unexpected source module set")
    for name, code in modules.items():
        if hashlib.sha256(code.encode()).hexdigest() != SOURCE_CODE[name]:
            raise ValueError("uninstalled source implementation: " + name)


def freeze_source(ref, decision_at, owner):
    if not owner or os.environ.get("TR_SCREENING_PROVIDER_OWNER") != owner:
        raise PermissionError("screening source is not installed for this owner")
    match = re.fullmatch(r"fund-product:([a-f0-9]{20})", ref)
    if not match:
        raise ValueError("explicit immutable fund-product:<version> required")
    clock = datetime.fromisoformat(decision_at)
    if clock.tzinfo is None:
        raise ValueError("aware decision_at required")
    # Operator-installed binding, never read a root/path from the submitted configuration.
    root_text = os.environ.get("TR_SCREENING_PROVIDER_ROOT", "")
    if not root_text:
        raise ValueError("screening provider installation unavailable on this node")
    root = Path(root_text).resolve()
    base = root / "out/research/fund_product/versions"
    folder = (base / match[1]).resolve()
    if not folder.is_relative_to(base.resolve()):
        raise ValueError("source outside installed provider")
    receipt = json.loads((folder / "receipt.json").read_bytes())
    for name in [
        "monitor.json",
        "events.json",
        "implementation.zip",
        "pools.json",
        "audit.json",
    ]:
        path = (folder / name).resolve()
        if not path.is_relative_to(folder) or file_hash(path) != receipt["files"][name]:
            raise ValueError("source hash mismatch: " + name)
    original = json.loads((folder / "monitor.json").read_bytes())
    events = json.loads((folder / "events.json").read_bytes())["events"]
    pools = json.loads((folder / "pools.json").read_bytes())
    # This is an observed retrospective source snapshot, not historical point-in-time qualification.
    captured = datetime.fromisoformat(receipt["content"]["decision_at"])
    if captured >= clock:
        raise ValueError(
            "snapshot observation must precede decision; no historical PIT inference"
        )
    keys = [
        "product_ref",
        "code",
        "category",
        "current_comparable",
        "comparison_scope",
        "window_start",
        "as_of",
        "benchmark",
        "benchmark_role",
        "relative_performance_unit",
        "metrics",
        "relative_performance",
        "candidate_evidence_ref",
        "name",
        "category_name",
        "portfolio_ref",
        "portfolio_proxy_ref",
        "identity_scope",
        "parent_deduplication_certified",
        "entry_eligibility",
        "holding_eligibility",
        "source_capture_dates",
        "data_gaps",
        "risk_flags",
        "evidence_grade",
        "factor_definition",
    ]
    rows = [{k: deepcopy(r[k]) for k in keys} for r in original["rows"]]
    modules = {}
    with zipfile.ZipFile(folder / "implementation.zip") as archive:
        for name in SOURCE_CODE:
            modules[name] = (
                archive.read(name)
                if name in archive.namelist()
                else (root / name).read_bytes()
            ).decode()
    verify_modules(modules)
    audit = json.loads((folder / "audit.json").read_bytes())
    bundle_path = Path(audit["source_snapshot"]).resolve()
    if not bundle_path.is_relative_to(
        (root / "out/research/fund_provider/snapshots").resolve()
    ):
        raise ValueError("Bundle outside installed provider")
    bundle_receipt = json.loads((bundle_path / "snapshot_receipt.json").read_bytes())
    for name in ["bundle.json", "field_semantics.json"]:
        if file_hash(bundle_path / name) != bundle_receipt["files"][name]:
            raise ValueError("source Bundle metadata changed")
    bundle = dict(
        snapshot_id=bundle_receipt["snapshot_id"],
        receipt_sha256=file_hash(bundle_path / "snapshot_receipt.json"),
        manifest=json.loads((bundle_path / "bundle.json").read_bytes()),
        field_semantics_sha256=file_hash(bundle_path / "field_semantics.json"),
    )
    return dict(
        contract="screening-source-input.v1",
        provider_bundle=bundle,
        source_snapshot_ref=ref,
        source_receipt_sha256=file_hash(folder / "receipt.json"),
        source_files=receipt["files"],
        source_modules=modules,
        source_code_sha256=SOURCE_CODE,
        monitor=dict(
            rows=rows,
            candidate_version=original["candidate_version"],
            input_refs=original["input_refs"],
        ),
        source_observed_at=receipt["content"]["decision_at"],
        source_decision_at=pools["decision_at"],
        events=events,
        previous_states={},
        actual_holdings_supplied=False,
        event_coverage="supplied_verified_events_only; full coverage unknown",
        qualification_certified=False,
        predictive_acceptance=False,
    )
