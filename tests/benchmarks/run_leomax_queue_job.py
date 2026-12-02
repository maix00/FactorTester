"""Resume-only isolated RabbitMQ/Job probe on the admitted LeoMax images.

No pulls/builds, ports, networks, production registration, Keycloak or CouchDB.
Rabbit runs network=none; the worker shares only its loopback network namespace.
Original cumulative storage baseline and reserve are never reset.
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

IMAGE='sha256:310e1081311478563faf80ee7ff5e2bc2f53c3d40bc057f3b786dc26fe65b757'
RABBIT='rabbitmq@sha256:9cfb7e92ae7d296aec4d1ae799e431209f7ed57d55f9c929d95667d0ccf1c920'
ADMISSION_SHA='addfa899cf5d4efd9371bee25aa41076cffcfa9ebeed6cfd7d182fa1a4c5129d'
ORIGINAL_FREE=1020757929984
ORIGINAL_LOCAL=540163880
CAP=4*1024**3
RESERVE=256*1024**2


def admit(free, local, prospective=0):
    charge=max(0,ORIGINAL_FREE-free)+local
    if local<ORIGINAL_LOCAL or free<RESERVE or charge+prospective>CAP-RESERVE:
        raise ValueError('original cumulative budget/reserve cannot admit this probe')
    return charge


def rabbit_command(name):
    return ['run','-d','--pull=never','--name',name,'--network=none','--read-only',
        '--memory=512m','--memory-swap=512m','--cpus=0.5','--pids-limit=128',
        '--security-opt=no-new-privileges','--log-opt=max-size=1m','--log-opt=max-file=1',
        '--tmpfs','/var/lib/rabbitmq:rw,size=64m,uid=999,gid=999,mode=0700',
        '--tmpfs','/var/log/rabbitmq:rw,size=8m,uid=999,gid=999', '--tmpfs','/tmp:rw,size=32m,mode=1777',
        '-e','RABBITMQ_NODENAME=rabbit@localhost','-e','RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS=+S 2:2 +A 2', RABBIT]


def probe_command(name,rabbit,package,state):
    return ['run','-d','--pull=never','--name',name,'--network=container:'+rabbit,'--read-only',
        '--memory=1024m','--memory-swap=1024m','--cpus=1.4','--pids-limit=128',
        '--cap-drop=ALL','--security-opt=no-new-privileges','--log-opt=max-size=1m','--log-opt=max-file=1',
        '--tmpfs','/tmp:rw,size=64m,mode=1777', '--workdir=/opt/factortester/app',
        '--mount',f'type=bind,src={package},dst=/data-io,readonly',
        '--mount',f'type=bind,src={state},dst=/shared-cache',
        '-e','PYTHONPATH=/data-io:/opt/factortester/app','-e','PYTHONDONTWRITEBYTECODE=1',
        '-e','TR_MANAGER_ENDPOINT=','-e','OPENBLAS_NUM_THREADS=1','-e','OMP_NUM_THREADS=1',
        '-e','RAYON_NUM_THREADS=1','--entrypoint=python',IMAGE,'/data-io/leomax_queue_job_probe.py']


def validate_container_limits(config, role, rabbit_name=None, rabbit_id=None):
    if role=='rabbit':
        memory,cpus,networks=512*1024**2,500_000_000,{'none'}
    elif role=='probe':
        memory,cpus=1024**3,1_400_000_000
        networks={'container:'+value for value in (rabbit_name,rabbit_id) if value}
    else:
        raise ValueError('unknown isolated container role')
    if (config.get('Memory')!=memory or config.get('MemorySwap')!=memory or
            config.get('NanoCpus')!=cpus or config.get('NetworkMode') not in networks or
            config.get('ReadonlyRootfs') is not True or config.get('Privileged') is not False or
            config.get('PidsLimit')!=128 or
            config.get('PortBindings')):
        raise ValueError('actual container resource/network boundary differs before start')
    return {key:config[key] for key in ('Memory','MemorySwap','NanoCpus','NetworkMode','ReadonlyRootfs','PidsLimit')}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle-root',type=Path,required=True)
    p.add_argument('--image-admission',type=Path,required=True)
    p.add_argument('--expected-manifest-sha256',required=True)
    args=p.parse_args()
    if platform.system()!='Windows' or socket.gethostname().casefold()!='leomax': p.error('LeoMax Windows only')
    root=args.bundle_root.resolve(strict=True);accounting=root.parent
    package=Path(__file__).resolve().parent;passed=args.image_admission.resolve(strict=True)
    if not package.is_relative_to(accounting) or not passed.is_relative_to(accounting): p.error('all inputs must remain under original Acceptance accounting root')
    if any(c in str(package)+str(accounting) for c in ',\n\r'): p.error('unsafe mount path')
    if hashlib.sha256(passed.read_bytes()).hexdigest()!=ADMISSION_SHA: p.error('exact successful image admission receipt required')
    admission=json.loads(passed.read_text())
    if admission.get('status')!='images-verified' or admission.get('original_baseline_free_bytes')!=ORIGINAL_FREE: p.error('image admission/baseline mismatch')
    if hashlib.sha256((package/'manifest.json').read_bytes()).hexdigest()!=args.expected_manifest_sha256: p.error('independently supplied probe manifest checksum mismatch')
    manifest=json.loads((package/'manifest.json').read_text())
    for relative,digest in manifest['files'].items():
        path=(package/relative).resolve(strict=True)
        if not path.is_relative_to(package) or hashlib.sha256(path.read_bytes()).hexdigest()!=digest: p.error('probe package checksum mismatch')
    sys.dont_write_bytecode=True;sys.path.insert(0,str(root/'source'))
    from tests.benchmarks.run_leomax_phase1 import verify_bundle,tree_bytes,monitor_command,admit_local_context
    if hashlib.sha256((root/'bundle-manifest.json').read_bytes()).hexdigest()!='ac965b7c665ba712c37ec453dd577cbf08b0f3ea85a2ead5abc8a405bfd1245a': p.error('original sealed bundle manifest differs')
    verify_bundle(root)
    context=subprocess.check_output(['docker','context','show'],text=True).strip()
    endpoint=json.loads(subprocess.check_output(['docker','context','inspect',context,'--format','{{json .Endpoints.docker.Host}}'],text=True))
    admit_local_context(endpoint,os.environ)
    prefix=['docker','--context',context]
    def docker(*args): return subprocess.check_output([*prefix,*args],text=True,stderr=subprocess.PIPE,timeout=30).strip()
    image,=json.loads(docker('image','inspect',IMAGE))
    labels=image['Config'].get('Labels',{})
    if image['Id']!=IMAGE or image['Architecture']!='amd64' or labels.get('org.traderesearch.runtime.role')!='isolated-execution-acceptance' or labels.get('org.opencontainers.image.revision')!='d91314c497b3499a5149d741079815fe19147b99': raise ValueError('runtime immutable identity/role mismatch')
    rabbit_image,=json.loads(docker('image','inspect',RABBIT))
    proof=admission['verified_images']['rabbitmq']['registry_proof']
    if (RABBIT not in rabbit_image.get('RepoDigests',[]) or rabbit_image.get('Architecture')!='amd64'
        or rabbit_image.get('Os')!='linux' or rabbit_image['Id'] not in {proof['manifest_digest'],proof['config_digest']}
        or rabbit_image['RootFS']['Layers']!=proof['diff_ids']): raise ValueError('RabbitMQ immutable manifest/config/rootfs mismatch')
    suffix=uuid.uuid4().hex[:10];monitor='tr443-q-monitor-'+suffix;rabbit='tr443-q-rabbit-'+suffix;probe='tr443-q-probe-'+suffix
    state=accounting/('tr443-queue-job-'+suffix);state.mkdir()
    report=dict(status='failed',image=IMAGE,rabbit=RABBIT,original_baseline_free_bytes=ORIGINAL_FREE,
                original_local_input_bytes=ORIGINAL_LOCAL,storage_samples=[],production_registered=False,
                keycloak_tested=False,couchdb_tested=False,services_started=False,
                historical_peak_extra_bytes=max(s['extra_bytes'] for s in admission['storage_samples']))
    created=[]
    def create_and_start(command,role):
        if command[:2]!=['run','-d']: raise ValueError('unexpected reviewed container command')
        name=command[command.index('--name')+1]
        created.append(name)
        docker('create',*command[2:])
        inspected,=json.loads(docker('inspect',name))
        rabbit_id=None
        if role=='probe':
            rabbit_inspect,=json.loads(docker('inspect',rabbit))
            rabbit_id=rabbit_inspect['Id']
        limits=validate_container_limits(inspected['HostConfig'],role,rabbit,rabbit_id)
        report.setdefault('prestart_limits',{})[role]=limits
        docker('start',name)
    def sample(prospective=0):
        free=int(docker('exec',monitor,'df','-Pk','/').splitlines()[-1].split()[3])*1024
        local=tree_bytes(accounting)
        charge=admit(free,local,prospective)
        report['storage_samples'].append(dict(docker_available_bytes=free,local_accounted_bytes=local,extra_bytes=charge))
        if shutil.disk_usage(accounting).free<RESERVE or tree_bytes(state)>16*1024**2: raise ValueError('host reserve/probe output budget reached')
    try:
        created.append(monitor);subprocess.check_output([*prefix,*monitor_command(monitor,IMAGE)[1:]],text=True,stderr=subprocess.PIPE,timeout=30)
        sample(64*1024**2)
        create_and_start(rabbit_command(rabbit),'rabbit');report['services_started']=True
        end=time.monotonic()+90
        while time.monotonic()<end:
            sample()
            try: docker('exec',rabbit,'rabbitmq-diagnostics','-q','ping');break
            except subprocess.CalledProcessError: time.sleep(1)
        else: raise TimeoutError('isolated RabbitMQ readiness timeout')
        create_and_start(probe_command(probe,rabbit,package,state),'probe')
        end=time.monotonic()+150
        while time.monotonic()<end:
            sample()
            inspected,=json.loads(docker('inspect',probe))
            if not inspected['State']['Running']: break
            time.sleep(.5)
        else: raise TimeoutError('queue Job probe timeout')
        report['probe_state']=inspected['State'];report['probe_limits']={k:inspected['HostConfig'][k] for k in ('Memory','MemorySwap','NanoCpus','NetworkMode','ReadonlyRootfs')}
        if inspected['State']['ExitCode']!=0 or inspected['State'].get('OOMKilled'): raise RuntimeError('queue probe failed; inspect preserved logs')
        result=json.loads((state/'probe.json').read_text())
        if result.get('status')!='passed' or not result.get('actual_amqp'): raise ValueError('actual queue receipt missing')
        report.update(status='passed',probe=result)
    except BaseException as exc:
        report['error']=str(exc)
        raise
    finally:
        for name in (probe,rabbit):
            if name in created:
                try:
                    log=subprocess.run([*prefix,'logs','--tail','200',name],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=30)
                    (state/(name+'.log')).write_text(log.stdout,encoding='utf-8')
                except Exception: report.setdefault('log_errors',[]).append(name)
        for name in reversed(created):
            try: docker('rm','-f',name)
            except Exception: report.setdefault('cleanup_errors',[]).append(name)
        (state/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print('Queue Job receipt:',state/'result.json',flush=True)


if __name__=='__main__': main()
