from copy import deepcopy

import pytest

from tests.benchmarks import verify_leomax_factor_receipt as receipt


def sample():
    probe = {
        'runtime': {'extension_sha256': receipt.EXTENSION_SHA},
        'mounts': {'root_readonly': True, 'market_readonly': True, 'scratch': '/tmp', 'scratch_tmpfs_rw': True},
        'factor_probe': {
            'window_utc': ['2024-01-02T01:31:00Z', '2024-01-02T02:00:00Z'],
            'traces_equal': True, 'default_window_nan_first_two': True,
            'source_causal_column_reused': True, 'realtime_adjustment_operator_tested': False,
            'trading_qualified': False, 'couchdb_or_broker_tested': False,
            'modes': {mode: {'bars': 60, 'factor_slices': 30, 'precompute_passes': passes, 'orders': 0}
                      for mode, passes in [('incremental', 0), ('precomputed', 1)]},
            'causal_source_verification': {name: {'rust_prefix_matches': True,
                'future_current_segment_close_invariant': True} for name in ('T.CFE', 'TL.CFE')},
            'trace_sha256': 'a'*64, 'source_files': {}},
        'cache': {'scope': {'role': 'server', 'authority': 'leomax-isolated',
            'owner': 'acceptance', 'device': 'leomax-isolated'}, 'max_arrow_bytes': 8*1024**2,
            'max_entry_bytes': 1024**2, 'consumers': 1, 'write_probe_passed': True,
            'temporary_removed': True, 'original_source_used_as_cache': False},
        'cgroup': {'memory_max': 1024**3, 'memory_peak': 539222016, 'swap_max': 0,
            'swap_current': 0, 'events': {'oom': 0, 'oom_kill': 0, 'max': 0}}}
    result = {'status': 'passed', 'probe': probe, 'runtime_image_id': receipt.IMAGE,
              'original_baseline_free_bytes': 1020757929984, 'original_local_input_bytes': 540163880,
              'failed_receipt_unchanged': True, 'rebuilt': False, 'pulled': False,
              'production_registration': False, 'probe_scratch': {'root_readonly': True, 'tmpfs_bytes': 64*1024**2},
              'probe_limits': {'Memory': 1024**3, 'MemorySwap': 1024**3,
                               'NanoCpus': 2_000_000_000, 'NetworkMode': 'none'},
              'storage_samples': [{'docker_available_bytes': 1020757929984,
                                   'local_accounted_bytes': 540163880, 'extra_bytes': 540163880}]}
    return result, deepcopy(probe)


def test_receipt_preserves_scope_clocks_and_original_baseline():
    report = receipt.validate(*sample())
    assert report['status'] == 'passed'
    assert report['window_utc'][0] == '2024-01-02T01:31:00Z'
    assert report['window_display_asia_taipei'][0] == '2024-01-02T09:31:00+08:00'
    assert 'trading' in report['not_qualified']


@pytest.mark.parametrize('mutation', ['baseline', 'disk', 'orders', 'oom', 'scope', 'mismatch'])
def test_rejects_scope_resource_and_evidence_changes(mutation):
    result, probe = sample()
    if mutation == 'baseline': result['original_baseline_free_bytes'] += 1
    if mutation == 'disk': result['storage_samples'][0]['extra_bytes'] += 1
    if mutation == 'orders': probe['factor_probe']['modes']['incremental']['orders'] = 1
    if mutation == 'oom': probe['cgroup']['events']['oom'] = 1
    if mutation == 'scope': probe['factor_probe']['trading_qualified'] = True
    if mutation != 'mismatch': result['probe'] = deepcopy(probe)
    else: probe['runtime']['extension_sha256'] = '0'*64
    with pytest.raises(ValueError): receipt.validate(result, probe)


def test_raw_byte_tampering_fails_before_semantic_validation(tmp_path):
    (tmp_path/'result.json').write_text('{}')
    with pytest.raises(ValueError, match='checksum mismatch'):
        receipt.verify(tmp_path)
