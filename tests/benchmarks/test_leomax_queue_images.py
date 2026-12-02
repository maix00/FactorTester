from copy import deepcopy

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


@pytest.mark.parametrize('key,value', [('Id', 'sha256:'+'0'*64), ('Architecture', 'arm64'),
                                     ('Os', 'windows'), ('Size', 1)])
def test_candidate_must_match_known_platform_bytes_and_immutable_config(key, value):
    expected = admission.IMAGES[0]
    observed = {'Id': expected['config'], 'Os': 'linux', 'Architecture': 'amd64',
                'Size': expected['unpacked_bytes']}
    admission.validate_image(observed, expected)
    wrong = deepcopy(observed); wrong[key] = value
    with pytest.raises(ValueError): admission.validate_image(wrong, expected)
