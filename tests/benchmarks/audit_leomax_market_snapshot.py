"""Read-only bounded admission of existing LeoMax T/TL files; never publishes offers."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3

START = datetime(2024, 1, 1)
END = datetime(2026, 5, 28, 23, 59, 59)
ROLL_COLUMNS = {'PRODUCT', 'CONTRACT_UID', 'STARTDATE', 'ENDDATE', 'BACKWARD_FACTOR',
                'BACKWARD_BASE_DATE', 'END_CLOSE', 'PREV_CLOSE'}


def checked_path(root: Path, relative: str) -> Path:
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError('input escapes reviewed data root')
    return path


def footer(path: Path) -> tuple[object, dict]:
    import pyarrow.parquet as pq
    with path.open('rb') as stream:
        before = path.stat()
        stream.seek(-8, 2)
        tail = stream.read(8)
        length = int.from_bytes(tail[:4], 'little')
        if tail[4:] != b'PAR1' or not 0 < length <= min(8 * 1024**2, before.st_size - 12):
            raise ValueError('invalid or oversized Parquet footer')
        stream.seek(-8 - length, 2)
        digest = hashlib.sha256(stream.read(length)).hexdigest()
        stream.seek(0)
        reader = pq.ParquetFile(stream, thrift_string_size_limit=65536, thrift_container_size_limit=10000)
        metadata, schema = reader.metadata, reader.schema_arrow
        if metadata.num_row_groups > 1024:
            raise ValueError('too many Parquet row groups')
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('source changed during footer read')
        return schema, {'bytes': before.st_size, 'rows': metadata.num_rows,
                        'row_groups': metadata.num_row_groups, 'columns': schema.names,
                        'footer_sha256': digest, 'file_sha256': None,
                        'integrity_scope': 'footer only; full price bytes not frozen'}


def roll_contracts(path: Path):
    import pyarrow.parquet as pq
    schema, summary = footer(path)
    missing = ROLL_COLUMNS - set(schema.names)
    summary['missing_current_roll_columns'] = sorted(missing)
    if {'PRODUCT', 'CONTRACT_UID', 'STARTDATE', 'ENDDATE'} - set(schema.names):
        return {}, summary
    if summary["rows"] > 200000 or path.stat().st_size > 32 * 1024**2:
        raise ValueError('roll input exceeds 32 MiB read budget')
    table = pq.read_table(path, columns=['PRODUCT', 'CONTRACT_UID', 'STARTDATE', 'ENDDATE'],
                          filters=[('PRODUCT', 'in', ['T.CFE', 'TL.CFE'])], use_threads=False)
    if table.num_rows > 4096:
        raise ValueError('selected roll mapping exceeds row budget')
    records = {}
    for row in table.to_pylist():
        uid = row['CONTRACT_UID']
        if not re.fullmatch(r'CFFEX\|F\|(T|TL)\|[0-9]{4}', str(uid)):
            raise ValueError('selected roll map contains unexpected contract identity')
        begin, end = row['STARTDATE'], row['ENDDATE']
        if begin is None or end is None or begin > end:
            raise ValueError('invalid selected roll interval')
        begin_day = begin.date() if isinstance(begin, datetime) else begin
        end_day = end.date() if isinstance(end, datetime) else end
        if not isinstance(begin_day, date) or not isinstance(end_day, date):
            raise ValueError('roll dates must have declared date/timestamp types')
        if begin_day <= END.date() and end_day >= START.date():
            records.setdefault(uid, []).append({key: str(row[key]) for key in ('PRODUCT', 'STARTDATE', 'ENDDATE')})
    if len(records) > 64:
        raise ValueError('selected contract count exceeds source inventory budget')
    with path.open('rb') as stream:
        summary['file_sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
    summary['integrity_scope'] = 'roll mapping full-file SHA-256; other files footer-only'
    return records, summary


def metadata_summary(path: Path) -> dict:
    # No schema migration, accounts/source code reads, fallback or network lookup.
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as database:
        database.execute('PRAGMA query_only=ON')
        tables = ('local_cnfutures_products', 'src_contract_lifecycle', 'historical_field_values')
        result = {table: {'columns': [row[1] for row in database.execute('PRAGMA table_info("' + table + '")')]} for table in tables}
        if '_product_name' in result[tables[0]]['columns']:
            result[tables[0]]['selected_products'] = [row[0] for row in database.execute(
                'SELECT _product_name FROM local_cnfutures_products WHERE _product_name IN (?,?) ORDER BY 1', ('T.CFE', 'TL.CFE'))]
        required = {'exchange', 'product_code', 'contract_code', 'list_date', 'last_trading_date'}
        if required <= set(result[tables[1]]['columns']):
            result[tables[1]]['selected_lifecycle_count'] = database.execute(
                "SELECT count(*) FROM src_contract_lifecycle WHERE exchange='CFFEX' AND product_code IN ('T','TL')").fetchone()[0]
        return result


def audit(root: Path) -> dict:
    from sources.registry import installed_bundles
    from sources.LocalCNFutures.execution_inventory import inventory_contract_bars
    from traderesearch_data.bundles import ProductBinding, bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    root = Path(root).resolve(strict=True)
    roll, roll_summary = roll_contracts(checked_path(root, 'derived_artifacts/LocalCNFutures/roller_info.parquet'))
    bundle, = (b for b in installed_bundles() if b.bundle_id == 'Local')
    installation = BundleInstallation('leomax-isolated', 'leomax-isolated', 'readonly-acceptance',
                                      bundle.bundle_id, bundle.version, bundle_content_fingerprint(bundle), 'acceptance')
    bindings = tuple(ProductBinding('fixture-contract:' + uid, 'LocalCNFuturesContractMIN1', uid) for uid in sorted(roll))
    source = checked_path(root, 'sources/LocalCNFutures/main_mink/T.CFE.parquet').parent.parent
    physical_root = (source / 'data_mink_product').resolve(strict=True)
    if not physical_root.is_relative_to(root):
        raise ValueError('physical source directory escapes reviewed data root')
    inventory = inventory_contract_bars(bundle=bundle, installation=installation, bindings=bindings,
                                        data_root=physical_root) if bindings else {'records': [], 'counts': {}}
    signals = {}
    for symbol in ('T', 'TL'):
        _schema, info = footer(checked_path(root, f'sources/LocalCNFutures/main_mink/{symbol}.CFE.parquet'))
        signals[symbol] = info
    _schema, settlement = footer(checked_path(root, 'derived_artifacts/LocalCNFutures/term_structure-listed_contracts.parquet'))
    return {'schema_version': 1, 'dry_run': True, 'production_contacted': False,
            'data_modified_or_copied': False, 'registered': False,
            'installation': asdict(installation), 'roll': roll_summary, 'selected_roll_contracts': roll,
            'physical_inventory': inventory, 'signals': signals, 'settlement': settlement,
            'public_metadata': metadata_summary(checked_path(root, 'sqlite/unifieddata.sqlite')),
            'replay_ready': False, 'remaining_checks': ['full selected source hashes and stable snapshot',
                'selected lifecycle completeness', 'historical trading rules and settlement coverage',
                'causal adjustment inputs and gap-free selected range', 'isolated runtime binding and budget']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--receipt', required=True, type=Path)
    args = parser.parse_args()
    from tests.benchmarks.verify_execution_io import verify_runtime, cgroup_snapshot, verify_cgroup
    runtime = verify_runtime(json.loads(args.receipt.read_text()))
    before = cgroup_snapshot()
    verify_cgroup(before, before)
    result = audit(args.root)
    memory = verify_cgroup(before, cgroup_snapshot())
    print(json.dumps({'runtime': runtime, 'market_audit': result, 'cgroup': memory}, indent=2))


if __name__ == '__main__':
    main()
