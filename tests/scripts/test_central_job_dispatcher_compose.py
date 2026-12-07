"""The central dispatcher contract cannot accidentally launch a test topology."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_central_dispatcher_is_bounded_existing_image_only():
    document = yaml.safe_load((ROOT / 'deploy/docker/job-dispatch/compose.dispatcher.yaml').read_text())
    assert set(document['services']) == {'dispatcher'}
    service = document['services']['dispatcher']
    assert service['command'] == ['python', '-m', 'server.jobs.dispatch.service']
    assert service['entrypoint'] == [] and service['pull_policy'] == 'never'
    assert not set(service).intersection({'build', 'ports', 'privileged', 'network_mode'})
    assert service['user'].startswith('${TR_CONTROL_RUNTIME_USER:?')
    assert service['read_only'] is True
    assert service['mem_limit'] == service['memswap_limit'] == '256m'
    assert service['cpus'] == 0.5 and service['pids_limit'] == 64
    assert service['tmpfs'] == ['/tmp:rw,size=16m,mode=1777']
    assert service['cap_drop'] == ['ALL']
    assert service['security_opt'] == ['no-new-privileges:true']
    assert document['networks']['control']['external'] is True


def test_central_dispatcher_mounts_only_existing_job_db_parent():
    document = yaml.safe_load((ROOT / 'deploy/docker/job-dispatch/compose.dispatcher.yaml').read_text())
    service = document['services']['dispatcher']
    assert len(service['volumes']) == 2
    mount = service['volumes'][0]
    assert mount['type'] == 'bind' and mount['target'] == '/control-jobs'
    assert mount['bind']['create_host_path'] is False
    settings = service['volumes'][1]
    assert settings['target'] == '/opt/factortester/.settings'
    assert settings['read_only'] is True and settings['bind']['create_host_path'] is False
    env = service['environment']
    assert env['FACTORTESTER_JOB_DB'].startswith('/control-jobs/${TR_CONTROL_JOB_DB_NAME:?')
    assert env['FACTORTESTER_BROKER_URL'].startswith('${TR_BROKER_URL:?')
    assert not any('SECRET' in key or 'PASSWORD' in key or 'OIDC' in key for key in env)
    assert 'TR_NODE_STATE_DIR' not in env
