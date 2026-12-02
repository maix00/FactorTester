"""Declarative isolated realm: normal organization admission and resource owner.

No admin-console privilege or authentication override. These are public dummy
fixture credentials for a network-none instance, never real account secrets.
"""
import json

BASE = 'http://127.0.0.1:8080'
REALM = 'tr443-isolated'
CLIENT = 'isolated-probe'
SECRET = 'isolated-fixture-only-not-a-production-credential'
AUDIENCE = 'tr-manager'


def realm_definition():
    from server.identity.keycloak_profile import identity_mappers, CLAIM_ATTRIBUTES
    mappers = identity_mappers(CLIENT) + [
        dict(name='username', protocol='openid-connect', protocolMapper='oidc-usermodel-property-mapper',
             config={'user.attribute':'username','claim.name':'preferred_username','jsonType.label':'String',
                     'access.token.claim':'true','introspection.token.claim':'true'}),
        dict(name='resource-audience', protocol='openid-connect', protocolMapper='oidc-audience-mapper',
             config={'included.custom.audience':AUDIENCE,'access.token.claim':'true','introspection.token.claim':'true'})]
    profile = {'unmanagedAttributePolicy':'ADMIN_EDIT','attributes':[
        {'name':'username','permissions':{'view':['admin','user'],'edit':['admin']},'validations':{'length':{'min':3,'max':255}}},
        {'name':'email','permissions':{'view':['admin','user'],'edit':['admin','user']},
         'validations':{'email':{},'length':{'max':320}}},
        *[{'name':name,'permissions':{'view':['admin','user'],'edit':['admin','user']},
           'validations':{'length':{'max':255}}} for name in ('firstName','lastName')],
        *[{'name':name,'multivalued':False,'permissions':{'view':['admin'],'edit':['admin']}}
          for name in sorted(set(CLAIM_ATTRIBUTES.values()))]]}
    return dict(realm=REALM,enabled=True,sslRequired='none',registrationAllowed=False,
        accessTokenLifespan=600,roles={'client':{CLIENT:[{'name':'uma_protection','clientRole':True}]}},
        components={'org.keycloak.userprofile.UserProfileProvider':[dict(name='declarative-user-profile',
            providerId='declarative-user-profile',config={'kc.user.profile.config':[json.dumps(profile)]})]},
        clients=[dict(clientId=CLIENT,enabled=True,protocol='openid-connect',publicClient=False,secret=SECRET,
            serviceAccountsEnabled=True,standardFlowEnabled=False,fullScopeAllowed=False,implicitFlowEnabled=False,
            directAccessGrantsEnabled=False,defaultClientScopes=['basic','roles'],protocolMappers=mappers)])

ORG='isolated-org'
MANAGER='isolated-manager'
DIRECTORY_CLIENT='isolated-directory'
DIRECTORY_SECRET='isolated-directory-fixture-only'
SCOPES=('read','write','manage','publish','delete','share','use')
DIRECTORY_ROLES=('view-users','query-users','query-groups')


def definition():
    from server.identity.realm_groups import organization_group_path
    from server.identity.server_admission import manager_binding_group_path
    realm=realm_definition();client=realm['clients'][0]
    client.update(authorizationServicesEnabled=True,authorizationSettings={
        'allowRemoteResourceManagement':True,'policyEnforcementMode':'ENFORCING','decisionStrategy':'UNANIMOUS',
        'resources':[],'policies':[],'scopes':[{'name':scope} for scope in SCOPES]})
    client['protocolMappers'].append(dict(name='groups',protocol='openid-connect',protocolMapper='oidc-group-membership-mapper',
        config={'claim.name':'groups','full.path':'true','access.token.claim':'true','introspection.token.claim':'true'}))
    realm['clients'].append(dict(clientId=DIRECTORY_CLIENT,secret=DIRECTORY_SECRET,enabled=True,
        protocol='openid-connect',publicClient=False,serviceAccountsEnabled=True,fullScopeAllowed=False,
        standardFlowEnabled=False,implicitFlowEnabled=False,directAccessGrantsEnabled=False,
        defaultClientScopes=['basic','roles']))
    org_path=organization_group_path(ORG);manager_path=manager_binding_group_path(MANAGER)
    realm['groups']=[{'name':'traderesearch','subGroups':[
        {'name':'organizations','subGroups':[{'name':org_path.rsplit('/',1)[-1],
            'attributes':{'tr_internal_manager_id':[MANAGER]}}]},
        {'name':'internal-managers','subGroups':[{'name':manager_path.rsplit('/',1)[-1],
            'attributes':{'tr_internal_manager_id':[MANAGER],'tr_organization_id':[ORG]}}]}]}]
    realm['users']=[
        dict(username='service-account-'+CLIENT,enabled=True,serviceAccountClientId=CLIENT,
            attributes={'tr_identity_id':['isolated-researcher'],'tr_organization_id':[ORG]},
            groups=[org_path],clientRoles={CLIENT:['uma_protection']}),
        dict(username='service-account-'+DIRECTORY_CLIENT,enabled=True,serviceAccountClientId=DIRECTORY_CLIENT,
            clientRoles={'realm-management':list(DIRECTORY_ROLES)})]
    realm['clientScopeMappings']={
        'realm-management':[{'client':DIRECTORY_CLIENT,'roles':list(DIRECTORY_ROLES)}],
        CLIENT:[{'client':CLIENT,'roles':['uma_protection']}]}
    return realm


def runtime_environment():
    return {'TR_USER_OIDC_ISSUER':f'{BASE}/realms/{REALM}','TR_USER_OIDC_CLIENT_ID':CLIENT,
        'TR_USER_OIDC_AUDIENCE':AUDIENCE,'TR_USER_OIDC_ROLES_CLIENT_ID':CLIENT,'TR_USER_OIDC_CLIENT_SECRET':SECRET,
        'TR_KEYCLOAK_AUTHZ_CLIENT_ID':CLIENT,'TR_KEYCLOAK_AUTHZ_CLIENT_SECRET':SECRET,
        'TRADERESEARCH_KEYCLOAK_ADMIN_CLIENT_ID':DIRECTORY_CLIENT,'TRADERESEARCH_KEYCLOAK_ADMIN_CLIENT_SECRET':DIRECTORY_SECRET,
        'TRADERESEARCH_KEYCLOAK_URL':BASE,'TRADERESEARCH_KEYCLOAK_REALM':REALM,
        'FACTORTESTER_PUBLIC_SERVER':'0','FACTORTESTER_SERVER_ID':MANAGER,'FACTORTESTER_MANAGED_ORGANIZATIONS':ORG}
