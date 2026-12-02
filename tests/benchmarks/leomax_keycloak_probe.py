"""Actual isolated service identity, using the platform's live introspection path.

No human login, Manager admission/Job HTTP request or local JWT-only authority.
Tokens and synthetic secrets are never written to receipts/logs.
"""
from __future__ import annotations
import json
from pathlib import Path
import time
import urllib.error
import urllib.request

BASE='http://127.0.0.1:8080'
REALM='tr443-isolated'
CLIENT='isolated-probe'
SECRET='isolated-fixture-only-not-a-production-credential'
AUDIENCE='tr-manager'


def realm_definition():
    return dict(realm=REALM,enabled=True,sslRequired='none',registrationAllowed=False,
        accessTokenLifespan=120,clients=[dict(clientId=CLIENT,enabled=True,protocol='openid-connect',
            publicClient=False,secret=SECRET,serviceAccountsEnabled=True,standardFlowEnabled=False,fullScopeAllowed=False,
            implicitFlowEnabled=False,directAccessGrantsEnabled=False,
            defaultClientScopes=['basic','profile','roles'],protocolMappers=[
                dict(name='username',protocol='openid-connect',protocolMapper='oidc-usermodel-property-mapper',
                     config={'user.attribute':'username','claim.name':'preferred_username','jsonType.label':'String',
                             'access.token.claim':'true','introspection.token.claim':'true'}),
                dict(name='audience',protocol='openid-connect',protocolMapper='oidc-audience-mapper',
                     config={'included.custom.audience':AUDIENCE,'access.token.claim':'true','introspection.token.claim':'true'}),
                # The real introspector must itself be an intended recipient.
                # Separate mappers: Keycloak's client audience takes precedence
                # over custom audience when both are supplied in one mapper.
                dict(name='introspector-audience',protocol='openid-connect',protocolMapper='oidc-audience-mapper',
                     config={'included.client.audience':CLIENT,'access.token.claim':'true','introspection.token.claim':'true'})])])


def discovery(timeout=180,clock=time.monotonic,sleep=time.sleep,opener=urllib.request.urlopen):
    end=clock()+timeout
    while clock()<end:
        try:
            with opener(f'{BASE}/realms/{REALM}/.well-known/openid-configuration',timeout=min(3,max(.01,end-clock()))) as response:
                result=json.loads(response.read(64*1024+1))
            if result.get('issuer')!=f'{BASE}/realms/{REALM}': raise ValueError('isolated issuer mismatch')
            if result.get('token_endpoint')!=f'{BASE}/realms/{REALM}/protocol/openid-connect/token': raise ValueError('isolated token endpoint mismatch')
            return result
        except urllib.error.HTTPError as exc:
            if exc.code not in {404,503}: raise
        except (urllib.error.URLError,TimeoutError,ConnectionError): pass
        left=end-clock()
        if left>0: sleep(min(.5,left))
    raise TimeoutError('isolated Keycloak realm discovery readiness timeout')


def verify_identity(client,verifier_factory):
    token=str(client.client_credentials().get('access_token') or '')
    if not token: raise ValueError('Keycloak did not issue an access token')
    issuer=f'{BASE}/realms/{REALM}'
    verifier=verifier_factory(client,issuer=issuer,audience=AUDIENCE)
    claims=client.introspect(token)
    if claims.get('active') is not True: raise ValueError('issued token not active')
    audiences=claims.get('aud',[])
    if isinstance(audiences,str): audiences=[audiences]
    if not isinstance(audiences,list) or not {CLIENT,AUDIENCE}.issubset(audiences):
        raise ValueError('issued token missing declared resource/introspector audiences')
    session=verifier.session(token,use_cache=False,fail_on_unavailable=True)
    if not session or session['keycloak_issuer']!=issuer or not session['keycloak_subject']:
        raise ValueError('platform live session verification failed')
    for wrong in (dict(issuer=issuer+'/wrong',audience=AUDIENCE),dict(issuer=issuer,audience='not-the-audience')):
        if verifier_factory(client,**wrong).session(token,use_cache=False,fail_on_unavailable=True) is not None:
            raise ValueError('platform accepted an incorrect issuer/audience')
    pieces=token.split('.')
    if len(pieces)!=3 or not pieces[-1]: raise ValueError('expected signed access token')
    pieces[-1]=('A' if pieces[-1][0]!='A' else 'B')+pieces[-1][1:]
    tampered='.'.join(pieces)
    if client.introspect(tampered).get('active') is True:
        raise ValueError('Keycloak accepted tampered token')
    if verifier.session(tampered,use_cache=False,fail_on_unavailable=True) is not None:
        raise ValueError('platform accepted tampered token')
    # No token, secret, username or complete claims are retained.
    return dict(active_introspection=True,platform_live_session=True,issuer=issuer,
                audience=AUDIENCE,introspecting_client_in_audience=True,subject_present=True,wrong_issuer_rejected=True,
                wrong_audience_rejected=True,tampered_token_rejected=True)


def main():
    from server.identity.keycloak import ServiceOIDCClient
    from server.identity.user_session import UserSessionVerifier
    started=time.monotonic();discovery()
    client=ServiceOIDCClient(BASE,REALM,CLIENT,client_secret=SECRET,timeout=3)
    result=verify_identity(client,UserSessionVerifier)
    try:
        ServiceOIDCClient(BASE,REALM,CLIENT,client_secret='deliberately-wrong',timeout=3).client_credentials()
    except urllib.error.HTTPError as exc:
        if exc.code not in {400,401}: raise
        error=json.loads(exc.read(8192))
        if error.get('error') not in {'invalid_client','unauthorized_client'}:
            raise ValueError('wrong secret failed for an unrelated reason') from None
    else: raise ValueError('Keycloak accepted an incorrect service credential')
    result.update(status='passed',actual_keycloak=True,wrong_client_secret_rejected=True,
                  elapsed_seconds=time.monotonic()-started,human_login_tested=False,
                  manager_job_submission_tested=False,production_registered=False,couchdb_tested=False,
                  revoked_token_tested=False,orders=0)
    result['memory_peak_bytes']=int(Path('/sys/fs/cgroup/memory.peak').read_text())
    result['memory_max_bytes']=int(Path('/sys/fs/cgroup/memory.max').read_text())
    result['memory_swap_max_bytes']=int(Path('/sys/fs/cgroup/memory.swap.max').read_text())
    if result['memory_max_bytes']!=1024**3 or result['memory_swap_max_bytes']!=0:
        raise ValueError('actual identity probe memory boundary differs')
    Path('/shared-cache/identity.json').write_text(json.dumps(result,indent=2))


if __name__=='__main__': main()
