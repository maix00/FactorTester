"""Pure Docker create contracts for the isolated whole-Job acceptance."""
from pathlib import Path

RUNTIME='sha256:310e1081311478563faf80ee7ff5e2bc2f53c3d40bc057f3b786dc26fe65b757'
KEYCLOAK='quay.io/keycloak/keycloak@sha256:3e1ac632e743660017b1e6bb4c3ffc800fd02c82cdd0db858cd03456a98a8dfc'
RABBIT='rabbitmq@sha256:9cfb7e92ae7d296aec4d1ae799e431209f7ed57d55f9c929d95667d0ccf1c920'
COUCH='couchdb@sha256:c0aacf2750f51cb7749472aa3be8acab3430b040494691fc81a786563d99921a'
ROLES={'keycloak':(2560,750_000_000,256),'rabbit':(512,250_000_000,128),
       'couch':(512,250_000_000,128),'runtime':(2048,650_000_000,256),'monitor':(32,100_000_000,16),
       'lookup':(32,100_000_000,16)}


def base(name,role,anchor=''):
    memory,cpu,pids=ROLES[role]
    network='none' if role in {'keycloak','monitor','lookup'} else 'container:'+anchor
    return ['create','--pull=never','--name',name,'--network='+network,'--read-only',
        f'--memory={memory}m',f'--memory-swap={memory}m',f'--cpus={cpu/1e9:g}',f'--pids-limit={pids}',
        '--cap-drop=ALL','--security-opt=no-new-privileges','--log-opt=max-size=1m','--log-opt=max-file=1']


def identity_command(name,image,account):
    if (image,account) not in {(RABBIT,'rabbitmq'),(COUCH,'couchdb')}: raise ValueError('unreviewed account lookup')
    return base(name,'lookup')+['--user=65534:65534','--entrypoint=/bin/sh',image,'-ec',f'id -u {account}; id -g {account}']


def keycloak_command(name,packet):
    return base(name,'keycloak')+['--user=1000:0','--tmpfs','/tmp:rw,exec,size=1024m,uid=1000,gid=0,mode=0700',
        '--mount',f'type=bind,src={packet / "realm"},dst=/opt/keycloak/data,readonly',
        '-e','JAVA_OPTS_KC_HEAP=-Xms64m -Xmx512m -XX:MaxMetaspaceSize=256m','--entrypoint=/bin/bash',KEYCLOAK,'-ec',
        'test -d /opt/keycloak/data; cp -R /opt/keycloak /tmp/keycloak; '
        'exec /tmp/keycloak/bin/kc.sh start-dev --import-realm --http-host=127.0.0.1 '
        '--http-port=8080 --hostname=http://127.0.0.1:8080 --cache=local']


def rabbit_command(name,anchor,uid,gid):
    return base(name,'rabbit',anchor)+[f'--user={uid}:{gid}',
        '--tmpfs',f'/var/lib/rabbitmq:rw,size=64m,uid={uid},gid={gid},mode=0700',
        '--tmpfs',f'/var/log/rabbitmq:rw,size=8m,uid={uid},gid={gid},mode=0700',
        '--tmpfs','/tmp:rw,size=32m,mode=1777','-e','HOME=/var/lib/rabbitmq',
        '-e','RABBITMQ_NODENAME=rabbit@localhost','-e','RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS=+S 2:2 +A 2',RABBIT]


def couch_command(name,anchor,packet,state,uid,gid):
    shell='''test -d /opt/couchdb/data; test -w /opt/couchdb/data
cp /opt/couchdb/data/acceptance.ini /opt/couchdb/etc/local.d/zz-acceptance.ini
args=/opt/couchdb/etc/local.d/acceptance-vm.args
: > "$args"
while IFS= read -r line || test -n "$line"; do
  case "$line" in -setcookie*|-name*|-sname*|+S*|+A*|+SDcpu*|+SDio*) ;; *) printf '%s\\n' "$line" >> "$args" ;; esac
done < /opt/couchdb/etc/vm.args
printf '%s\\n' '-name couchdb@127.0.0.1' '+S 2:2' '+A 2' '+SDcpu 1' '+SDio 1' >> "$args"
printf '%s ' '-setcookie' >> "$args"
cat /opt/couchdb/data/erlang-cookie >> "$args"
printf '\\n' >> "$args"
export COUCHDB_ARGS_FILE="$args"
exec /opt/couchdb/bin/couchdb'''
    return base(name,'couch',anchor)+[f'--user={uid}:{gid}','--ulimit','nofile=65536:65536',
        '--tmpfs',f'/opt/couchdb/etc/local.d:rw,size=2m,uid={uid},gid={gid},mode=0700',
        '--tmpfs','/tmp:rw,size=16m,mode=1777',
        '--mount',f'type=bind,src={state / "couch"},dst=/opt/couchdb/data',
        '-e','HOME=/opt/couchdb/data','--entrypoint=/bin/sh',COUCH,'-ec',shell]


def runtime_command(name,anchor,packet,state,service_patch=None):
    extra=[]
    patch_root='/shared-cache/service-patch'
    if service_patch is not None:
        extra=['--mount',f'type=bind,src={service_patch},dst={patch_root},readonly',
               '-e','TR_ISOLATED_SERVICE_PATCH_ROOT='+patch_root]
        for path in ('server/manager/http/service_selection.py','server/manager/http/job_proxy_routes.py',
                     'server/modules/research/research_jobs.py'):
            extra+=['--mount',f'type=bind,src={service_patch / "source" / path},dst=/data-io/source/{path},readonly']
    entry=patch_root+'/managed_job_probe.py' if service_patch is not None else '/data-io/managed_job_probe.py'
    return base(name,'runtime',anchor)+['--tmpfs','/tmp:rw,size=64m,mode=1777',
        '--workdir=/data-io/source','--mount',f'type=bind,src={packet},dst=/data-io,readonly',
        '--mount',f'type=bind,src={state},dst=/shared-cache']+extra+[
        '-e','PYTHONPATH=/data-io/source:/data-io:/shared-cache:/opt/factortester/app',
        '-e','PYTHONDONTWRITEBYTECODE=1','-e','OPENBLAS_NUM_THREADS=1','-e','OMP_NUM_THREADS=1',
        '-e','RAYON_NUM_THREADS=1','-e','NO_PROXY=127.0.0.1,localhost','-e','TR_MANAGER_ENDPOINT=',
        '--entrypoint=python',RUNTIME,entry]


def validate(value,role,*,anchor_id='',expected_image='',expected_mounts=(),expected_user=None):
    memory,cpu,pids=ROLES[role];host=value['HostConfig']
    allowed_images={expected_image} if isinstance(expected_image,str) else set(expected_image)
    network='none' if role in {'keycloak','monitor','lookup'} else 'container:'+anchor_id
    if (host.get('Memory')!=memory*1024**2 or host.get('MemorySwap')!=memory*1024**2
            or host.get('NanoCpus')!=cpu or host.get('PidsLimit')!=pids
            or host.get('ReadonlyRootfs') is not True or host.get('NetworkMode')!=network
            or host.get('Privileged') is not False or host.get('PortBindings') or host.get('CapDrop')!=['ALL']
            or host.get('SecurityOpt')!=['no-new-privileges'] or value.get('Image') not in allowed_images):
        raise ValueError('effective isolated container resources/image/network differ')
    if expected_user is not None and value['Config'].get('User')!=expected_user:
        raise ValueError('isolated service account differs')
    binds={(m['Destination'],bool(m['RW'])) for m in value.get('Mounts',[]) if m['Type']=='bind'}
    if binds!=set(expected_mounts): raise ValueError('effective bind mount set differs')
    if role=='couch' and host.get('Ulimits')!=[{'Name':'nofile','Hard':65536,'Soft':65536}]:
        raise ValueError('CouchDB file descriptor limit differs')
    return {key:host[key] for key in ('Memory','MemorySwap','NanoCpus','PidsLimit','ReadonlyRootfs','NetworkMode','Tmpfs') if key in host}


COUCH_CONFIG='''[couchdb]
single_node = true
max_dbs_open = 64
database_dir = /opt/couchdb/data/dbs
view_index_dir = /opt/couchdb/data/views
uri_file = /opt/couchdb/data/couch.uri
[cluster]
n = 1
q = 1
[chttpd]
bind_address = 127.0.0.1
port = 5984
require_valid_user = true
[admins]
isolated-backend = isolated-couch-fixture-only
[log]
writer = stderr
level = warning
'''
