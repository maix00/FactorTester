"""Normal selected-list publication contract with an actual delayed TCP listener.

Uses the existing route-only identity/gateway seams; this is not live OIDC/E2E.
"""
import json
import socket
from urllib.error import HTTPError
from urllib.request import Request,urlopen
import pytest
from tests.scripts.test_worktree_manager_client_app import authenticated_state,running_manager
from server.manager.domain.federation import ServiceRoute
from server.manager.http.gateway import GatewayResponse


def test_manager_selected_jobs_wait_for_actual_published_listener(tmp_path):
    state=authenticated_state(tmp_path)
    state.server_id='isolated-manager'
    selected=[]
    def route_for(**kwargs):
        selected.append(kwargs)
        return ServiceRoute(server_id=state.server_id,role='feat',branch='isolated',revision='fixture',port=state.fixed_port)
    state.route_for=route_for
    state.route_request=lambda *args,**kwargs:GatewayResponse(200,b'{"success":true,"jobs":[]}','application/json')
    with socket.socket() as backend:
        backend.bind(('127.0.0.1',0));state.fixed_port=backend.getsockname()[1]
        with running_manager(state) as manager:
            def get(path):return urlopen(Request(manager+path,headers={'Authorization':'Bearer user-token'}),timeout=3)
            query=f'/api/jobs?port={state.fixed_port}&server_id=isolated-manager&scope=mine'
            with get('/api/jobs/ports') as response:assert json.loads(response.read())['ports']==[]
            with pytest.raises(HTTPError) as error:get(query)
            assert error.value.code==400
            assert json.loads(error.value.read())['error']=='port is not an active service published by this server'
            backend.listen(16)
            with get('/api/jobs/ports') as response:assert json.loads(response.read())['ports']==[state.fixed_port]
            with get(query) as response:assert json.loads(response.read())=={'success':True,'jobs':[],'port':state.fixed_port}
    assert selected[0]['server_id']=='isolated-manager' and selected[0]['port']==state.fixed_port
