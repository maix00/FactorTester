"""Bounded acquisition of immutable isolated queue/identity images; no services.

The existing acceptance baseline is retained. --pull explicitly downloads only
the two qualified candidates. No image is built, no ports/network are created,
and no Manager, worker or identity service is started.
"""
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
import urllib.request
import urllib.parse

ORIGINAL_FREE = 1020757929984
ORIGINAL_LOCAL = 540163880
LIMIT = 4*1024**3
RESERVE = 256*1024**2
FACTOR_RESULT_SHA = '1ade2ce8bff528b44e24ae4541bfc7c260151e8bae68898a07b9fd54b2ad470c'
MANIFEST_SHA = 'ac965b7c665ba712c37ec453dd577cbf08b0f3ea85a2ead5abc8a405bfd1245a'
IMAGES = (
    {'role': 'rabbitmq', 'reference': 'rabbitmq@sha256:9cfb7e92ae7d296aec4d1ae799e431209f7ed57d55f9c929d95667d0ccf1c920',
     'config': 'sha256:de912cbbf07f938bb8aaa5682464a73a00c6a996efdf0880423aeb4eae006c34',
     'unpacked_bytes': 251482532, 'compressed_bytes': 114458903},
    {'role': 'keycloak', 'reference': 'quay.io/keycloak/keycloak@sha256:3e1ac632e743660017b1e6bb4c3ffc800fd02c82cdd0db858cd03456a98a8dfc',
     'config': 'sha256:b55801be6ce15109868bd056dc18d62d47106bfaad7ffbd1a5d804192ec98257',
     'unpacked_bytes': 473492033, 'compressed_bytes': 265347109},
)


def image_budget(images):
    # Charge both transfer and unpacked bytes even if Docker can deduplicate.
    # The buffer is additional to the original 256 MiB emergency reserve.
    return sum(i['unpacked_bytes']+i['compressed_bytes'] for i in images)+64*1024**2


def admit_storage(free, local, prospective=0):
    charge = max(0, ORIGINAL_FREE-free)+local
    if local < ORIGINAL_LOCAL or free < RESERVE or charge+prospective > LIMIT-RESERVE:
        raise ValueError('original cumulative 4 GiB budget cannot admit queue images')
    return charge


def registry_proof(manifest_raw, config_raw, expected):
    """Bind the immutable manifest to its exact config and uncompressed diff IDs."""
    manifest_digest = expected['reference'].split('@', 1)[1]
    digest = lambda raw: 'sha256:'+hashlib.sha256(raw).hexdigest()
    if (len(manifest_raw) > 2*1024**2 or len(config_raw) > 2*1024**2 or
            digest(manifest_raw) != manifest_digest or digest(config_raw) != expected['config']):
        raise ValueError('registry manifest/config content checksum mismatch')
    manifest, config = json.loads(manifest_raw), json.loads(config_raw)
    descriptor = manifest.get('config', {})
    layers = manifest.get('layers', [])
    if (manifest.get('schemaVersion') != 2 or descriptor.get('digest') != expected['config'] or
            descriptor.get('size') != len(config_raw) or not layers or
            any(type(x.get('size')) is not int or x['size'] < 0 for x in layers) or
            sum(x['size'] for x in layers) != expected['compressed_bytes'] or
            config.get('os') != 'linux' or config.get('architecture') != 'amd64' or
            config.get('rootfs', {}).get('type') != 'layers' or
            len(config['rootfs'].get('diff_ids', [])) != len(layers)):
        raise ValueError('registry platform/config/layer descriptors differ')
    return {'manifest_digest': manifest_digest, 'config_digest': expected['config'],
            'manifest_bytes': len(manifest_raw), 'config_bytes': len(config_raw),
            'compressed_layer_bytes': expected['compressed_bytes'],
            'content_bytes': len(manifest_raw)+len(config_raw)+expected['compressed_bytes'],
            'diff_ids': config['rootfs']['diff_ids']}


def fetch_registry_proof(expected):
    # Fetch metadata only, never a layer or a mutable tag. No user credentials.
    class TLSRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if urllib.parse.urlsplit(newurl).scheme != 'https':
                raise ValueError('registry metadata redirect requires TLS')
            value = super().redirect_request(req, fp, code, msg, headers, newurl)
            if urllib.parse.urlsplit(req.full_url).netloc != urllib.parse.urlsplit(newurl).netloc:
                value.remove_header('Authorization')
            return value
    opener = urllib.request.build_opener(TLSRedirect())

    def read(url, headers=None):
        with opener.open(urllib.request.Request(url, headers=headers or {}), timeout=30) as response:
            raw = response.read(2*1024**2+1)
            if len(raw) > 2*1024**2:
                raise ValueError('registry metadata exceeds its byte bound')
            return raw

    if expected['role'] in {'rabbitmq', 'couchdb'}:
        repository = 'library/'+expected['role']
        token = json.loads(read('https://auth.docker.io/token?service=registry.docker.io&scope=repository:'+repository+':pull'))['token']
        base = 'https://registry-1.docker.io/v2/'+repository+'/'
        headers = {'Authorization': 'Bearer '+token}
    elif expected['role'] == 'keycloak':
        base, headers = 'https://quay.io/v2/keycloak/keycloak/', {}
    else:
        raise ValueError('unreviewed registry repository')
    headers['Accept'] = 'application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json'
    manifest = read(base+'manifests/'+expected['reference'].split('@', 1)[1], headers)
    config = read(base+'blobs/'+expected['config'], headers)
    return registry_proof(manifest, config, expected)


def validate_image(value, expected, proof):
    manifest = expected['reference'].split('@', 1)[1]
    reference = expected['reference']
    aliases = {reference}
    if expected['role'] in {'rabbitmq', 'couchdb'}:
        aliases |= {'docker.io/library/'+reference, 'registry-1.docker.io/library/'+reference}
    if (proof['manifest_digest'] != manifest or proof['config_digest'] != expected['config'] or
            not aliases.intersection(value.get('RepoDigests') or []) or
            value.get('Os') != 'linux' or value.get('Architecture') != 'amd64' or
            not proof['diff_ids'] or value.get('RootFS', {}).get('Layers') != proof['diff_ids']):
        raise ValueError('candidate manifest/config/platform/rootfs identity differs')
    descriptor = value.get('Descriptor')
    if descriptor and (descriptor.get('digest') != manifest or descriptor.get('size') != proof['manifest_bytes']):
        raise ValueError('daemon image descriptor differs from the verified manifest')
    if value.get('Id') == expected['config']:
        kind, size = 'config', expected['unpacked_bytes']
    elif value.get('Id') == manifest:
        # Docker 29 containerd reports this image's content blobs (manifest,
        # config and compressed layers), unlike the classic store's virtual size.
        kind, size = 'manifest', proof['content_bytes']
    else:
        raise ValueError('candidate immutable image ID differs')
    if type(value.get('Size')) is not int or value['Size'] != size:
        raise ValueError('candidate size differs from its verified store-specific metric')
    return {'id_kind': kind, 'reported_size_bytes': size,
            'size_metric': 'content-blobs' if kind == 'manifest' else 'classic-virtual-unpacked',
            'manifest_config_rootfs_verified': True, 'registry_proof': proof}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle-root', type=Path, required=True)
    parser.add_argument('--factor-result', type=Path, required=True)
    parser.add_argument('--pull', action='store_true')
    args = parser.parse_args()
    if platform.system() != 'Windows' or socket.gethostname().casefold() != 'leomax':
        parser.error('only the authorized LeoMax Windows host is supported')
    root = args.bundle_root.resolve(strict=True)
    accounting = root.parent
    if hashlib.sha256((root/'bundle-manifest.json').read_bytes()).hexdigest() != MANIFEST_SHA:
        parser.error('sealed bundle manifest mismatch')
    result_path = args.factor_result.resolve(strict=True)
    if not result_path.is_relative_to(accounting) or hashlib.sha256(result_path.read_bytes()).hexdigest() != FACTOR_RESULT_SHA:
        parser.error('exact successful real-factor receipt required inside Acceptance')
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root/'source'))
    from tests.benchmarks.run_leomax_phase1 import verify_bundle, tree_bytes, monitor_command, admit_local_context
    verify_bundle(root)
    prefix = ['docker']

    def docker(*parts, missing_ok=False):
        p = subprocess.run([*prefix, *parts], capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=30)
        if p.returncode:
            if missing_ok and ('no such image' in p.stderr.lower() or 'no such object' in p.stderr.lower()):
                return None
            raise RuntimeError('Docker operation failed: '+' '.join(parts[:2]))
        return p.stdout.strip()

    context = docker('context', 'show')
    endpoint = json.loads(docker('context', 'inspect', context, '--format', '{{json .Endpoints.docker.Host}}'))
    admit_local_context(endpoint, os.environ)
    prefix = ['docker', '--context', context]
    info = json.loads(docker('info', '--format', '{{json .}}'))
    if info.get('OSType') != 'linux' or info.get('Architecture') not in ('x86_64', 'amd64'):
        parser.error('Linux amd64 daemon required')
    if docker('ps', '--all', '--quiet'):
        parser.error('dedicated empty daemon required; existing containers left untouched')
    output = accounting/('tr443-queue-images-'+uuid.uuid4().hex[:8])
    output.mkdir()
    monitor = 'tr443-queue-space-'+uuid.uuid4().hex[:10]
    report = {'status': 'started', 'operation': 'queue-image-admission-only',
              'original_baseline_free_bytes': ORIGINAL_FREE, 'original_local_input_bytes': ORIGINAL_LOCAL,
              'candidates': IMAGES, 'storage_samples': [], 'services_started': False,
              'production_registration': False, 'built': False, 'pull_requested': args.pull}
    created = False

    def sample(prospective=0):
        free = int(docker('exec', monitor, 'df', '-Pk', '/').splitlines()[-1].split()[3])*1024
        local = tree_bytes(accounting)
        script = Path(__file__).resolve()
        if not script.is_relative_to(accounting): local += script.stat().st_size
        report['storage_samples'].append({'docker_available_bytes': free, 'local_accounted_bytes': local,
                                        'extra_bytes': max(0, ORIGINAL_FREE-free)+local})
        if min(shutil.disk_usage(accounting).free, shutil.disk_usage(Path.home()).free) < RESERVE:
            raise ValueError('Windows filesystem reserve exhausted')
        return admit_storage(free, local, prospective)

    try:
        monitor_image, = json.loads(docker('image', 'inspect', 'alpine/git'))
        created = True  # Cleanup our unique name even if Docker run times out after creation.
        docker(*monitor_command(monitor, monitor_image['Id'])[1:])
        missing = []
        proofs = {item['role']: fetch_registry_proof(item) for item in IMAGES}
        report['verified_images'] = {}
        for item in IMAGES:
            raw = docker('image', 'inspect', item['reference'], missing_ok=True)
            if raw is None: missing.append(item)
            else:
                value, = json.loads(raw)
                report['verified_images'][item['role']] = validate_image(value, item, proofs[item['role']])
        report['prospective_gross_bytes'] = image_budget(missing) if missing else 0
        sample(report['prospective_gross_bytes'])
        if args.pull:
            for item in missing:
                with (output/(item['role']+'.pull.log')).open('w', encoding='utf-8') as log:
                    child = subprocess.Popen([*prefix, 'pull', '--platform', 'linux/amd64', item['reference']],
                                             stdout=log, stderr=subprocess.STDOUT)
                    started = time.monotonic()
                    try:
                        while child.poll() is None:
                            sample()
                            if time.monotonic()-started > 600: raise TimeoutError('image pull timeout')
                            time.sleep(0.5)
                        if child.returncode: raise RuntimeError('image pull failed; preserve pull log')
                    finally:
                        if child.poll() is None:
                            child.terminate()
                            try: child.wait(timeout=5)
                            except subprocess.TimeoutExpired: child.kill(); child.wait(timeout=5)
                value, = json.loads(docker('image', 'inspect', item['reference']))
                report['verified_images'][item['role']] = validate_image(value, item, proofs[item['role']])
                sample()
        report['status'] = 'images-verified' if args.pull or not missing else 'admitted-dry-run'
    except BaseException as error:
        report.update(status='failed', error=str(error))
        raise
    finally:
        if created:
            try: docker('rm', '--force', monitor)
            except Exception: report['monitor_cleanup_failed'] = True
        (output/'result.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Image admission receipt:', output/'result.json', flush=True)


if __name__ == '__main__':
    main()
