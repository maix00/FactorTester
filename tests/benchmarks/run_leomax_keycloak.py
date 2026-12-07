"""Resume-only Keycloak service identity probe; pinned images, no external network.

Original cumulative 4GiB budget and 256MiB reserve are mandatory. No image pull,
build, Manager/worker, production registration, human login or CouchDB startup.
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
if __package__:
    from .run_leomax_queue_job import IMAGE,ADMISSION_SHA,ORIGINAL_FREE,ORIGINAL_LOCAL,RESERVE,admit
else:
    from run_leomax_queue_job import IMAGE,ADMISSION_SHA,ORIGINAL_FREE,ORIGINAL_LOCAL,RESERVE,admit

KEYCLOAK='quay.io/keycloak/keycloak@sha256:3e1ac632e743660017b1e6bb4c3ffc800fd02c82cdd0db858cd03456a98a8dfc'
QUEUE_SHA='2093e073b56a9265b99f5ef8539ea2e7827febbd6e4421476b6bb9d4b197a2b1'
IDENTITY_FAILURE_SHA='3bb2b221d0504997344872408afdaaaf1c1c42b18cd35bc128ce495ffa2063e1'


def service_command(name,package):
    # A pristine pinned distribution is copied into RAM so first-start Quarkus
    # augmentation never mutates the readonly image or writes a host build cache.
    return ['run','-d','--pull=never','--name',name,'--network=none','--read-only',
        '--user=1000:0','--memory=2560m','--memory-swap=2560m','--cpus=1.4','--pids-limit=256',
        '--cap-drop=ALL','--security-opt=no-new-privileges','--log-opt=max-size=1m','--log-opt=max-file=1',
        '--tmpfs','/tmp:rw,exec,size=1024m,uid=1000,gid=0,mode=0700',
        '--mount',f'type=bind,src={package / "realm"},dst=/opt/keycloak/data,readonly',
        '-e','JAVA_OPTS_KC_HEAP=-Xms64m -Xmx512m -XX:MaxMetaspaceSize=256m',
        '--entrypoint=/bin/bash',KEYCLOAK,'-ec',
        'test -d /opt/keycloak/data; cp -R /opt/keycloak /tmp/keycloak; '
        'exec /tmp/keycloak/bin/kc.sh start-dev --import-realm --http-host=127.0.0.1 '
        '--http-port=8080 --hostname=http://127.0.0.1:8080 --cache=local']


def probe_command(name,service,package,state):
    return ['run','-d','--pull=never','--name',name,'--network=container:'+service,'--read-only',
        '--memory=1024m','--memory-swap=1024m','--cpus=0.5','--pids-limit=128',
        '--cap-drop=ALL','--security-opt=no-new-privileges','--log-opt=max-size=1m','--log-opt=max-file=1',
        '--tmpfs','/tmp:rw,size=32m,mode=1777','--workdir=/opt/factortester/app',
        '--mount',f'type=bind,src={package},dst=/data-io,readonly',
        '--mount',f'type=bind,src={state},dst=/shared-cache',
        '-e','PYTHONPATH=/data-io:/opt/factortester/app','-e','PYTHONDONTWRITEBYTECODE=1',
        '-e','NO_PROXY=127.0.0.1,localhost','-e','TR_MANAGER_ENDPOINT=',
        '-e','OPENBLAS_NUM_THREADS=1','-e','OMP_NUM_THREADS=1',
        '--entrypoint=python',IMAGE,'/data-io/leomax_keycloak_probe.py']


def validate_limits(inspected,role,service_id=None):
    config=inspected['HostConfig']
    memory,cpus,pids,net=(2560*1024**2,1_400_000_000,256,'none') if role=='service' else (1024**3,500_000_000,128,'container:'+str(service_id))
    if role not in {'service','probe'}: raise ValueError('unknown isolated role')
    if (config.get('Memory')!=memory or config.get('MemorySwap')!=memory or config.get('NanoCpus')!=cpus or
            config.get('PidsLimit')!=pids or config.get('NetworkMode')!=net or config.get('ReadonlyRootfs') is not True or
            config.get('Privileged') is not False or config.get('PortBindings') or config.get('CapDrop')!=['ALL']):
        raise ValueError('isolated identity resources/network differ before start')
    if role=='service':
        if inspected['Config'].get('User')!='1000:0' or config.get('Tmpfs')!={'/tmp':'rw,exec,size=1024m,uid=1000,gid=0,mode=0700'}:
            raise ValueError('Keycloak private RAM worktree ownership differs before start')
    return {k:config[k] for k in ('Memory','MemorySwap','NanoCpus','PidsLimit','NetworkMode','ReadonlyRootfs')}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle-root',type=Path,required=True)
    parser.add_argument('--image-admission',type=Path,required=True)
    parser.add_argument('--queue-pass',type=Path,required=True)
    parser.add_argument('--identity-failure',type=Path,required=True)
    parser.add_argument('--expected-manifest-sha256',required=True)
    args=parser.parse_args()
    if platform.system()!='Windows' or socket.gethostname().casefold()!='leomax': parser.error('LeoMax Windows only')
    root=args.bundle_root.resolve(strict=True);accounting=root.parent;package=Path(__file__).resolve().parent
    if any(not path.resolve(strict=True).is_relative_to(accounting) for path in (package,args.image_admission,args.queue_pass,args.identity_failure)):
        parser.error('all materials must stay under original Acceptance accounting root')
    if any(char in str(accounting)+str(package) for char in ',\r\n'): parser.error('unsafe mount path')
    for path,expected in ((args.image_admission,ADMISSION_SHA),(args.queue_pass,QUEUE_SHA),(args.identity_failure,IDENTITY_FAILURE_SHA),(package/'manifest.json',args.expected_manifest_sha256)):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected: parser.error('independent receipt/manifest checksum differs')
    admission=json.loads(args.image_admission.read_text());queue=json.loads(args.queue_pass.read_text())
    previous=json.loads(args.identity_failure.read_text())
    if (previous.get('status')!='failed' or previous.get('queue_receipt_sha256')!=QUEUE_SHA or
            previous.get('keycloak')!=KEYCLOAK or previous.get('image')!=IMAGE or
            previous.get('original_baseline_free_bytes')!=ORIGINAL_FREE or previous.get('original_local_input_bytes')!=ORIGINAL_LOCAL):
        parser.error('prior identity failure baseline/image differs')
    if queue.get('status')!='passed' or not queue.get('probe',{}).get('actual_amqp') or queue.get('original_baseline_free_bytes')!=ORIGINAL_FREE:
        parser.error('successful original-budget queue receipt required')
    manifest=json.loads((package/'manifest.json').read_text())
    for relative,digest in manifest['files'].items():
        path=(package/relative).resolve(strict=True)
        if not path.is_relative_to(package) or hashlib.sha256(path.read_bytes()).hexdigest()!=digest: parser.error('source-only package checksum differs')
    sys.dont_write_bytecode=True;sys.path.insert(0,str(root/'source'))
    from tests.benchmarks.run_leomax_phase1 import verify_bundle,tree_bytes,monitor_command,admit_local_context
    if hashlib.sha256((root/'bundle-manifest.json').read_bytes()).hexdigest()!='ac965b7c665ba712c37ec453dd577cbf08b0f3ea85a2ead5abc8a405bfd1245a':
        parser.error('original bundle checksum differs')
    verify_bundle(root)
    context=subprocess.check_output(['docker','context','show'],text=True).strip()
    endpoint=json.loads(subprocess.check_output(['docker','context','inspect',context,'--format','{{json .Endpoints.docker.Host}}'],text=True))
    admit_local_context(endpoint,os.environ);prefix=['docker','--context',context]
    def docker(*command): return subprocess.check_output([*prefix,*command],text=True,stderr=subprocess.PIPE,timeout=30).strip()
    for reference,role in ((KEYCLOAK,'keycloak'),(IMAGE,'runtime')):
        image,=json.loads(docker('image','inspect',reference))
        if image.get('Architecture')!='amd64' or image.get('Os')!='linux': raise ValueError('image platform differs')
        if role=='runtime':
            if image['Id']!=IMAGE or image['Config'].get('Labels',{}).get('org.traderesearch.runtime.role')!='isolated-execution-acceptance': raise ValueError('runtime identity differs')
        else:
            proof=admission['verified_images']['keycloak']['registry_proof']
            if (reference not in image.get('RepoDigests',[]) or image['Id'] not in {proof['manifest_digest'],proof['config_digest']}
                    or image['RootFS']['Layers']!=proof['diff_ids'] or image['Config'].get('User') not in {'1000','1000:0'}):
                raise ValueError('Keycloak manifest/config/rootfs/user differs')
    suffix=uuid.uuid4().hex[:10];monitor='tr443-k-monitor-'+suffix;service='tr443-k-service-'+suffix;probe='tr443-k-probe-'+suffix
    state=accounting/('tr443-keycloak-'+suffix);state.mkdir();created=[]
    report=dict(status='failed',queue_receipt_sha256=QUEUE_SHA,image=IMAGE,keycloak=KEYCLOAK,
        previous_identity_failure_sha256=IDENTITY_FAILURE_SHA,
        original_baseline_free_bytes=ORIGINAL_FREE,original_local_input_bytes=ORIGINAL_LOCAL,
        historical_peak_extra_bytes=max(max(s['extra_bytes'] for receipt in (queue,previous) for s in receipt['storage_samples']),queue['historical_peak_extra_bytes'],previous['historical_peak_extra_bytes']),
        storage_samples=[],production_registered=False,couchdb_tested=False,orders=0)
    def sample():
        free=int(docker('exec',monitor,'df','-Pk','/').splitlines()[-1].split()[3])*1024
        local=tree_bytes(accounting);charge=admit(free,local,64*1024**2)
        report['storage_samples'].append(dict(docker_available_bytes=free,local_accounted_bytes=local,extra_bytes=charge))
        if shutil.disk_usage(accounting).free<RESERVE or tree_bytes(state)>16*1024**2: raise ValueError('host reserve/output cap reached')
    def start(command,role,service_id=None):
        name=command[command.index('--name')+1];created.append(name);docker('create',*command[2:])
        inspected,=json.loads(docker('inspect',name))
        report.setdefault('prestart_limits',{})[role]=validate_limits(inspected,role,service_id)
        docker('start',name);return inspected['Id']
    try:
        created.append(monitor);docker(*monitor_command(monitor,IMAGE)[1:]);sample()
        service_id=start(service_command(service,package),'service')
        start(probe_command(probe,service,package,state),'probe',service_id)
        end=time.monotonic()+210
        while time.monotonic()<end:
            sample()
            server,=json.loads(docker('inspect',service));worker,=json.loads(docker('inspect',probe))
            if not server['State']['Running'] or server['State'].get('OOMKilled'): raise RuntimeError('Keycloak exited/OOM before identity acceptance')
            if not worker['State']['Running']: break
            time.sleep(.5)
        else: raise TimeoutError('isolated Keycloak identity probe timeout')
        if worker['State']['ExitCode']!=0 or worker['State'].get('OOMKilled'): raise RuntimeError('identity probe failed; inspect retained logs')
        result=json.loads((state/'identity.json').read_text())
        if result.get('status')!='passed' or not result.get('actual_keycloak'): raise ValueError('actual Keycloak receipt missing')
        report.update(status='passed',probe=result)
        for name in (service,probe):
            inspected,=json.loads(docker('inspect',name))
            report.setdefault('actual_states',{})[name]=inspected['State']
        # Read service cgroup through the live namespace, without dumping environment or secrets.
        metrics=docker('exec',service,'/bin/bash','-ec','for f in memory.peak memory.max memory.swap.max; do read -r v < /sys/fs/cgroup/$f; echo "$v"; done')
        report['service_cgroup']=dict(zip(('memory_peak','memory_max','swap_max'),map(int,metrics.splitlines())))
        if (report['service_cgroup']['memory_peak']>2560*1024**2 or report['service_cgroup']['memory_max']!=2560*1024**2
                or report['service_cgroup']['swap_max']!=0): raise ValueError('actual service memory boundary differs')
    except BaseException as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        for name in (service,probe):
            if name in created:
                try:
                    log=subprocess.run([*prefix,'logs','--tail','150',name],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=30)
                    (state/(name+'.log')).write_text(log.stdout,encoding='utf-8')
                except Exception: report.setdefault('log_errors',[]).append(name)
        for name in reversed(created):
            try: docker('rm','-f',name)
            except Exception: report.setdefault('cleanup_errors',[]).append(name)
        if report.get('cleanup_errors'): report['status']='failed'
        (state/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print('Isolated Keycloak receipt:',state/'result.json',flush=True)
        if report.get('cleanup_errors') and sys.exc_info()[0] is None:
            raise RuntimeError('owned identity containers were not all cleaned')


if __name__=='__main__': main()
