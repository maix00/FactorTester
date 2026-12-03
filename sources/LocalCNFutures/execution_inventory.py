"""Explicit, footer-only admission of this source's physical MIN1 contracts.

Never called by discovery, heartbeat or a product-list request. Coverage bounds
are preliminary metadata, not a claim of gap-free prices or trading-rule readiness.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
import hashlib
import os
from pathlib import Path
import re

from traderesearch_data.bundles import BundleManifest, ProductBinding, bundle_content_fingerprint
from traderesearch_data.execution import BarOffer, BundleInstallation
from .contract_files import resolve_contract_parquet_path
from .nautilus_adapter import CONTRACT_MIN1

MAX_BINDINGS = 64
MAX_FOOTER_BYTES = 8 * 1024 * 1024
MAX_ROW_GROUPS = 1024
_UID = re.compile(r"^[A-Z0-9]+\|F\|[A-Z0-9]+\|[A-Z0-9]+$")


class _Rejected(ValueError):
    pass


def _metadata(stream):
    import pyarrow.parquet as pq
    return pq.ParquetFile(stream, thrift_string_size_limit=65536,
                          thrift_container_size_limit=10000).metadata


def _snapshot(stream):
    stat = os.fstat(stream.fileno())
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _inspect(path, *, remaining, max_row_groups, contract_uid):
    with path.open('rb') as stream:
        before = _snapshot(stream)
        if before[2] < 12 or stream.read(4) != b'PAR1':
            raise _Rejected('invalid_parquet')
        stream.seek(-8, os.SEEK_END)
        tail = stream.read(8)
        size = int.from_bytes(tail[:4], 'little')
        if tail[4:] != b'PAR1' or not 0 < size <= before[2] - 12:
            raise _Rejected('invalid_parquet')
        if size > remaining:
            return None, size, 'footer_budget_exceeded'
        stream.seek(-8 - size, os.SEEK_END)
        digest = hashlib.sha256(stream.read(size)).hexdigest()
        stream.seek(0)
        try:
            metadata = _metadata(stream)
        except (OSError, ValueError, TypeError):
            return None, size, 'invalid_or_unreadable_metadata'
        if metadata.num_row_groups > max_row_groups:
            return None, size, 'row_group_budget_exceeded'
        columns = metadata.schema.names
        required = {key for key, _ in CONTRACT_MIN1.required_data_columns} | {
            key for key, _ in CONTRACT_MIN1.required_time_columns}
        if len(columns) != len(set(columns)) or not required.issubset(columns):
            return None, size, 'missing_or_duplicate_columns'
        from .minute_compat import schema_layout
        try:profile=schema_layout(path,contract_uid=contract_uid,columns=columns)['profile']
        except ValueError:return None,size,'invalid_source_identity_schema'
        timestamp_index = columns.index('trade_timestamp')
        if metadata.schema.column(timestamp_index).physical_type != 'INT64':
            return None, size, 'invalid_timestamp_type'
        bounds = []
        for index in range(metadata.num_row_groups):
            group = metadata.row_group(index)
            if not group.num_rows:
                continue
            stats = group.column(timestamp_index).statistics
            if (stats is None or not stats.has_min_max or stats.null_count != 0
                    or type(stats.min) is not int or type(stats.max) is not int
                    or not 0 <= stats.min <= stats.max):
                return None, size, 'unknown_timestamp_bounds'
            # The source declares ms. Reject seconds/ns/wall-clock statistics;
            # do not repair their units or timezone by guessing.
            if not 946684800000 <= stats.min <= stats.max <= 7258118400000:
                return None, size, 'timestamp_outside_declared_ms_range'
            bounds.append((stats.min * 1_000_000, stats.max * 1_000_000))
        if not bounds or metadata.num_rows <= 0:
            return None, size, 'empty_contract'
        current = path.stat()
        if (_snapshot(stream) != before
                or (current.st_dev, current.st_ino) != before[:2]):
            return None, size, 'source_changed_during_probe'
        return {'identity_profile':profile,'row_identity_validation':'required_at_read','rows': metadata.num_rows, 'row_groups': metadata.num_row_groups,
                'file_bytes': before[2], 'footer_sha256': digest,
                'coverage_start_ns': min(x[0] for x in bounds),
                'coverage_end_ns': max(x[1] for x in bounds)}, size, None


def inventory_contract_bars(*, bundle: BundleManifest, installation: BundleInstallation,
                            bindings: tuple[ProductBinding, ...], data_root: Path,
                            max_footer_bytes: int = MAX_FOOTER_BYTES,
                            max_row_groups: int = MAX_ROW_GROUPS) -> dict:
    """Return reviewed mappings/candidate offers; never update a descriptor.

    Bindings must come from the operator's exact product selection. No product
    naming inference, enumeration, permissions, network, data batches or writes.
    """
    if (type(max_footer_bytes) is not int or not 1 <= max_footer_bytes <= MAX_FOOTER_BYTES
            or type(max_row_groups) is not int or not 1 <= max_row_groups <= MAX_ROW_GROUPS):
        raise ValueError('invalid inventory resource budget')
    if not isinstance(bindings, tuple) or not 1 <= len(bindings) <= MAX_BINDINGS:
        raise ValueError('inventory requires 1..64 explicit product bindings')
    if (installation.bundle_id != bundle.bundle_id or installation.bundle_version != bundle.version
            or installation.bundle_fingerprint != bundle_content_fingerprint(bundle)):
        raise ValueError('installation differs from the installed Bundle manifest')
    member = next((item for item in bundle.members if item.id == CONTRACT_MIN1.member_key), None)
    if member is None or member.frequency != 'MIN1' or member.kind != 'market_data':
        raise ValueError('installed Bundle does not declare the contract MIN1 member')
    if any(not isinstance(item, ProductBinding) or item.member_id != member.id
           or not item.product_ref.strip() or not _UID.fullmatch(item.source_product_ref)
           for item in bindings):
        raise ValueError('invalid or unsupported explicit contract binding')
    if (len({item.product_ref for item in bindings}) != len(bindings)
            or len({item.source_product_ref for item in bindings}) != len(bindings)):
        raise ValueError('duplicate or ambiguous product binding')
    root = Path(data_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError('contract data root must be a directory')
    records, offers = [], []
    consumed = 0
    runtime = {key: getattr(CONTRACT_MIN1, key) for key in (
        'member_key', 'adapter_id', 'frequency', 'instrument_scope', 'clock_policy')}
    for binding in bindings:
        record = {**asdict(binding), 'state': 'needs_repair'}
        path = resolve_contract_parquet_path(root, binding.source_product_ref)
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(root) or not resolved.is_file():
                raise _Rejected('path_outside_source_root')
            info, size, reason = _inspect(resolved, remaining=max_footer_bytes-consumed,
                                          max_row_groups=max_row_groups,contract_uid=binding.source_product_ref)
            # Charge every examined footer, including rejected metadata. Once
            # exhausted, later objects receive explicit budget errors.
            consumed = min(max_footer_bytes, consumed + size)
            if reason:
                raise _Rejected(reason)
            offer = BarOffer(installation, member.id, binding.product_ref,
                '1-MINUTE-LAST-EXTERNAL', 'raw', CONTRACT_MIN1.bar_time_semantics,
                tuple(sorted(value.lower() for _, value in CONTRACT_MIN1.required_data_columns)),
                info['coverage_start_ns'], info['coverage_end_ns'], True)
            offers.append(asdict(offer))
            record.update(state='candidate', source_ref=offer.source_ref, **info)
        except FileNotFoundError:
            record.update(state='missing', reason='source_file_missing')
        except _Rejected as error:
            record['reason'] = str(error)
        except (OSError, ValueError, TypeError):
            record['reason'] = 'invalid_or_unreadable_metadata'
        records.append(record)
    return {'schema_version': 1, 'dry_run': True, 'applied': False,
            'installation': asdict(installation), 'records': records,
            'counts': dict(Counter(item['state'] for item in records)),
            'footer_bytes': consumed, 'max_footer_bytes': max_footer_bytes,
            'max_row_groups': max_row_groups, 'offers': offers,
            'runtime_adapters': {installation.source_ref(member.id): runtime} if offers else {},
            'coverage_validation': 'footer_bounds_only', 'trading_rules_validated': False}
