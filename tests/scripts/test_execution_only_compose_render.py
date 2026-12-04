"""Render real Compose config offline: no daemon, images, secrets or sockets."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[2]
DEPLOY=ROOT/'deploy/docker/execution-node'


@pytest.mark.parametrize('market,source',[(False,False),(True,False),(False,True)])
def test_compose_renders_without_market_credentials_and_without_daemon(tmp_path,market,source):
    docker=shutil.which('docker')
    if docker is None:pytest.skip('Docker Compose CLI not installed; no daemon needed')
    values={name:str(tmp_path/name.lower())for name in ('TR_NODE_DESCRIPTOR','TR_NODE_STATE_ROOT','TR_DATA_ROOT','TR_SHARED_CACHE_ROOT','TR_OIDC_SECRET_FILE','TR_NODE_RUNTIME_SETTINGS','TR_DATA_IO_SOCKET_ROOT','TR_NODE_CA_ROOT')}
    values.update(TR_EXECUTION_IMAGE='traderesearch-execution@sha256:'+'a'*64,TR_MANAGER_ENDPOINT='https://fixture.invalid',TR_MANAGER_ID='remote-main',TR_EXECUTION_NODE_ID='leomax-exec-01',TR_SHARED_STORAGE_ID='leomax-linux-test',TR_OIDC_ISSUER='https://fixture.invalid/realms/owned',TR_OIDC_CLIENT_ID='fixture-node',TR_BROKER_URL='amqps://fixture.invalid/owned',TR_CA_FILE_IN_CONTAINER='/run/trust/ca.pem')
    if source:values['TR_EXECUTION_SOURCE_ROOT']=str(tmp_path/'reviewed-source')
    if market:values.update(TR_MARKET_OIDC_CLIENT_ID='fixture-market',TR_MARKET_OIDC_AUDIENCE='fixture-market',TR_MARKET_OIDC_SECRET_FILE=str(tmp_path/'market-secret'))
    envfile=tmp_path/'fixture.env';envfile.write_text(''.join(f'{k}={v}\n'for k,v in values.items()))
    command=[docker,'compose','--project-directory',str(tmp_path),'--env-file',str(envfile),'-f',str(DEPLOY/'compose.yaml')]
    if market:command+=['-f',str(DEPLOY/'compose.market.yaml')]
    if source:command+=['-f',str(DEPLOY/'compose.source.yaml')]
    command+=['config','--format','json']
    env={k:v for k,v in os.environ.items()if not k.startswith(('TR_','FACTORTESTER_','GTHT_','COMPOSE_'))}
    env['DOCKER_HOST']='unix:///nonexistent/offline-render-only.sock'
    result=subprocess.run(command,capture_output=True,text=True,check=True,timeout=15,env=env)
    data=json.loads(result.stdout);services=data['services']
    assert set(services)==({'worker','data-io','market'}if market else {'worker','data-io'})
    for name in ('worker','data-io'):
        service=services[name];assert not service.get('ports')and service['read_only']
        assert service['mem_limit']==service['memswap_limit']
        assert next(v for v in service['volumes']if v['target']=='/data')['read_only']
        assert service['entrypoint']==[]
    assert sum(float(services[k]['cpus'])for k in ('worker','data-io'))==2
    assert services['worker']['command'][2:4]==['server.jobs.dispatch.node_cli','worker']
    trust=next(v for v in services['worker']['volumes']if v['target']=='/run/trust');assert trust['read_only']
    if source:
        for role in ('worker','data-io'):
            assert services[role]['working_dir']=='/data-io/source'
            mounts={v['target']:v for v in services[role]['volumes']}
            assert mounts['/data-io/source']['read_only']and mounts['/data-io/.settings']['read_only']
    if market:
        mounts={v['target']for v in services['market']['volumes']}
        assert '/run/secrets/market-oidc'in mounts and '/run/secrets/oidc'not in mounts



def test_node_settings_resolve_existing_nested_source_without_moving_data(monkeypatch):
    from tools.data.artifacts import storage
    value=json.loads((DEPLOY/'runtime.settings.example.json').read_bytes())
    monkeypatch.delenv('GTHT_SOURCE_DATA_DIR_LOCALCNFUTURES',raising=False)
    monkeypatch.setattr(storage,'load_runtime_settings',lambda:value)
    assert storage.source_data_root('LocalCNFutures').as_posix()=='/data/LocalCNFutures'
    from sources.LocalCNFutures.contract_files import resolve_contract_parquet_path
    assert resolve_contract_parquet_path(storage.source_data_root('LocalCNFutures')/'data_mink_product','CFFEX|F|T|2403').as_posix()=='/data/LocalCNFutures/data_mink_product/CFFEX_F_T_2403.parquet'
