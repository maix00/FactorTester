"""Storage admission only; do not claim Docker/CouchDB E2E from local tests."""
import hashlib
import json
from pathlib import Path
import tarfile
import pytest
from tests.benchmarks.admit_leomax_couchdb import CANDIDATE,admit_candidate
from tests.benchmarks.admit_leomax_queue_images import image_budget,ORIGINAL_FREE,ORIGINAL_LOCAL,LIMIT,RESERVE,registry_proof,validate_image


def test_qualified_candidate_fits_prior_peak_but_must_fit_actual_current_budget():
    prospective=image_budget([CANDIDATE]);peak=3408028257
    assert prospective==517484205 and LIMIT-RESERVE-peak-prospective==101019378
    assert admit_candidate(ORIGINAL_FREE,ORIGINAL_LOCAL,peak,prospective)==ORIGINAL_LOCAL
    with pytest.raises(ValueError): admit_candidate(ORIGINAL_FREE,ORIGINAL_LOCAL,peak+1024**3,prospective)
    with pytest.raises(ValueError): admit_candidate(ORIGINAL_FREE-3*1024**3,ORIGINAL_LOCAL,peak,prospective)


def test_couchdb_identity_accepts_verified_manifest_store_not_only_a_tag():
    cfg=json.dumps({'os':'linux','architecture':'amd64','rootfs':{'type':'layers','diff_ids':['sha256:diff']}}).encode()
    config='sha256:'+hashlib.sha256(cfg).hexdigest()
    manifest=json.dumps({'schemaVersion':2,'config':{'digest':config,'size':len(cfg)},'layers':[{'size':10}]}).encode()
    digest='sha256:'+hashlib.sha256(manifest).hexdigest()
    expected=dict(role='couchdb',reference='couchdb@'+digest,config=config,compressed_bytes=10,unpacked_bytes=123)
    proof=registry_proof(manifest,cfg,expected)
    image=dict(Id=digest,Os='linux',Architecture='amd64',Size=proof['content_bytes'],RootFS={'Layers':['sha256:diff']},RepoDigests=['docker.io/library/couchdb@'+digest])
    assert validate_image(image,expected,proof)['id_kind']=='manifest'
    for changed in ({**image,'Id':'tag:latest'},{**image,'Size':123},{**image,'RootFS':{'Layers':['other']}}):
        with pytest.raises(ValueError): validate_image(changed,expected,proof)


def test_couchdb_packet_is_small_auditable_and_contains_no_image_data(tmp_path):
    from tests.benchmarks.package_leomax_couchdb import package
    root=Path(__file__).resolve().parents[2];receipt=package(root,tmp_path/'packet')
    assert receipt['bytes']<64*1024
    manifest=json.loads((tmp_path/'packet/manifest.json').read_text())
    assert manifest['services_started'] is False and manifest['private_data'] is False
    with tarfile.open(receipt['archive']) as tar:
        assert set(tar.getnames())=={'admit_leomax_couchdb.py','admit_leomax_queue_images.py','manifest.json'}
        for name,digest in manifest['files'].items(): assert hashlib.sha256(tar.extractfile(name).read()).hexdigest()==digest
