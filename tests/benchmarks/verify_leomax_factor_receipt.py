"""Verify transferred raw receipts without rerunning or overstating acceptance."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

RESULT_SHA = '1ade2ce8bff528b44e24ae4541bfc7c260151e8bae68898a07b9fd54b2ad470c'
PROBE_SHA = '20e389cf82f41129ad5b9727ce5b87ad4278bace7e6edbc3a2b2d1d2ac44b138'
IMAGE = 'sha256:310e1081311478563faf80ee7ff5e2bc2f53c3d40bc057f3b786dc26fe65b757'
EXTENSION_SHA = 'cb59c51a0d8a0da600b1b9148fee7351a26e3c98ec10948c596bbb5a2146cdd7'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(result, probe):
    require(result.get('status') == 'passed' and result.get('probe') == probe,
            'successful result must contain the exact standalone probe')
    require(result.get('runtime_image_id') == IMAGE and
            probe['runtime']['extension_sha256'] == EXTENSION_SHA, 'runtime identity differs')
    require(result.get('original_baseline_free_bytes') == 1020757929984 and
            result.get('original_local_input_bytes') == 540163880 and
            result.get('failed_receipt_unchanged') is True, 'original baseline changed')
    require(all(result.get(k) is False for k in ('rebuilt', 'pulled', 'production_registration')),
            'unexpected build, download or registration')
    require(result.get('probe_limits') == {'Memory': 1024**3, 'MemorySwap': 1024**3,
            'NanoCpus': 2_000_000_000, 'NetworkMode': 'none'}, 'resource isolation differs')
    require(probe['mounts'] == {'root_readonly': True, 'market_readonly': True,
            'scratch': '/tmp', 'scratch_tmpfs_rw': True}, 'source/root mount isolation differs')
    require(result.get('probe_scratch') == {'root_readonly': True, 'tmpfs_bytes': 64*1024**2},
            'scratch differs')
    factor = probe['factor_probe']
    require(factor['window_utc'] == ['2024-01-02T01:31:00Z', '2024-01-02T02:00:00Z'],
            'market time interval differs')
    require(factor.get('traces_equal') is True and factor.get('default_window_nan_first_two') is True,
            'factor parity/window default failed')
    for mode, passes in [('incremental', 0), ('precomputed', 1)]:
        require(factor['modes'][mode] == {'bars': 60, 'factor_slices': 30,
                'precompute_passes': passes, 'orders': 0}, 'mode counts or order boundary differs')
    require(factor.get('source_causal_column_reused') is True and
            all(factor.get(k) is False for k in ('realtime_adjustment_operator_tested',
                 'trading_qualified', 'couchdb_or_broker_tested')), 'acceptance scope differs')
    require(set(factor['causal_source_verification']) == {'T.CFE', 'TL.CFE'} and
            all(v['rust_prefix_matches'] is True and v['future_current_segment_close_invariant'] is True
                for v in factor['causal_source_verification'].values()), 'causal prefix check failed')
    cache = probe['cache']
    require(cache['scope'] == {'role': 'server', 'authority': 'leomax-isolated',
            'owner': 'acceptance', 'device': 'leomax-isolated'} and
            cache['max_arrow_bytes'] == 8*1024**2 and cache['max_entry_bytes'] == 1024**2 and
            cache['consumers'] == 1 and cache['write_probe_passed'] is True and
            cache['temporary_removed'] is True and cache['original_source_used_as_cache'] is False,
            'cache scope, bounds or cleanup differs')
    cg = probe['cgroup']
    require(cg['memory_max'] == 1024**3 and 0 < cg['memory_peak'] <= cg['memory_max'] and
            cg['swap_max'] == 0 and cg['swap_current'] == 0 and
            all(cg['events'][key] == 0 for key in ('oom', 'oom_kill', 'max')),
            'cgroup acceptance failed')
    samples = result['storage_samples']
    require(bool(samples), 'missing storage samples')
    for s in samples:
        charge = max(0, 1020757929984-s['docker_available_bytes']) + s['local_accounted_bytes']
        require(s['local_accounted_bytes'] >= 540163880 and s['extra_bytes'] == charge and
                charge <= 4*1024**3-256*1024**2, 'cumulative disk accounting differs')
    return {'schema': 'tr443-leomax-real-factor-receipt-verification-v1',
            'status': 'passed', 'raw_receipt_sha256': {'result.json': RESULT_SHA, 'phase1.json': PROBE_SHA},
            'runtime_image_id': IMAGE, 'window_utc': factor['window_utc'],
            'window_display_asia_taipei': ['2024-01-02T09:31:00+08:00', '2024-01-02T10:00:00+08:00'],
            'trace_sha256': factor['trace_sha256'], 'modes': factor['modes'],
            'memory_peak_bytes': cg['memory_peak'],
            'cumulative_storage_peak_bytes': max(s['extra_bytes'] for s in samples),
            'remaining_disk_after_256mib_reserve_bytes': 4*1024**3-256*1024**2-max(s['extra_bytes'] for s in samples),
            'source_file_hashes': {k: v['sha256'] for k, v in factor['source_files'].items()},
            'not_qualified': ['trading', 'realtime_adjustment_operator', 'broker', 'couchdb', 'production']}


def verify(directory):
    values = []
    for name, expected in [('result.json', RESULT_SHA), ('phase1.json', PROBE_SHA)]:
        path = Path(directory)/name
        require(path.stat().st_size <= 64*1024, 'receipt exceeds its size bound')
        raw = path.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == expected, 'raw receipt checksum mismatch: '+name)
        values.append(json.loads(raw))
    return validate(*values)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    print(json.dumps(verify(parser.parse_args().directory), indent=2))
