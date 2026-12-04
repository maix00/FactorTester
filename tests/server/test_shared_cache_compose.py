"""Static deployment contracts, not running-container memory measurements."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _service(project, name):
    path = ROOT/'deploy/docker'/project/('compose.market.yaml' if project == 'execution-node' and name == 'market' else 'compose.yaml')
    return yaml.safe_load(path.read_text())['services'][name]


def _backing_cache_path(service):
    cache = service['environment']['TR_SHARED_DATA_CACHE_ROOT']
    matches = []
    for volume in service['volumes']:
        if isinstance(volume,str):
            source,target = volume.rsplit(':',1)
        else:
            source,target = volume.get('source',''),volume['target']
        if cache == target or cache.startswith(target+'/'):
            matches.append((len(target),source+cache[len(target):]))
    assert matches, 'cache must be backed by an existing shared host mount'
    return max(matches)[1]


def test_manager_and_worker_cache_backing_identity_and_policy_match():
    services = [_service('factortester-public','factortester-public'),
                _service('factortester-server','manager')]
    services += [_service('job-dispatch',name)
                 for name in ['dispatcher','worker-8000','worker-8001']]
    assert len({_backing_cache_path(service) for service in services}) == 1
    for key in ['FACTORTESTER_SERVER_ID','TR_EXECUTION_NODE_ID','TR_DATA_HOST_ROLE','TR_DATA_DEVICE_REF',
                'TR_SHARED_DATA_CACHE_BYTES','TR_SHARED_DATA_ENTRY_BYTES','TR_DATA_QUERY_CONCURRENCY']:
        assert len({str(service['environment'][key]) for service in services}) == 1, key
    assert services[0]['environment']['TR_DATA_HOST_ROLE'] == 'server'


def test_node_and_cache_domain_are_not_manager_identity():
    for project, name in [('factortester-public', 'factortester-public'),
                          ('factortester-server', 'manager'),
                          ('job-dispatch', 'worker-8000')]:
        env = _service(project, name)['environment']
        assert 'TR_EXECUTION_NODE_ID:' in env['TR_EXECUTION_NODE_ID']
        assert 'TR_SHARED_STORAGE_ID:' in env['TR_DATA_DEVICE_REF']
        assert 'FACTORTESTER_SERVER_ID' not in env['TR_DATA_DEVICE_REF']


def test_standalone_execution_node_uses_owning_manager_cache_authority():
    compose = yaml.safe_load(
        (ROOT/'deploy/docker/execution-node/compose.yaml').read_text()
    )
    assert "market" not in compose["services"]
    for name in ('worker', 'market'):
        env = _service('execution-node', name)['environment']
        assert env['FACTORTESTER_SERVER_ID'] == '${TR_MANAGER_ID:?set owning Manager identity}'
        assert env['TR_DATA_DEVICE_REF'] == '${TR_SHARED_STORAGE_ID:?set actual kernel/storage domain}'
        assert env['TR_SHARED_DATA_CACHE_ROOT'] == '/shared-cache'


def test_execution_commands_do_not_inherit_the_application_manager_entrypoint():
    for name in ('worker', 'market', 'data-io'):
        service = _service('execution-node', name)
        assert service['entrypoint'] == []
        assert service['command'][0] == 'python'
