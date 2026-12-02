"""Freeze non-Bar source identity and audit source clocks before Alpha ingestion.

Readers are trusted installed objects supplied by the installation registry, never
module names or filesystem paths from a Job request. No fund/Bar/trading semantics
are inferred here.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
import hashlib
import json
from typing import Any, Protocol

from traderesearch_data.bundles import BundleManifest, bundle_content_fingerprint
from traderesearch_data.execution import BundleInstallation


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def aware(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('research clocks require explicit UTC offsets')
    return result


class SnapshotReader(Protocol):
    def read(self, member_id: str, **kwargs: Any) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class ResearchColumn:
    installation: BundleInstallation
    member_id: str
    column_key: str
    snapshot_id: str
    content_revision: str
    products: tuple[str, ...]
    mode: str
    as_of: str | None = None
    start: str | None = None
    end: str | None = None

    def __post_init__(self):
        if not all(isinstance(value, str) and value for value in
                   (self.member_id, self.column_key, self.snapshot_id, self.content_revision)):
            raise ValueError('nonempty frozen source column identity required')
        if not isinstance(self.products, tuple) or not self.products or len(set(self.products)) != len(self.products) or any(
                not isinstance(value, str) or not value for value in self.products):
            raise ValueError('unique explicit product scope required')
        for day in (self.start, self.end):
            if day is not None and (not isinstance(day, str) or date.fromisoformat(day).isoformat() != day):
                raise ValueError('research interval requires civil dates')
        if self.start and self.end and self.start > self.end:
            raise ValueError('research interval must be ordered')
        if self.mode not in {'observed_retrospective', 'point_in_time', 'observed_after_capture'}:
            raise ValueError('explicit research availability mode required')
        if self.mode != 'observed_retrospective':
            if not self.as_of:
                raise ValueError('actual decision timestamp required')
            aware(self.as_of)

    def manifest(self) -> dict[str, Any]:
        return {'schema_version': 1, **asdict(self)}

    @classmethod
    def from_manifest(cls, value):
        item = dict(value)
        if item.pop('schema_version', None) != 1:
            raise ValueError('unsupported research column binding')
        item['installation'] = BundleInstallation(**item['installation'])
        item['products'] = tuple(item['products'])
        return cls(**item)

    @property
    def name(self):
        return self.column_key

    @property
    def value(self):
        return self.column_key

    @property
    def ref(self) -> str:
        return 'research-column:sha256:' + digest(self.manifest())


def read_column(bundle: BundleManifest, reader: SnapshotReader,
                selection: ResearchColumn, *, max_rows: int = 100_000) -> dict[str, Any]:
    """Validate the source contract and retain clocks/provenance, with no fill.

    max_rows bounds the accepted panel, not memory inside a plugin's read().
    Source plugins must additionally implement their own bounded I/O policy.
    """
    installation = selection.installation
    if (installation.bundle_id, installation.bundle_version, installation.bundle_fingerprint) != (
            bundle.bundle_id, bundle.version, bundle_content_fingerprint(bundle)):
        raise ValueError('installed Bundle identity changed')
    member = next((m for m in bundle.members if m.id == selection.member_id), None)
    if member is None:
        raise ValueError('unknown Bundle member')
    column = next((c for c in member.data_columns if c.key == selection.column_key), None)
    if column is None or column.source_column is None:
        raise ValueError('source must declare this typed column')
    bound = {p.product_ref for p in bundle.product_bindings if p.member_id == member.id}
    if not set(selection.products) <= bound:
        raise ValueError('product is not bound to the selected member')
    window = {key: value for key in ('start', 'end') if (value := getattr(selection, key)) is not None}
    response = reader.read(member.id, mode=selection.mode, as_of=selection.as_of, **window)
    rows, receipt = response['rows'], response['read_receipt']
    if not isinstance(rows, list) or len(rows) > max_rows:
        raise ValueError('research input row budget exceeded')
    if (receipt.get('member_id'), receipt.get('mode'), receipt.get('snapshot_id'),
        receipt.get('content_revision'), receipt.get('as_of')) != (
            member.id, selection.mode, selection.snapshot_id, selection.content_revision, selection.as_of):
        raise ValueError('source receipt does not match frozen selection')
    if receipt.get('normalized_rows_sha256') != digest(rows) or receipt.get('rows') != len(rows):
        raise ValueError('source row checksum/count mismatch')
    decision = aware(selection.as_of) if selection.as_of else None
    seen, accepted = set(), []
    for row in rows:
        product = row.get('product_ref')
        if product not in selection.products:
            continue
        day = row.get('economic_date')
        # Dates are source economic labels, not inferred publication timestamps.
        if not isinstance(day, str) or len(day) != 10:
            raise ValueError('explicit economic date required')
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError('invalid economic date')
        if (selection.start and day < selection.start) or (selection.end and day > selection.end):
            raise ValueError('source returned a row outside the frozen interval')
        if (product, day) in seen:
            raise ValueError('ambiguous product/date revision in frozen input')
        seen.add((product, day))
        if not row.get('source_ref') or column.source_column not in row:
            raise ValueError('source provenance or declared column missing')
        if selection.mode == 'point_in_time':
            published, available = row.get('published_at'), row.get('available_at')
            if not published or not available or not aware(published) <= aware(available) < decision:
                raise ValueError('source returned a row without historical availability proof')
        elif selection.mode == 'observed_after_capture':
            observed = row.get('captured_at') or receipt.get('snapshot_observation_proof_at')
            if not observed or not aware(observed) < decision:
                raise ValueError('source returned a row before capture proof')
        accepted.append(dict(row))
    return {'rows': accepted, 'source_receipt': receipt, 'binding': selection.manifest(),
            'column_ref': selection.ref, 'source_column': column.source_column,
            'selected_rows_sha256': digest(accepted),
            'historical_availability_claimed': selection.mode == 'point_in_time'}
