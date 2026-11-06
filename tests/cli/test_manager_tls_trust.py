from tools.cli.manager.client import ManagerClient
from tools.cli.manager.config import ManagerConfig
from urllib.request import Request


def test_manager_reuses_only_endpoint_certificate_trust(monkeypatch):
    calls=[];context=object()
    monkeypatch.setattr('tools.cli.native_session.transfer_tls_context',lambda url,authority:calls.append((url,authority)) or context)
    opened=[]
    monkeypatch.setattr('tools.cli.manager.client.urlopen',lambda request,**kwargs:opened.append((request,kwargs)))
    client=ManagerClient(ManagerConfig.from_url('https://manager.example:7998'),token='manager-only')
    request=Request('https://manager.example:7997/capability',headers={'Authorization':'Bearer scoped-capability'})
    client._open(request,timeout=120)
    assert calls==[('https://manager.example:7997/capability','https://manager.example:7998')]
    assert opened[0][1]=={'timeout':120,'context':context}
    assert request.get_header('Authorization')=='Bearer scoped-capability'
    assert client.token=='manager-only'


def test_manager_artifact_download_uses_scoped_data_plane_certificate(monkeypatch, tmp_path):
    context=object(); calls=[]; downloads=[]
    access={'url':'https://manager.example:7997/v1/transfers/opaque/download',
            'bearer':'short-lived-capability','expected_size':8}
    artifact={'content_hash':'a'*64,'content_type':'application/json'}
    client=ManagerClient(ManagerConfig.from_url('https://manager.example:7998'),token='manager-only')
    monkeypatch.setattr(client,'_request',lambda *args,**kwargs:{'access':access,'artifact':artifact})
    monkeypatch.setattr('tools.cli.native_session.transfer_tls_context',
                        lambda url,authority:calls.append((url,authority)) or context)
    def download(value,destination,**kwargs):
        downloads.append((value,destination,kwargs))
        return {'path':str(destination),'size_bytes':8,'content_hash':'a'*64,'content_type':'application/json'}
    monkeypatch.setattr('tools.cli.capability_download.download_capability_to_path',download)

    client.artifact_download_to_path('job','strategy_analysis_source',tmp_path/'analysis.json')

    assert calls==[(access['url'],'https://manager.example:7998')]
    assert downloads[0][2]['tls_context'] is context
    assert downloads[0][2]['expected_sha256']=='a'*64
