"""Conditional immutable CouchDB acquisition only; no database/service startup."""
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
sys.dont_write_bytecode=True
if __package__:
    from .admit_leomax_queue_images import fetch_registry_proof,validate_image,image_budget,admit_storage,LIMIT,RESERVE,ORIGINAL_FREE,ORIGINAL_LOCAL,MANIFEST_SHA
else:
    from admit_leomax_queue_images import fetch_registry_proof,validate_image,image_budget,admit_storage,LIMIT,RESERVE,ORIGINAL_FREE,ORIGINAL_LOCAL,MANIFEST_SHA

PASS_SHA='7e4567a325b6eaea2ebfc2eff3ed4c6f8141c0f137862431a24fd47a5fc47a38'
RUNTIME='sha256:310e1081311478563faf80ee7ff5e2bc2f53c3d40bc057f3b786dc26fe65b757'
CANDIDATE=dict(role='couchdb',reference='couchdb@sha256:c0aacf2750f51cb7749472aa3be8acab3430b040494691fc81a786563d99921a',
    config='sha256:971687e2c73177902ee7f561c7990ba494e83827d103969ae8bde842890f5946',
    compressed_bytes=150822233,unpacked_bytes=299553108)


def admit_candidate(free,local,historical_peak,prospective):
    charge=admit_storage(free,local,prospective)
    if max(charge,historical_peak)+prospective>LIMIT-RESERVE:
        raise ValueError('historical cumulative peak plus candidate cannot fit original reserve')
    return charge


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle-root',type=Path,required=True)
    parser.add_argument('--keycloak-pass',type=Path,required=True)
    parser.add_argument('--expected-manifest-sha256',required=True)
    parser.add_argument('--pull',action='store_true')
    args=parser.parse_args()
    if platform.system()!='Windows' or socket.gethostname().casefold()!='leomax': parser.error('LeoMax Windows only')
    root=args.bundle_root.resolve(strict=True);accounting=root.parent;packet=Path(__file__).resolve().parent
    receipt=args.keycloak_pass.resolve(strict=True)
    if not all(p.is_relative_to(accounting) for p in (packet,receipt)): parser.error('all inputs must be counted under original Acceptance root')
    for path,expected in ((packet/'manifest.json',args.expected_manifest_sha256),(receipt,PASS_SHA),(root/'bundle-manifest.json',MANIFEST_SHA)):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected: parser.error('independent receipt/manifest checksum differs')
    manifest=json.loads((packet/'manifest.json').read_text())
    for name,digest in manifest['files'].items():
        path=(packet/name).resolve(strict=True)
        if not path.is_relative_to(packet) or hashlib.sha256(path.read_bytes()).hexdigest()!=digest: parser.error('source packet checksum differs')
    previous=json.loads(receipt.read_text())
    if (previous.get('status')!='passed' or not previous.get('probe',{}).get('actual_keycloak') or
            previous.get('image')!=RUNTIME or previous.get('original_baseline_free_bytes')!=ORIGINAL_FREE or
            previous.get('original_local_input_bytes')!=ORIGINAL_LOCAL): parser.error('qualified original-budget Keycloak receipt required')
    peak=max(previous['historical_peak_extra_bytes'],max(s['extra_bytes'] for s in previous['storage_samples']))
    sys.dont_write_bytecode=True;sys.path.insert(0,str(root/'source'))
    from tests.benchmarks.run_leomax_phase1 import verify_bundle,tree_bytes,monitor_command,admit_local_context
    verify_bundle(root)
    context=subprocess.check_output(['docker','context','show'],text=True).strip()
    endpoint=json.loads(subprocess.check_output(['docker','context','inspect',context,'--format','{{json .Endpoints.docker.Host}}'],text=True))
    admit_local_context(endpoint,os.environ);prefix=['docker','--context',context]
    def docker(*parts,missing_ok=False):
        p=subprocess.run([*prefix,*parts],capture_output=True,text=True,timeout=30)
        if p.returncode:
            if missing_ok and ('no such image' in p.stderr.lower() or 'no such object' in p.stderr.lower()): return None
            raise RuntimeError('Docker operation failed: '+' '.join(parts[:2]))
        return p.stdout.strip()
    if docker('ps','--all','--quiet'): parser.error('dedicated empty daemon required; existing containers left untouched')
    image,=json.loads(docker('image','inspect',RUNTIME))
    if image.get('Id')!=RUNTIME or image.get('Architecture')!='amd64' or image.get('Os')!='linux': raise ValueError('admitted monitor image differs')
    state=accounting/('tr443-couch-image-'+uuid.uuid4().hex[:10]);state.mkdir()
    monitor='tr443-couch-space-'+uuid.uuid4().hex[:10];created=False
    report=dict(status='failed',operation='couchdb-image-admission-only',keycloak_pass_sha256=PASS_SHA,
        original_baseline_free_bytes=ORIGINAL_FREE,original_local_input_bytes=ORIGINAL_LOCAL,
        historical_peak_extra_bytes=peak,candidate=CANDIDATE,services_started=False,
        production_registration=False,pull_requested=args.pull,built=False,storage_samples=[])
    def sample(prospective=0):
        free=int(docker('exec',monitor,'df','-Pk','/').splitlines()[-1].split()[3])*1024
        local=tree_bytes(accounting);charge=admit_candidate(free,local,peak,prospective)
        report['storage_samples'].append(dict(docker_available_bytes=free,local_accounted_bytes=local,extra_bytes=charge))
        if shutil.disk_usage(accounting).free<RESERVE or tree_bytes(state)>16*1024**2: raise ValueError('Windows reserve/output cap reached')
        return charge
    try:
        created=True;docker(*monitor_command(monitor,RUNTIME)[1:]);sample(64*1024**2)
        proof=fetch_registry_proof(CANDIDATE);report['registry_proof']=proof
        raw=docker('image','inspect',CANDIDATE['reference'],missing_ok=True)
        prospective=image_budget([CANDIDATE]) if raw is None else 64*1024**2
        report['prospective_gross_bytes']=prospective;sample(prospective)
        if raw is None and args.pull:
            with (state/'couchdb.pull.log').open('w',encoding='utf-8') as log:
                child=subprocess.Popen([*prefix,'pull','--platform','linux/amd64',CANDIDATE['reference']],stdout=log,stderr=subprocess.STDOUT)
                start=time.monotonic()
                try:
                    while child.poll() is None:
                        sample(64*1024**2)
                        if time.monotonic()-start>600: raise TimeoutError('bounded CouchDB pull timeout')
                        time.sleep(.5)
                    if child.returncode: raise RuntimeError('CouchDB pull failed; preserve log')
                finally:
                    if child.poll() is None:
                        child.terminate()
                        try: child.wait(timeout=5)
                        except subprocess.TimeoutExpired: child.kill();child.wait(timeout=5)
            raw=docker('image','inspect',CANDIDATE['reference'])
        if raw is not None:
            value,=json.loads(raw);report['verified_image']=validate_image(value,CANDIDATE,proof)
            report['status']='image-verified'
        else: report['status']='admitted-dry-run'
        sample(64*1024**2)
    except BaseException as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        if created:
            try: docker('rm','-f',monitor)
            except Exception: report['status']='failed';report['cleanup_error']=True
        (state/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print('CouchDB image admission receipt:',state/'result.json',flush=True)
        if report.get('cleanup_error') and sys.exc_info()[0] is None: raise RuntimeError('owned monitor cleanup failed')


if __name__=='__main__': main()
