"""Resume-only whole-chain synthetic Job on LeoMax; no pull/build/production.

Original cumulative storage baseline, historical peak and 256MiB reserve apply.
A failed stage leaves earlier raw evidence intact and never becomes E2E success.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import stat
import shutil
import socket
import subprocess
import sys
import time
import uuid

# Set before importing any sibling/packet module, including without python -B.
sys.dont_write_bytecode=True

CAP=4*1024**3
RESERVE=256*1024**2
ORIGINAL_FREE=1020757929984
ORIGINAL_LOCAL=540163880
COUCH_SHA='6f2a7ab64495fb601f866789f5366f578f039a270b361512b0e0929e5b583794'
IMAGES_SHA='addfa899cf5d4efd9371bee25aa41076cffcfa9ebeed6cfd7d182fa1a4c5129d'
ORIGINAL_MANIFEST_SHA='ac965b7c665ba712c37ec453dd577cbf08b0f3ea85a2ead5abc8a405bfd1245a'
HISTORICAL_PEAK=3877536386
STATE_CAP=32*1024**2
PROSPECTIVE=64*1024**2


def hash_file(path):
    with path.open('rb') as stream: return hashlib.file_digest(stream,'sha256').hexdigest()


def tree_bytes(root):
    # Concurrent SQLite/CouchDB rename/unlink: retry a complete scan, never turn
    # an unreadable/disappearing file into zero or ignore an entire subtree.
    def scan_error(error):
        raise error
    for _ in range(4):
        try:
            total=0
            for folder,dirs,files in os.walk(root,onerror=scan_error,followlinks=False):
                for name in dirs+files:
                    info=(Path(folder)/name).lstat()
                    if stat.S_ISLNK(info.st_mode): raise ValueError('accounted tree contains a symbolic link')
                    if stat.S_ISREG(info.st_mode): total+=info.st_size
            return total
        except FileNotFoundError: time.sleep(.02)
    raise RuntimeError('cannot obtain a complete bounded accounting tree scan')


def admit(free,local,historical_peak,prospective=0):
    charge=max(0,ORIGINAL_FREE-free)+local
    if (local<ORIGINAL_LOCAL or free<RESERVE or historical_peak<HISTORICAL_PEAK
            or max(charge,historical_peak)+prospective>CAP-RESERVE):
        raise ValueError('original cumulative disk budget/reserve cannot admit whole Job')
    return charge


def verify_packet(packet,digest):
    if hash_file(packet/'manifest.json')!=digest: raise ValueError('packet manifest checksum differs')
    manifest=json.loads((packet/'manifest.json').read_text())
    expected=manifest['files']
    # source/product_docs/manifest.json is an ordinary sealed resource too.
    actual={p.relative_to(packet).as_posix() for p in packet.rglob('*') if p.is_file() and p!=packet/'manifest.json'}
    if actual!=set(expected): raise ValueError('packet file set differs')
    for name,digest in expected.items():
        path=(packet/name).resolve(strict=True)
        if not path.is_relative_to(packet) or path.is_symlink() or hash_file(path)!=digest:
            raise ValueError('sealed source packet differs')
    if sum((packet/name).stat().st_size for name in expected)>28*1024**2:
        raise ValueError('source-only packet too large')
    if manifest.get('production_registration') is not False: raise ValueError('invalid isolation declaration')
    return manifest



def verify_admissions(image_path,couch_path):
    """Read-only producer receipt contract, before any Docker operation."""
    for path,digest in ((image_path,IMAGES_SHA),(couch_path,COUCH_SHA)):
        if hash_file(path)!=digest: raise ValueError('independently verified prior receipt checksum differs')
    images=json.loads(image_path.read_bytes());couch=json.loads(couch_path.read_bytes())
    for receipt in (images,couch):
        if (receipt.get('original_baseline_free_bytes')!=ORIGINAL_FREE
                or receipt.get('original_local_input_bytes')!=ORIGINAL_LOCAL):
            raise ValueError('original budget baseline differs')
        if (receipt.get('services_started') is not False or receipt.get('production_registration') is not False
                or receipt.get('built') is not False):
            raise ValueError('not a service-free immutable image admission receipt')
    if (images.get('status')!='images-verified' or images.get('operation')!='queue-image-admission-only'
            or couch.get('status')!='image-verified' or couch.get('operation')!='couchdb-image-admission-only'):
        raise ValueError('image qualification stage not passed')
    historical=max(HISTORICAL_PEAK,couch['historical_peak_extra_bytes'],*(s['extra_bytes'] for s in couch['storage_samples']))
    return images,couch,historical



SERVICE_FAILURE_SHA='01efb2d088b45780cc8a9bad277bd6899c177cc8a630df2d026e1b253f72fb0c'
SOURCE_PATCHES=('server/manager/http/service_selection.py','server/manager/http/job_proxy_routes.py',
    'server/modules/research/research_jobs.py')
SERVICE_PATCH_FILES={'managed_job_realm.py','managed_job_containers.py','managed_job_probe.py',
    'run_leomax_managed_job.py','realm/import/tr443-isolated-realm.json','RUN.md'} | {'source/'+p for p in SOURCE_PATCHES}


def verify_service_patch(patch,digest,base_manifest,previous):
    manifest=verify_packet(patch,digest)
    if (set(manifest['files'])!=SERVICE_PATCH_FILES or manifest.get('purpose')!='isolated-service-startup-fix'
            or manifest.get('base_packet_manifest_sha256')!=base_manifest
            or manifest.get('previous_result_sha256')!=SERVICE_FAILURE_SHA
            or manifest.get('application_payload_changed') is not True
            or manifest.get('source_patches')!=list(SOURCE_PATCHES)):
        raise ValueError('unexpected service fixture delta')
    if hash_file(previous)!=SERVICE_FAILURE_SHA: raise ValueError('original service failure receipt checksum differs')
    receipt=json.loads(previous.read_bytes())
    if (receipt.get('status')!='failed' or receipt.get('owned_containers_removed') is not True
            or receipt.get('original_baseline_free_bytes')!=ORIGINAL_FREE
            or receipt.get('original_local_input_bytes')!=ORIGINAL_LOCAL
            or receipt.get('production_registration') is not False or receipt.get('orders')!=0):
        raise ValueError('previous service failure scope/baseline differs')
    peak=max(receipt['historical_peak_extra_bytes'],*(s['extra_bytes'] for s in receipt['storage_samples']))
    if peak<3899401913: raise ValueError('previous service failure peak lost')
    return manifest,peak


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle-root',type=Path,required=True)
    parser.add_argument('--image-admission',type=Path,required=True)
    parser.add_argument('--couch-admission',type=Path,required=True)
    parser.add_argument('--expected-manifest-sha256',required=True)
    parser.add_argument('--packet-root',type=Path,help='Reuse an unchanged sealed source packet from a sibling runner patch')
    parser.add_argument('--expected-runner-sha256',help='Independent runner hash required for a sibling patch')
    parser.add_argument('--preflight-only',action='store_true',help='Verify original source/receipts only; no Docker operation')
    parser.add_argument('--service-patch-root',type=Path)
    parser.add_argument('--expected-service-patch-manifest-sha256')
    parser.add_argument('--previous-result',type=Path)
    args=parser.parse_args()
    if platform.system()!='Windows' or socket.gethostname().casefold()!='leomax': parser.error('LeoMax Windows only')
    sys.dont_write_bytecode=True
    root=args.bundle_root.resolve(strict=True);accounting=root.parent;runner=Path(__file__).resolve()
    packet=(args.packet_root or runner.parent).resolve(strict=True)
    if args.expected_runner_sha256:
        if hash_file(runner)!=args.expected_runner_sha256: parser.error('independent runner checksum differs')
    elif packet!=runner.parent:
        parser.error('sibling runner patch requires --expected-runner-sha256')
    paths=(packet,runner.parent,args.image_admission.resolve(strict=True),args.couch_admission.resolve(strict=True))
    if not all(p.is_relative_to(accounting) for p in paths): parser.error('all inputs must remain under original Acceptance root')
    if any(c in str(accounting)+str(packet) for c in ',\r\n'): parser.error('unsafe mount path')
    manifest=verify_packet(packet,args.expected_manifest_sha256)
    service_patch=args.service_patch_root.resolve(strict=True) if args.service_patch_root else None
    service_history=HISTORICAL_PEAK
    if service_patch is not None:
        if (not args.expected_service_patch_manifest_sha256 or not args.previous_result
                or not service_patch.is_relative_to(accounting) or service_patch==packet
                or service_patch.is_relative_to(packet) or packet.is_relative_to(service_patch)
                or not args.previous_result.resolve(strict=True).is_relative_to(accounting)):
            parser.error('separate counted service patch and original failure receipt required')
        patch_manifest,service_history=verify_service_patch(service_patch,args.expected_service_patch_manifest_sha256,
            args.expected_manifest_sha256,args.previous_result)
        for path in SOURCE_PATCHES:
            if not (packet/'source'/path).is_file(): raise ValueError('source overlay target absent from original packet')
    elif args.expected_service_patch_manifest_sha256 or args.previous_result:
        parser.error('service patch arguments must be supplied together')
    if hash_file(root/'bundle-manifest.json')!=ORIGINAL_MANIFEST_SHA:
        parser.error('sealed original bundle manifest checksum differs')
    images,couch,historical=verify_admissions(args.image_admission,args.couch_admission)
    historical=max(historical,service_history)
    sys.path.insert(0,str(root/'source'))
    from tests.benchmarks.run_leomax_phase1 import verify_bundle,admit_local_context
    verify_bundle(root)
    if args.preflight_only:
        print(json.dumps(dict(status='inputs-verified',queue_status=images['status'],couch_status=couch['status'],
            original_source_verified=True,source_revision=manifest['source_revision'],historical_peak_extra_bytes=historical,
            host_runner_sha256=hash_file(runner),service_patch_manifest_sha256=args.expected_service_patch_manifest_sha256,docker_operations=False,services_started=False)))
        return 0
    # Import only already verified source packet helpers; patch stays a sibling.
    sys.path.insert(0,str(packet))
    if service_patch is not None: sys.path.insert(0,str(service_patch))
    from managed_job_containers import (RUNTIME,KEYCLOAK,RABBIT,COUCH,ROLES,COUCH_CONFIG,
        identity_command,keycloak_command,rabbit_command,couch_command,runtime_command,validate,base)
    from admit_leomax_queue_images import validate_image
    context=subprocess.check_output(['docker','context','show'],text=True).strip()
    endpoint=json.loads(subprocess.check_output(['docker','context','inspect',context,'--format','{{json .Endpoints.docker.Host}}'],text=True))
    admit_local_context(endpoint,os.environ)
    prefix=['docker','--context',context]
    def docker(*parts,timeout=30):
        result=subprocess.run([*prefix,*parts],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout)
        if result.returncode: raise RuntimeError('Docker operation failed: '+' '.join(parts[:2]))
        return result.stdout.strip()
    if docker('ps','--all','--quiet'): parser.error('dedicated empty daemon required; existing containers untouched')
    runtime,=json.loads(docker('image','inspect',RUNTIME))
    labels=runtime['Config'].get('Labels') or {}
    if runtime['Id']!=RUNTIME or runtime['Os']!='linux' or runtime['Architecture']!='amd64': raise ValueError('runtime immutable identity differs')
    # Exact original vendor pins are also sealed in the transferred source packet.
    for name,pin in manifest['native_labels'].items():
        if labels.get(name)!=pin: raise ValueError('runtime native dependency pin differs')
    for candidate in images['candidates']:
        value,=json.loads(docker('image','inspect',candidate['reference']))
        validate_image(value,candidate,images['verified_images'][candidate['role']]['registry_proof'])
    value,=json.loads(docker('image','inspect',COUCH))
    validate_image(value,couch['candidate'],couch['verified_image']['registry_proof'])
    image_ids={ref:json.loads(docker('image','inspect',ref))[0]['Id'] for ref in (RUNTIME,KEYCLOAK,RABBIT,COUCH)}
    # Docker containerd/classic may expose manifest or config in container.Image;
    # both must be bound by the already checksum-verified admission proof.
    container_ids={RUNTIME:{RUNTIME}}
    for candidate in images['candidates']:
        proof=images['verified_images'][candidate['role']]['registry_proof']
        container_ids[candidate['reference']]={proof['manifest_digest'],proof['config_digest']}
    proof=couch['verified_image']['registry_proof']
    container_ids[COUCH]={proof['manifest_digest'],proof['config_digest']}
    state=accounting/('tr443-managed-job-'+uuid.uuid4().hex[:10]);state.mkdir()
    names={role:'tr443-managed-'+role+'-'+uuid.uuid4().hex[:8] for role in ('monitor','keycloak','rabbit','couch','runtime')}
    created=[];sample_count=0;cookie=secrets.token_hex(32)
    report=dict(status='failed',operation='isolated-normal-manager-job-chain',source_revision=manifest['source_revision'],
        original_baseline_free_bytes=ORIGINAL_FREE,original_local_input_bytes=ORIGINAL_LOCAL,
        historical_peak_extra_bytes=historical,storage_samples=[],containers={},orders=0,production_registration=False,
        built=False,pulled=False,host_runner_sha256=hash_file(runner),
        service_patch_manifest_sha256=args.expected_service_patch_manifest_sha256,
        application_source_patches=({p:patch_manifest['files']['source/'+p] for p in SOURCE_PATCHES} if service_patch is not None else {}),
        previous_result_sha256=SERVICE_FAILURE_SHA if service_patch is not None else None,couch_image_admission_sha256=COUCH_SHA,image_admission_sha256=IMAGES_SHA)
    def inspect(name): return json.loads(docker('inspect',name))[0]
    def sample(prospective=0):
        nonlocal historical,sample_count
        free=int(docker('exec',names['monitor'],'df','-Pk','/').splitlines()[-1].split()[3])*1024
        local=tree_bytes(accounting)
        charge=admit(free,local,historical,prospective)
        if min(shutil.disk_usage(accounting).free,shutil.disk_usage(Path.home()).free)<RESERVE:
            raise ValueError('Windows storage reserve exhausted')
        if tree_bytes(state)>STATE_CAP: raise ValueError('owned state/log budget exceeded')
        historical=max(historical,charge);sample_count+=1
        report['storage_samples'].append(dict(extra_bytes=charge,docker_available_bytes=free,local_bytes=local))
        report['historical_peak_extra_bytes']=historical
    def create(command,role,image,*,anchor='',mounts=(),user=None):
        name=command[command.index('--name')+1]
        docker(*command);created.append(name)
        limits=validate(inspect(name),role,anchor_id=anchor,expected_image=container_ids[image],expected_mounts=mounts,expected_user=user)
        report['containers'][role]=dict(name=name,image=image_ids[image],limits=limits)
        docker('start',name)
        return inspect(name)['Id']
    def alive(name):
        current=inspect(name)
        if not current['State']['Running']: raise RuntimeError('isolated service exited: '+name.split('-')[2])
        return current
    def metrics(name,role):
        value=inspect(name)
        if value['State']['Running']:
            fields=docker('exec',name,'/bin/sh','-ec',
                'cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.swap.max; cat /sys/fs/cgroup/memory.events').splitlines()
            peak,maximum,swap=map(int,fields[:3]);events=dict(line.split() for line in fields[3:])
            if maximum!=ROLES[role][0]*1024**2 or swap!=0 or int(events.get('oom_kill',0)) or value['State']['OOMKilled']:
                raise ValueError('actual cgroup resource boundary/OOM differs')
            return dict(memory_peak_bytes=peak,memory_max_bytes=maximum,memory_swap_max_bytes=swap,oom_kill=int(events.get('oom_kill',0)))
        if value['State']['OOMKilled']: raise ValueError('isolated service OOMKilled')
        return dict(exit_code=value['State']['ExitCode'],oom_killed=False)
    try:
        create(base(names['monitor'],'monitor')+['--entrypoint=/bin/sh',RUNTIME,'-c','sleep 86400'],'monitor',RUNTIME)
        sample(PROSPECTIVE)
        identities={}
        for image,account in ((RABBIT,'rabbitmq'),(COUCH,'couchdb')):
            name='tr443-managed-lookup-'+uuid.uuid4().hex[:8]
            create(identity_command(name,image,account),'lookup',image,user='65534:65534')
            end=time.monotonic()+15
            while inspect(name)['State']['Running']:
                sample()
                if time.monotonic()>end: raise TimeoutError('account lookup timed out')
                time.sleep(.2)
            if inspect(name)['State']['ExitCode']: raise ValueError('service account lookup failed')
            rows=docker('logs',name).splitlines()
            if len(rows)!=2 or any(not x.isascii() or not x.isdecimal() or not 0<int(x)<2**31 for x in rows):
                raise ValueError('service account is not a measured non-root uid/gid')
            identities[account]=tuple(map(int,rows));docker('rm',name);created.remove(name)
        report['service_accounts']={key:list(value) for key,value in identities.items()}
        couch_root=state/'couch';couch_root.mkdir()
        (couch_root/'acceptance.ini').write_text(COUCH_CONFIG)
        (couch_root/'erlang-cookie').write_text(cookie+'\n')
        anchor=create(keycloak_command(names['keycloak'],service_patch or packet),'keycloak',KEYCLOAK,mounts=(('/opt/keycloak/data',False),),user='1000:0')
        uid,gid=identities['rabbitmq']
        create(rabbit_command(names['rabbit'],anchor,uid,gid),'rabbit',RABBIT,anchor=anchor,user=f'{uid}:{gid}')
        uid,gid=identities['couchdb']
        create(couch_command(names['couch'],anchor,packet,state,uid,gid),'couch',COUCH,anchor=anchor,
            mounts=(('/opt/couchdb/data',True),),user=f'{uid}:{gid}')
        mounts=(('/data-io',False),('/shared-cache',True))
        if service_patch is not None:
            (state/'service-patch').mkdir()  # existing target beneath the owned RW bind; root stays readonly
            mounts+=(('/shared-cache/service-patch',False),)
            mounts+=tuple(('/data-io/source/'+p,False) for p in SOURCE_PATCHES)
        create(runtime_command(names['runtime'],anchor,packet,state,service_patch),'runtime',RUNTIME,anchor=anchor,
            mounts=mounts)
        restarted=False;deadline=time.monotonic()+600
        while time.monotonic()<deadline:
            for role in ('keycloak','rabbit','couch'): alive(names[role])
            current=inspect(names['runtime'])
            sample()
            if (state/'producer-complete.json').is_file() and not restarted:
                report['couch_before_restart']=metrics(names['couch'],'couch')
                before=inspect(names['couch'])['State']['StartedAt']
                docker('stop','--time','15',names['couch']);docker('start',names['couch'])
                after=alive(names['couch'])['State']['StartedAt']
                if after==before: raise ValueError('owned CouchDB did not restart')
                (state/'couch-restarted.json').write_text(json.dumps(dict(before=before,after=after)))
                restarted=True
            if not current['State']['Running']:
                if current['State']['ExitCode']!=0: raise RuntimeError('isolated whole-chain runtime failed; inspect retained logs')
                break
            time.sleep(2)
        else: raise TimeoutError('whole-chain deadline exceeded')
        if not restarted: raise ValueError('whole-chain producer never reached restart stage')
        probe=json.loads((state/'managed-job.json').read_text())
        if (probe.get('status')!='passed' or not all(probe.get(key) for key in
            ('actual_manager_http_runs','actual_amqp','actual_rust','actual_keycloak','actual_couchdb','worker_stopped_before_read'))
                or probe.get('orders')!=0 or probe.get('production_registered') is not False
                or probe.get('memory_max_bytes')!=2048*1024**2 or probe.get('memory_swap_max_bytes')!=0
                or probe.get('memory_swap_current_bytes')!=0 or probe.get('memory_events',{}).get('oom_kill',1)!=0):
            raise ValueError('not a qualified whole-chain receipt')
        report['probe']=probe
        report['metrics']={role:metrics(names[role],role) for role in ('keycloak','rabbit','couch','runtime')}
        sample();report['status']='passed'
    except Exception as exc:
        report['error_type']=type(exc).__name__
        print('FAILED:',type(exc).__name__,str(exc),flush=True)
    finally:
        for role in ('runtime','couch','rabbit','keycloak'):
            name=names[role]
            if name not in created: continue
            try:
                result=subprocess.run([*prefix,'logs','--tail','500',name],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=15)
                if result.returncode: raise RuntimeError('owned log collection failed')
                log=(result.stdout+'\n'+result.stderr).replace(cookie,'[redacted]')
                # Dummy credentials still do not belong in collected logs.
                for secret in ('isolated-couch-fixture-only','isolated-fixture-only-not-a-production-credential','isolated-directory-fixture-only'):
                    log=log.replace(secret,'[redacted]')
                (state/(role+'.docker.log')).write_text(log,encoding='utf-8')
            except Exception: report['log_collection_failed']=True
        errors=[]
        for name in reversed(created):
            try: docker('rm','--force',name)
            except Exception: errors.append(name)
        if errors: report['status']='failed';report['cleanup_failed']=True
        report['owned_containers_removed']=not errors
        if (state/'managed-job.json').is_file(): report['probe']=json.loads((state/'managed-job.json').read_text())
        (state/'result.json').write_text(json.dumps(report,indent=2))
        print('Receipt:',state/'result.json',flush=True)
    return 0 if report['status']=='passed' else 1


if __name__=='__main__':
    raise SystemExit(main())
