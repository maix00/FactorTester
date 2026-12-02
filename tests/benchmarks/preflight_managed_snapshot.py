"""Offline constructor preflight, not a substitute for real authenticated E2E."""
from pathlib import Path
import os
import subprocess
import sys


def preflight(packet,state,revision):
    packet=Path(packet).resolve();state=Path(state).resolve();state.mkdir(parents=True,exist_ok=True)
    env={'PATH':os.environ['PATH'],'HOME':str(state),'PYTHONPATH':str(packet/'source'),
         'PYTHONDONTWRITEBYTECODE':'1','MPLCONFIGDIR':str(state/'mpl'),'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1',
         'GTHT_SOURCE_REVISION':revision,'FACTORTESTER_PUBLIC_SERVER':'0','FACTORTESTER_SERVER_ID':'isolated-manager',
         'FACTORTESTER_MANAGED_ORGANIZATIONS':'isolated-org'}
    code='''import sys,json
from pathlib import Path
def no_network(event,args):
    if event=='socket.connect': raise RuntimeError('offline constructor preflight prohibits network')
sys.addaudithook(no_network)
from server.manager.runtime import ManagerState
from server import create_app
app=create_app()
root=Path.cwd()
state=ManagerState(root,sys.executable,data_root=Path(sys.argv[1])/'data',state_root=Path(sys.argv[1])/'manager',server_id='isolated-manager',fixed_port=8000,fixed_branch='isolated',fixed_source=root)
print(json.dumps({'manager_constructor':True,'api_factory':True,'routes':len(app.url_map._rules)}))
'''
    return subprocess.run([sys.executable,'-c',code,str(state)],cwd=packet/'source',env=env,capture_output=True,text=True,timeout=35)
