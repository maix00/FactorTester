"""Resume only the imported LeoMax phase-1 image; never build, pull or rebase disk."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import time
import uuid

IMAGE = 'sha256:310e1081311478563faf80ee7ff5e2bc2f53c3d40bc057f3b786dc26fe65b757'
REVISION = 'd91314c497b3499a5149d741079815fe19147b99'
MANIFEST_SHA = 'ac965b7c665ba712c37ec453dd577cbf08b0f3ea85a2ead5abc8a405bfd1245a'
ARCHIVE_SHA = '264a05594d544b67374aec26fd1447fd6d8c5d89d7588026c87792e0f58b9ead'
# Original pre-build df free, supplied from the failed run. Never sampled anew.
ORIGINAL_FREE = 1020757929984
ORIGINAL_LOCAL = 540163880
LIMIT = 4 * 1024**3
RESERVE = 256 * 1024**2


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def cumulative_charge(current_free, local_bytes):
    if current_free < 0 or local_bytes < ORIGINAL_LOCAL:
        raise ValueError('invalid original-baseline accounting')
    charge = max(0, ORIGINAL_FREE - current_free) + local_bytes
    if charge > LIMIT - RESERVE or current_free < RESERVE:
        raise ValueError('original 4 GiB cumulative storage admission reached')
    return charge


def admit_failure(previous):
    if (previous.get('status') != 'failed' or previous.get('source_revision') != REVISION
            or '4 GiB additional-storage admission reached' not in previous.get('error', '')):
        raise ValueError('exact original storage-failure receipt required')
    if previous.get('builder_limits') != {'Memory': 2 * 1024**3, 'MemorySwap': 2 * 1024**3,
                                           'CpuPeriod': 100000, 'CpuQuota': 200000}:
        raise ValueError('original builder budget receipt missing')
    samples = previous.get('storage_samples')
    if not samples or any(type(s.get('extra_bytes')) is not int or s['extra_bytes'] < ORIGINAL_LOCAL for s in samples):
        raise ValueError('original storage samples missing or invalid')
    peak = max(s['extra_bytes'] for s in samples)
    if peak > LIMIT:
        raise ValueError('recorded historical disk peak exceeded authorization')
    return peak


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle-root', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--failed-receipt', type=Path, required=True)
    args = parser.parse_args()
    if platform.system() != 'Windows' or socket.gethostname().casefold() != 'leomax':
        parser.error('authorized LeoMax Windows host required')
    root = args.bundle_root.resolve(strict=True)
    archive = args.archive.resolve(strict=True)
    failed = args.failed_receipt.resolve(strict=True)
    accounting_root = root.parent
    if not archive.is_relative_to(accounting_root) or not failed.is_relative_to(accounting_root):
        parser.error('all previous inputs and receipts must remain in the same Acceptance accounting root')
    if any(c in str(root) + str(accounting_root) for c in (',', '\n', '\r')):
        parser.error('unsafe bind mount path')
    if digest(root / 'bundle-manifest.json') != MANIFEST_SHA or digest(archive) != ARCHIVE_SHA:
        parser.error('original manifest/archive checksum mismatch')
    previous = json.loads(failed.read_text(encoding='utf-8'))
    historical_peak = admit_failure(previous)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root / 'source'))
    from tests.benchmarks.run_leomax_phase1 import verify_bundle, admit_local_context, monitor_command, tree_bytes
    from tests.benchmarks.plan_linux_execution_acceptance import plan, probe_command
    manifest = verify_bundle(root)
    expected = manifest['expected']
    if expected['source_revision'] != REVISION:
        parser.error('sealed revision mismatch')
    output = accounting_root / ('tr443-phase1-resume-' + uuid.uuid4().hex[:8])
    output.mkdir()
    report = {'status': 'started', 'source_revision': REVISION, 'runtime_image_id': IMAGE,
              'original_baseline_free_bytes': ORIGINAL_FREE, 'original_local_input_bytes': ORIGINAL_LOCAL,
              'failed_receipt_sha256': digest(failed), 'historical_recorded_peak_bytes': historical_peak,
              'historical_peak_limit': 'Original guard failed before appending its triggering sample; recorded peak is a lower bound.',
              'storage_samples': [], 'rebuilt': False, 'pulled': False, 'production_registration': False}
    prefix = ['docker']
    monitor = 'tr443-resume-space-' + uuid.uuid4().hex[:10]
    monitor_created = False
    probe = None

    def docker(*parts):
        result = subprocess.run([*prefix, *parts], capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=30)
        if result.returncode:
            raise RuntimeError('Docker operation failed: ' + ' '.join(parts[:2]) + '; ' + result.stderr[-500:])
        return result.stdout.strip()

    def sample():
        fields = docker('exec', monitor, 'df', '-Pk', '/').splitlines()[-1].split()
        free = int(fields[3]) * 1024
        local = tree_bytes(accounting_root)
        script = Path(__file__).resolve()
        if not script.is_relative_to(accounting_root):
            local += script.stat().st_size
        # Persist the triggering sample too; the original runner omitted it.
        report['storage_samples'].append({'extra_bytes': max(0, ORIGINAL_FREE - free) + local,
                                          'docker_available_bytes': free, 'local_accounted_bytes': local})
        cumulative_charge(free, local)
        if min(shutil.disk_usage(accounting_root).free, shutil.disk_usage(Path.home()).free) < RESERVE:
            raise RuntimeError('Windows filesystem reserve exhausted')

    try:
        if os.environ.get('DOCKER_HOST') or os.environ.get('DOCKER_CONTEXT'):
            raise RuntimeError('Docker endpoint override refused')
        context = docker('context', 'show')
        endpoint = json.loads(docker('context', 'inspect', context, '--format', '{{json .Endpoints.docker.Host}}'))
        admit_local_context(endpoint, os.environ)
        prefix = ['docker', '--context', context]
        info = json.loads(docker('info', '--format', '{{json .}}'))
        if info.get('OSType') != 'linux' or info.get('Architecture') not in {'x86_64', 'amd64'}:
            raise RuntimeError('Linux amd64 daemon required')
        if docker('ps', '--all', '--quiet'):
            raise RuntimeError('existing containers left untouched; dedicated empty daemon required')
        image, = json.loads(docker('image', 'inspect', IMAGE))
        labels = image.get('Config', {}).get('Labels') or {}
        if (image.get('Id') != IMAGE or labels.get('org.traderesearch.runtime.role') != 'isolated-execution-acceptance'
                or labels.get('org.traderesearch.alpha.revision') != expected['alpha_revision']):
            raise RuntimeError('imported runtime identity mismatch')
        receipt = {**expected, 'image_id': IMAGE, 'extension_sha256': manifest['extension_sha256']}
        admission = plan(expected, image, receipt)
        if not admission['admitted_for_offline_probe']:
            raise RuntimeError('imported image admission failed: ' + ','.join(admission['blockers']))
        receipt_path = output / 'expected-runtime-receipt.json'
        receipt_path.write_text(json.dumps(receipt), encoding='utf-8')
        monitor_image, = json.loads(docker('image', 'inspect', 'alpine/git'))
        docker(*monitor_command(monitor, monitor_image['Id'])[1:])
        monitor_created = True
        sample()  # Includes imported image, all Acceptance files and monitor, against ORIGINAL free.
        command = probe_command(IMAGE, root / 'source/tests', receipt_path)
        probe = docker('create', '--name', 'tr443-resume-probe-' + uuid.uuid4().hex[:10],
                       *(part for part in command[2:] if part != '--rm'))
        inspected, = json.loads(docker('inspect', probe))
        limits = inspected['HostConfig']
        required = {'Memory': 1024**3, 'MemorySwap': 1024**3,
                    'NanoCpus': 2_000_000_000, 'NetworkMode': 'none'}
        if any(limits.get(key) != value for key, value in required.items()):
            raise RuntimeError('actual probe limits differ')
        report['probe_limits'] = required
        with (output / 'phase1.json').open('w', encoding='utf-8') as stdout, (output / 'probe.stderr.log').open('w', encoding='utf-8') as stderr:
            child = subprocess.Popen([*prefix, 'start', '--attach', probe], stdout=stdout, stderr=stderr)
            started = time.monotonic()
            try:
                while child.poll() is None:
                    sample()
                    if time.monotonic() - started > 120:
                        raise TimeoutError('probe exceeded 120 seconds')
                    time.sleep(0.5)
                sample()
                if child.returncode:
                    raise RuntimeError('probe attach failed; preserve logs')
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=5)
        inspected, = json.loads(docker('inspect', probe))
        if inspected['State'].get('ExitCode') != 0 or inspected['State'].get('OOMKilled'):
            raise RuntimeError('actual probe failed or was OOM-killed')
        result = json.loads((output / 'phase1.json').read_text(encoding='utf-8'))
        report.update(status='passed', probe=result, runtime_image_bytes=image.get('Size'))
    except BaseException as error:
        report.update(status='failed', error=str(error))
        raise
    finally:
        for owned in ([probe] if probe else []) + ([monitor] if monitor_created else []):
            try:
                docker('rm', '--force', owned)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                report.setdefault('cleanup_errors', []).append(owned)
        report['failed_receipt_unchanged'] = digest(failed) == report['failed_receipt_sha256']
        (output / 'result.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Resume receipt:', output / 'result.json', flush=True)


if __name__ == '__main__':
    main()
