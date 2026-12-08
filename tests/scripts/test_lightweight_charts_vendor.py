"""The checked-in renderer is one integrity-pinned source/package release."""
import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile

import pytest

ROOT = Path(__file__).resolve().parents[2]


def vendor_module():
    spec = importlib.util.spec_from_file_location('chart_vendor', ROOT/'scripts/chart-workbench/vendor_lightweight_charts.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_source_gitlink_artifact_and_provenance_are_the_same_release():
    vendor = vendor_module()
    fields = dict(line.split('=', 1) for line in (vendor.TARGET/'UPSTREAM').read_text().splitlines())
    assert fields['tag'] == 'v'+vendor.VERSION
    assert fields['commit'] == vendor.SOURCE_COMMIT
    assert fields['npm_integrity'] == vendor.NPM_INTEGRITY
    actual = hashlib.sha256((vendor.TARGET/vendor.ASSETS[0]).read_bytes()).hexdigest()
    assert fields['browser_sha256'] == actual
    index = subprocess.check_output(['git','ls-files','--stage','vendor/lightweight-charts'],cwd=ROOT,text=True).split()
    assert index[:2] == ['160000',vendor.SOURCE_COMMIT]
    for name in ('LICENSE','NOTICE'):
        assert (vendor.TARGET/name).stat().st_size > 50
    assert 'Apache License' in (vendor.TARGET/'LICENSE').read_text()


def release(tmp_path, monkeypatch, vendor, *, version=None):
    path=tmp_path/'release.tgz'
    with tarfile.open(path,'w:gz') as archive:
        for name,content in {'package/package.json':json.dumps({'version':version or vendor.VERSION}).encode(),
                             'package/dist/lightweight-charts.standalone.production.js':b'// test fixture only'}.items():
            info=tarfile.TarInfo(name);info.size=len(content);archive.addfile(info,io.BytesIO(content))
    monkeypatch.setattr(vendor,'NPM_INTEGRITY','sha512-'+base64.b64encode(hashlib.sha512(path.read_bytes()).digest()).decode())
    return path


def test_release_integrity_is_checked_before_browser_bytes_are_used(tmp_path, monkeypatch):
    vendor=vendor_module();path=release(tmp_path,monkeypatch,vendor)
    assert vendor._read_release(path)==b'// test fixture only'
    path.write_bytes(path.read_bytes()+b'changed')
    with pytest.raises(RuntimeError,match='integrity mismatch'):vendor._read_release(path)


def test_valid_integrity_cannot_hide_a_different_package_version(tmp_path, monkeypatch):
    vendor=vendor_module();path=release(tmp_path,monkeypatch,vendor,version='0.0.0')
    with pytest.raises(RuntimeError,match='version mismatch'):vendor._read_release(path)
