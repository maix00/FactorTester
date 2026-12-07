from copy import deepcopy
import hashlib
import json

import pytest

from tests.benchmarks import admit_leomax_queue_images as admission


def test_actual_factor_peak_can_admit_queue_images_with_original_reserve():
    # Actual final successful probe sample, not a newly established baseline.
    free, local = 1019032809472, 541008843
    peak = admission.admit_storage(free, local, admission.image_budget(admission.IMAGES))
    assert peak == 2266129355
    assert admission.image_budget(admission.IMAGES) == 1171889441
    assert admission.LIMIT-admission.RESERVE-peak-admission.image_budget(admission.IMAGES) == 588513044


def test_disk_growth_and_missing_old_inputs_cannot_reset_baseline():
    with pytest.raises(ValueError):
        admission.admit_storage(admission.ORIGINAL_FREE-3*1024**3, admission.ORIGINAL_LOCAL,
                                admission.image_budget(admission.IMAGES))
    with pytest.raises(ValueError):
        admission.admit_storage(admission.ORIGINAL_FREE, admission.ORIGINAL_LOCAL-1)


def content_fixture():
    diff = 'sha256:'+'a'*64
    config = json.dumps({'os': 'linux', 'architecture': 'amd64',
                         'rootfs': {'type': 'layers', 'diff_ids': [diff]}}).encode()
    digest = lambda b: 'sha256:'+hashlib.sha256(b).hexdigest()
    manifest = json.dumps({'schemaVersion': 2,
        'config': {'digest': digest(config), 'size': len(config)},
        'layers': [{'size': 123, 'digest': 'sha256:'+'b'*64}]}).encode()
    expected = {'role': 'rabbitmq', 'reference': 'rabbitmq@'+digest(manifest),
                'config': digest(config), 'compressed_bytes': 123, 'unpacked_bytes': 1000}
    return expected, manifest, config, admission.registry_proof(manifest, config, expected)


def observed_image(expected, proof, *, containerd=False):
    identity = proof['manifest_digest'] if containerd else expected['config']
    size = proof['content_bytes'] if containerd else expected['unpacked_bytes']
    return {'Id': identity, 'Os': 'linux', 'Architecture': 'amd64', 'Size': size,
            'RepoDigests': [expected['reference']], 'RootFS': {'Layers': proof['diff_ids']}}


@pytest.mark.parametrize('key,value', [('Id', 'sha256:'+'0'*64), ('Architecture', 'arm64'),
                                     ('Os', 'windows'), ('Size', 1), ('RepoDigests', ['rabbitmq:3.13-management'])])
def test_candidate_must_match_known_platform_bytes_and_immutable_config(key, value):
    expected, _, _, proof = content_fixture()
    observed = observed_image(expected, proof)
    admission.validate_image(observed, expected, proof)
    wrong = deepcopy(observed); wrong[key] = value
    with pytest.raises(ValueError): admission.validate_image(wrong, expected, proof)


def test_containerd_manifest_id_and_content_size_require_full_config_rootfs_proof():
    expected, _, _, proof = content_fixture()
    observed = observed_image(expected, proof, containerd=True)
    observed['Descriptor'] = {'digest': proof['manifest_digest'], 'size': proof['manifest_bytes']}
    result = admission.validate_image(observed, expected, proof)
    assert result['id_kind'] == 'manifest' and result['size_metric'] == 'content-blobs'
    assert observed['Size'] == proof['manifest_bytes']+proof['config_bytes']+123
    changed = deepcopy(observed); changed['RootFS']['Layers'] = ['sha256:'+'0'*64]
    with pytest.raises(ValueError, match='rootfs'): admission.validate_image(changed, expected, proof)
    changed = deepcopy(observed); changed['Size'] += 1
    with pytest.raises(ValueError, match='size'): admission.validate_image(changed, expected, proof)
    changed = deepcopy(observed); changed['Descriptor']['digest'] = 'sha256:'+'0'*64
    with pytest.raises(ValueError, match='descriptor'): admission.validate_image(changed, expected, proof)


def test_registry_bytes_cannot_change_under_the_frozen_manifest_or_config():
    expected, manifest, config, _ = content_fixture()
    for left, right in [(manifest+b' ', config), (manifest, config+b' ')]:
        with pytest.raises(ValueError, match='checksum'):
            admission.registry_proof(left, right, expected)
