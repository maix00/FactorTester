from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.benchmarks import resume_leomax_phase1 as resume


def failure():
    return {'status': 'failed', 'source_revision': resume.REVISION,
            'error': '4 GiB additional-storage admission reached; stopping before reserve',
            'builder_limits': {'Memory': 2 * 1024**3, 'MemorySwap': 2 * 1024**3,
                               'CpuPeriod': 100000, 'CpuQuota': 200000},
            'storage_samples': [{'extra_bytes': resume.ORIGINAL_LOCAL + 123}]}


def test_storage_keeps_original_baseline_and_counts_retained_inputs_after_cleanup():
    assert resume.cumulative_charge(resume.ORIGINAL_FREE - 100, resume.ORIGINAL_LOCAL) == resume.ORIGINAL_LOCAL + 100
    assert resume.cumulative_charge(resume.ORIGINAL_FREE + 100, resume.ORIGINAL_LOCAL) == resume.ORIGINAL_LOCAL
    with pytest.raises(ValueError, match='cumulative storage'):
        resume.cumulative_charge(resume.ORIGINAL_FREE - 4 * 1024**3, resume.ORIGINAL_LOCAL)
    with pytest.raises(ValueError, match='original-baseline'):
        resume.cumulative_charge(resume.ORIGINAL_FREE, 0)


@pytest.mark.parametrize('field', ['status', 'source_revision', 'error', 'builder_limits', 'storage_samples'])
def test_different_failure_or_missing_original_evidence_is_rejected(field):
    record = failure()
    record.pop(field)
    with pytest.raises(ValueError):
        resume.admit_failure(record)


def test_previous_peak_is_preserved_without_rewriting_failed_receipt():
    record = failure()
    original = deepcopy(record)
    assert resume.admit_failure(record) == record['storage_samples'][0]['extra_bytes']
    assert record == original
    record['storage_samples'][0]['extra_bytes'] = resume.LIMIT + 1
    with pytest.raises(ValueError, match='historical disk peak'):
        resume.admit_failure(record)


@pytest.mark.parametrize("over_budget", [False, True])
def test_resume_orchestration_reuses_probe_and_never_pulls_builds_or_changes_image(tmp_path, monkeypatch, over_budget):
    from tests.benchmarks import run_leomax_phase1 as sealed
    from tests.benchmarks import plan_linux_execution_acceptance as planner
    root = tmp_path / 'bundle'
    root.mkdir()
    archive, failed = tmp_path / 'bundle.tar', tmp_path / 'failed.json'
    archive.write_bytes(b'archive')
    failed.write_text(json.dumps(failure()))
    before = failed.read_bytes()
    manifest_path = root / 'bundle-manifest.json'
    manifest_path.write_bytes(b'manifest')
    monkeypatch.setattr(resume, 'MANIFEST_SHA', resume.digest(manifest_path))
    monkeypatch.setattr(resume, 'ARCHIVE_SHA', resume.digest(archive))
    monkeypatch.setattr(resume.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(resume.socket, 'gethostname', lambda: 'LeoMax')
    monkeypatch.setattr(resume.sys, 'argv', ['resume', '--bundle-root', str(root), '--archive', str(archive), '--failed-receipt', str(failed)])
    monkeypatch.delenv('DOCKER_HOST', raising=False)
    monkeypatch.delenv('DOCKER_CONTEXT', raising=False)
    expected = {'source_revision': resume.REVISION, 'alpha_revision': 'alpha', 'nautilus_revision': 'nt'}
    monkeypatch.setattr(sealed, 'verify_bundle', lambda _: {'expected': expected, 'extension_sha256': 'a' * 64})
    monkeypatch.setattr(sealed, 'tree_bytes', lambda _: resume.ORIGINAL_LOCAL)
    monkeypatch.setattr(resume.shutil, 'disk_usage', lambda _: SimpleNamespace(free=10 * 1024**3))
    monkeypatch.setattr(planner, 'plan', lambda *args: {'admitted_for_offline_probe': True})
    labels = {'org.traderesearch.alpha.revision': 'alpha', 'org.traderesearch.runtime.role': 'isolated-execution-acceptance'}
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        parts = command[3:] if '--context' in command else command[1:]
        op = parts[0]
        if parts[:2] == ['context', 'show']: value = 'desktop-linux'
        elif parts[:2] == ['context', 'inspect']: value = json.dumps('npipe:////./pipe/dockerDesktopLinuxEngine')
        elif op == 'info': value = json.dumps({'OSType': 'linux', 'Architecture': 'amd64'})
        elif op == 'ps': value = ''
        elif op == 'image': value = json.dumps([{'Id': resume.IMAGE, 'Config': {'Labels': labels}}])
        elif op == 'exec': value = f'Filesystem 1024-blocks Used Available Capacity Mounted on\n/dev/root 2000000000 1 {(resume.ORIGINAL_FREE - (4 * 1024**3 if over_budget else 0)) // 1024} 1% /'
        elif op == 'create': value = 'own-probe'
        elif op == 'inspect': value = json.dumps([{'HostConfig': {'Memory': 1024**3, 'MemorySwap': 1024**3, 'NanoCpus': 2_000_000_000, 'NetworkMode': 'none', 'ReadonlyRootfs': True, 'Tmpfs': {'/tmp':'size=67108864'}}, 'State': {'ExitCode': 0, 'OOMKilled': False}}])
        else: value = ''
        return SimpleNamespace(returncode=0, stdout=value, stderr='')
    monkeypatch.setattr(resume.subprocess, 'run', run)
    class Child:
        returncode = 0
        def __init__(self, command, stdout, stderr):
            calls.append(command)
            stdout.write(json.dumps({'orchestration_test_only': True}))
        def poll(self): return 0
    monkeypatch.setattr(resume.subprocess, 'Popen', Child)
    if over_budget:
        with pytest.raises(ValueError, match='cumulative storage'):
            resume.main()
        assert not any('create' in command for command in calls)
        report = json.loads(next(tmp_path.glob('tr443-phase1-resume-*/result.json')).read_text())
        assert report['status'] == 'failed' and report['storage_samples'][-1]['extra_bytes'] > resume.LIMIT
        assert failed.read_bytes() == before
        return
    resume.main()
    assert failed.read_bytes() == before
    result, = tmp_path.glob('tr443-phase1-resume-*/result.json')
    report = json.loads(result.read_text())
    assert report['status'] == 'passed' and report['original_baseline_free_bytes'] == resume.ORIGINAL_FREE
    assert report['failed_receipt_unchanged'] and report['historical_recorded_peak_bytes'] == resume.ORIGINAL_LOCAL + 123
    assert not any(part in {'pull', 'build', 'buildx', 'tag', 'load', 'push', 'prune'} for command in calls for part in command)
    create, = [command for command in calls if 'create' in command]
    assert '--network=none' in create and '--memory=1g' in create and '--memory-swap=1g' in create and '--cpus=2' in create


def test_market_audit_reuses_original_probe_caps_and_adds_only_readonly_mounts(tmp_path):
    from tests.benchmarks.plan_linux_execution_acceptance import probe_command
    command = probe_command(resume.IMAGE, tmp_path / 'tests', tmp_path / 'receipt.json')
    changed = resume.market_audit_command(command, Path('/market-input'), Path('/audit-script.py'))
    assert command[-4:] == ['-m', 'tests.benchmarks.verify_execution_io', '--receipt', '/acceptance-receipt.json']
    assert '--network=none' in changed and '--memory=1g' in changed and '--memory-swap=1g' in changed
    assert 'type=bind,src=/market-input,dst=/shared-cache,readonly' in changed
    assert 'type=bind,src=/,dst=/data-io,readonly' in changed
    original_mounts = [command[i + 1] for i, part in enumerate(command) if part == '--mount']
    assert all(item in changed for item in original_mounts)
    assert not any('dst=/opt/factortester/app/tests/benchmarks/' in part for part in changed)
    assert changed[-2:] == ['--root', '/shared-cache']
    assert '-m' not in changed
    assert changed[changed.index('-c') + 1] == "import runpy; runpy.run_path('/data-io/audit-script.py', run_name='__main__')"
    with pytest.raises(ValueError, match='unsafe'):
        resume.market_audit_command(command, Path('/market,evil'), Path('/audit.py'))


def test_imported_image_must_prove_existing_independent_mount_directories():
    resume.validate_mountpoints({'/data-io': True, '/shared-cache': True})
    for invalid in ({}, {'/data-io': False, '/shared-cache': True},
                    {'/data-io': True, '/shared-cache': False},
                    {'/opt/factortester/app/tests': True, '/acceptance-receipt.json': True}):
        with pytest.raises(ValueError, match='existing independent'):
            resume.validate_mountpoints(invalid)


def test_actual_probe_requires_original_readonly_root_and_64m_scratch_budget():
    for size in ('67108864','65536k','64m'):
        assert resume.validate_probe_scratch({'ReadonlyRootfs':True,'Tmpfs':{'/tmp':'size='+size}})['tmpfs_bytes']==64*1024**2
    for config in ({'ReadonlyRootfs':False,'Tmpfs':{'/tmp':'size=67108864'}},
                   {'ReadonlyRootfs':True,'Tmpfs':{'/tmp':'size=128m'}},
                   {'ReadonlyRootfs':True}):
        with pytest.raises(ValueError,match='original 64 MiB'):resume.validate_probe_scratch(config)
