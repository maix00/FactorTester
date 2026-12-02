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
PREVIOUS_SHA='4d0d51e774d047d9d696e5681ece42ace977a87c2fbe7672572cdf59d9ccb565'
LATEST_SHA='53ab6c08f1f9cc309029b6dc97cf7cc7df9df0f441a1a2f974ba68f2e1a21c91'
ORIGINAL_FREE=1020757929984
ORIGINAL_LOCAL=540163880
CAP=4*1024**3
RESERVE=256*1024**2


def admit(free, local, prospective=0):
    charge=max(0,ORIGINAL_FREE-free)+local
    if local<ORIGINAL_LOCAL or free<RESERVE or charge+prospective>CAP-RESERVE:
        raise ValueError('original cumulative budget/reserve cannot admit this probe')
    return charge


def rabbit_identity_command(name):
    # Query the already verified image's account database, not a guessed distro UID.
    # No broker, cookie, writable mount or privileged identity is needed here.
    return ['run','-d','--pull=never','--name',name,'--network=none','--read-only',
        '--user=65534:65534','--memory=32m','--memory-swap=32m','--cpus=0.1',
        '--pids-limit=16','--cap-drop=ALL','--security-opt=no-new-privileges',
        '--log-opt=max-size=1m','--log-opt=max-file=1','--entrypoint=/bin/sh',RABBIT,
        '-ec','id -u rabbitmq; id -g rabbitmq']


def parse_rabbit_identity(output):
    values=output.splitlines()
    if len(values)!=2 or any(not value.isascii() or not value.isdecimal() for value in values):
        raise ValueError('RabbitMQ image account lookup did not return numeric uid/gid')
    uid,gid=map(int,values)
    if not (0<uid<2**31 and 0<gid<2**31):
        raise ValueError('RabbitMQ must use a non-root image account')
    return uid,gid


def rabbit_command(name,uid,gid):
    uid,gid=parse_rabbit_identity(f'{uid}\n{gid}')
    return ['run','-d','--pull=never','--name',name,'--network=none','--read-only',
        f'--user={uid}:{gid}','--cap-drop=ALL',
        '--memory=512m','--memory-swap=512m','--cpus=0.5','--pids-limit=128',
        '--security-opt=no-new-privileges','--log-opt=max-size=1m','--log-opt=max-file=1',
        '--tmpfs',f'/var/lib/rabbitmq:rw,size=64m,uid={uid},gid={gid},mode=0700',
        '--tmpfs',f'/var/log/rabbitmq:rw,size=8m,uid={uid},gid={gid},mode=0700', '--tmpfs','/tmp:rw,size=32m,mode=1777',
        '-e','HOME=/var/lib/rabbitmq','-e','RABBITMQ_NODENAME=rabbit@localhost','-e','RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS=+S 2:2 +A 2', RABBIT]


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
    elif role=='identity':
        memory,cpus,networks=32*1024**2,100_000_000,{'none'}
    else:
        raise ValueError('unknown isolated container role')
    if (config.get('Memory')!=memory or config.get('MemorySwap')!=memory or
            config.get('NanoCpus')!=cpus or config.get('NetworkMode') not in networks or
            config.get('ReadonlyRootfs') is not True or config.get('Privileged') is not False or
            config.get('PidsLimit')!=(16 if role=='identity' else 128) or
            config.get('PortBindings')):
        raise ValueError('actual container resource/network boundary differs before start')
    return {key:config[key] for key in ('Memory','MemorySwap','NanoCpus','NetworkMode','ReadonlyRootfs','PidsLimit')}


def validate_rabbit_ownership(inspected,uid,gid):
    expected=rabbit_command('unused',uid,gid)
    mounts={expected[i+1].split(':',1)[0]:expected[i+1].split(':',1)[1]
            for i,value in enumerate(expected) if value=='--tmpfs'}
    if (inspected['Config'].get('User')!=f'{uid}:{gid}' or
            inspected['HostConfig'].get('Tmpfs')!=mounts or
            inspected['HostConfig'].get('CapDrop')!=['ALL']):
        raise ValueError('RabbitMQ account/tmpfs ownership differs before start')


def wait_rabbit_ready(docker,name,sample,timeout=90,clock=time.monotonic,sleep=time.sleep):
    end=clock()+timeout
    while clock()<end:
        sample()
        inspected,=json.loads(docker('inspect',name))
        state=inspected['State']
        if not state['Running'] or state.get('OOMKilled'):
            raise RuntimeError(f'isolated RabbitMQ exited before readiness (exit={state.get("ExitCode")}, OOM={state.get("OOMKilled",False)})')
        try:
            docker('exec',name,'rabbitmq-diagnostics','-q','-t','5','check_running')
            docker('exec',name,'rabbitmq-diagnostics','-q','-t','5','check_port_listener','5672')
            listeners=docker('exec',name,'rabbitmq-diagnostics','-q','-t','5','listeners')
            return dict(application_running=True,port=5672,listeners=listeners[:4096],
                        authenticated_amqp=False)
        except subprocess.CalledProcessError:
            sleep(1)
    raise TimeoutError('isolated RabbitMQ readiness timeout')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle-root',type=Path,required=True)
    p.add_argument('--image-admission',type=Path,required=True)
    p.add_argument('--previous-attempt',type=Path,required=True)
    p.add_argument('--latest-attempt',type=Path,required=True)
    p.add_argument('--expected-manifest-sha256',required=True)
    args=p.parse_args()
    if platform.system()!='Windows' or socket.gethostname().casefold()!='leomax': p.error('LeoMax Windows only')
    root=args.bundle_root.resolve(strict=True);accounting=root.parent
    package=Path(__file__).resolve().parent;passed=args.image_admission.resolve(strict=True)
    previous_path=args.previous_attempt.resolve(strict=True)
    latest_path=args.latest_attempt.resolve(strict=True)
    if any(not path.is_relative_to(accounting) for path in (package,passed,previous_path,latest_path)): p.error('all inputs must remain under original Acceptance accounting root')
    if any(c in str(package)+str(accounting) for c in ',\n\r'): p.error('unsafe mount path')
    if hashlib.sha256(passed.read_bytes()).hexdigest()!=ADMISSION_SHA: p.error('exact successful image admission receipt required')
    admission=json.loads(passed.read_text())
    if admission.get('status')!='images-verified' or admission.get('original_baseline_free_bytes')!=ORIGINAL_FREE: p.error('image admission/baseline mismatch')
    if hashlib.sha256(previous_path.read_bytes()).hexdigest()!=PREVIOUS_SHA: p.error('exact previous failed receipt required')
    previous=json.loads(previous_path.read_text())
    if hashlib.sha256(latest_path.read_bytes()).hexdigest()!=LATEST_SHA: p.error('exact latest failed receipt required')
    latest=json.loads(latest_path.read_text())
    if (previous.get('original_baseline_free_bytes')!=ORIGINAL_FREE or previous.get('original_local_input_bytes')!=ORIGINAL_LOCAL
            or previous.get('image')!=IMAGE or previous.get('rabbit')!=RABBIT or previous.get('status')!='failed'):
        p.error('previous attempt identity/baseline mismatch')
    if (latest.get('original_baseline_free_bytes')!=ORIGINAL_FREE or latest.get('original_local_input_bytes')!=ORIGINAL_LOCAL
            or latest.get('previous_attempt_sha256')!=PREVIOUS_SHA or latest.get('image')!=IMAGE
            or latest.get('rabbit')!=RABBIT or latest.get('status')!='failed'):
        p.error('latest attempt identity/baseline mismatch')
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
    identity='tr443-q-identity-'+suffix
    state=accounting/('tr443-queue-job-'+suffix);state.mkdir()
    report=dict(status='failed',image=IMAGE,rabbit=RABBIT,original_baseline_free_bytes=ORIGINAL_FREE,
                original_local_input_bytes=ORIGINAL_LOCAL,storage_samples=[],production_registered=False,
                keycloak_tested=False,couchdb_tested=False,services_started=False,
                previous_attempt_sha256=PREVIOUS_SHA,
                latest_attempt_sha256=LATEST_SHA,
                historical_peak_extra_bytes=max(s['extra_bytes'] for receipt in (admission,previous,latest) for s in receipt['storage_samples']))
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
        if role=='rabbit': validate_rabbit_ownership(inspected,report['rabbit_account']['uid'],report['rabbit_account']['gid'])
        if role=='identity' and (inspected['Config'].get('User')!='65534:65534' or inspected['HostConfig'].get('CapDrop')!=['ALL']):
            raise ValueError('image account lookup must be unprivileged before start')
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
        create_and_start(rabbit_identity_command(identity),'identity')
        end=time.monotonic()+15
        while time.monotonic()<end:
            sample()
            inspected,=json.loads(docker('inspect',identity))
            if not inspected['State']['Running']: break
            time.sleep(.1)
        else: raise TimeoutError('RabbitMQ image account lookup timeout')
        if inspected['State']['ExitCode']!=0 or inspected['State'].get('OOMKilled'):
            raise RuntimeError('RabbitMQ image account lookup failed')
        uid,gid=parse_rabbit_identity(docker('logs',identity))
        report['rabbit_account']=dict(uid=uid,gid=gid)
        docker('rm',identity);created.remove(identity)
        create_and_start(rabbit_command(rabbit,uid,gid),'rabbit');report['services_started']=True
        report['broker_listener_readiness']=wait_rabbit_ready(docker,rabbit,sample)
        create_and_start(probe_command(probe,rabbit,package,state),'probe')
        end=time.monotonic()+150
        while time.monotonic()<end:
            sample()
            broker,=json.loads(docker('inspect',rabbit))
            if not broker['State']['Running'] or broker['State'].get('OOMKilled'):
                raise RuntimeError('isolated RabbitMQ exited during AMQP/Job probe')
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
        for name in (probe,rabbit,identity):
            if name in created:
                try:
                    inspected,=json.loads(docker('inspect',name))
                    report.setdefault('final_container_states',{})[name]=inspected['State']
                    log=subprocess.run([*prefix,'logs','--tail','200',name],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=30)
                    (state/(name+'.log')).write_text(log.stdout,encoding='utf-8')
                except Exception: report.setdefault('log_errors',[]).append(name)
        for name in reversed(created):
            try: docker('rm','-f',name)
            except Exception: report.setdefault('cleanup_errors',[]).append(name)
        (state/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print('Queue Job receipt:',state/'result.json',flush=True)


if __name__=='__main__': main()
