"""Read an explicitly trusted source snapshot and exercise generic Alpha ranking.

No platform installation/Job registration, network, updates or trading. The
source repository is supplied on PYTHONPATH by the operator, not downloaded.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
import time


def verify(snapshot: Path, handoff: Path, reader_module: str) -> dict:
    from traderesearch_data.bundles import bundle_content_fingerprint, parse_bundle_manifest
    from traderesearch_data.execution import BundleInstallation
    from traderesearch_data.research.catalog import read_catalog
    from traderesearch_data.research.columns import ResearchColumn, digest, read_column

    started = time.perf_counter()
    proof = json.loads((snapshot / 'snapshot_receipt.json').read_text())
    expected = json.loads((handoff / 'expected.json').read_text())
    reader = importlib.import_module(reader_module).open_snapshot(snapshot)
    bundle = parse_bundle_manifest(json.loads((snapshot / 'bundle.json').read_text()))
    installation = BundleInstallation('isolated-local-acceptance', 'mac-local', 'fund-snapshot-probe',
                                      bundle.bundle_id, bundle.version, bundle_content_fingerprint(bundle), 'local-research')
    catalog = read_catalog(bundle, installation, reader, snapshot_id=proof['snapshot_id'],
                           content_revision=proof['content_revision'],
                           identity_members=('portfolio_identity', 'share_identity'), relation_members=('rules',))
    fields = ('product_ref', 'economic_date', 'unit_nav', 'provider_daily_return_pct', 'available_at', 'source_ref')
    rows = []
    for ref in expected['factor_product_refs']:
        result = reader.read('nav', mode='observed_retrospective', product_ref=ref, start='2026-09-01')
        assert digest(result['rows']) == result['read_receipt']['normalized_rows_sha256']
        rows.extend({key: row[key] for key in fields} for row in result['rows'])
    assert len(rows) == expected['factor_input_rows']
    assert digest(rows) == expected['factor_input_normalized_sha256']
    import hashlib
    assert hashlib.sha256((handoff / 'factor_input.csv').read_bytes()).hexdigest() == expected['factor_input_csv_sha256']
    observed_at = datetime.now(timezone.utc).isoformat()
    pit = reader.read('nav', mode='point_in_time', start='2026-09-01', as_of=observed_at)
    assert not pit['rows'], 'reassess source clocks instead of assuming historical availability remains unknown'
    captured = reader.read('nav', mode='observed_after_capture', start='2026-09-01', as_of=observed_at)
    assert len(captured['rows']) == len(rows)

    # Diagnostic native execution uses the source's explicit handoff fields;
    # it does not claim the v1 Bundle declares a platform DataColumnRef.
    import pandas as pd
    import numpy as np
    from alpha.factor import ColumnRef, EvalContext
    from alpha.factor.compiler import compile_plan
    products = tuple(expected['factor_product_refs'])
    frames = {}
    for product in products:
        subset = [row for row in rows if row['product_ref'] == product]
        frames[product] = pd.DataFrame({'provider_daily_return_pct': [row['provider_daily_return_pct'] for row in subset]},
                                       index=pd.DatetimeIndex([row['economic_date'] for row in subset]))
    expression = ColumnRef('provider_daily_return_pct').cs_ordinal_rank(ascending=False)
    context = EvalContext(products=products, preloaded=frames)
    ranks = compile_plan([expression], context)[0]
    raw = pd.concat({product: frame['provider_daily_return_pct'] for product, frame in frames.items()}, axis=1)
    # Independent oracle only in acceptance, no Python production calculations.
    oracle = raw.reindex(columns=sorted(products)).rank(axis=1, method='first', ascending=False).reindex(columns=products)
    np.testing.assert_allclose(ranks.to_numpy(), oracle.to_numpy(), equal_nan=True)
    frozen = ResearchColumn(installation, 'nav', 'unit_nav', proof['snapshot_id'], proof['content_revision'], products,
                            'observed_retrospective')
    try:
        read_column(bundle, reader, frozen)
    except ValueError as exc:
        binding_blocker = str(exc)
    else:
        binding_blocker = None
    return {'schema_version': 1, 'observed_at_utc': observed_at,
            'snapshot_id': proof['snapshot_id'], 'content_revision': proof['content_revision'],
            'input_rows': len(rows), 'input_sha256': digest(rows), 'installation': asdict(installation),
            'product_count': len(catalog['products']), 'parent_relations': len(catalog['parent_relations']),
            'parent_statuses': sorted({edge['status'] for edge in catalog['parent_relations']}),
            'classification_count': len(catalog['classifications']),
            'taxonomy_ids': sorted({row['taxonomy_id'] for row in catalog['classifications']}),
            'pit_rows': len(pit['rows']), 'pit_unknown_excluded': pit['read_receipt']['unknown_availability_excluded'],
            'observed_after_capture_rows': len(captured['rows']), 'historical_availability_claimed': False,
            'native_alpha_rank_shape': list(ranks.shape), 'native_ranking_matches_oracle': True,
            'native_rank_sha256': hashlib.sha256(np.asarray(ranks, dtype='<f8').tobytes()).hexdigest(),
            'elapsed_seconds': time.perf_counter() - started, 'platform_column_binding_blocker': binding_blocker,
            'platform_job_executed': False, 'production_registered': False, 'orders': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--handoff', type=Path, required=True)
    parser.add_argument('--reader-module', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.snapshot, args.handoff, args.reader_module)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
