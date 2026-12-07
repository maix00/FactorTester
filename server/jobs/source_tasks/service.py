"""Owner-authorized submission to an online source-owner service worker."""
import sqlite3
from server.jobs.assurance import canonical_hash
from server.jobs.models import JobRecord
from server.jobs.states import JobStatus
from .registry import bind_date


def targets(repo,owner):
    return [{**offer,'deployment_id':row['deployment_id'],'service_port':row['service_port']}
        for row in repo.list_worker_targets()if row['online']
        for offer in row.get('capabilities',{}).get('source_tasks',[])
        if offer['installation']['owner']==owner]


def actor(owner):
    from server.identity.keycloak_authorization import keycloak_request_identity
    identity=keycloak_request_identity()
    if identity is None or identity.username!=owner:raise PermissionError('verified source-task owner required')
    return {'owner':owner,'issuer':identity.issuer,'subject':identity.subject}


def submit(repo,identity,request):
    if set(request)-{'task_ref','as_of','clock_simulation'}:raise ValueError('only installed task ref and date parameters are accepted')
    owner=identity['owner'];found=[o for o in targets(repo,owner)if o['task_ref']==request['task_ref']]
    if len(found)!=1:raise ValueError('source-owner worker is offline or ambiguous')
    target=found[0];offer={k:v for k,v in target.items()if k not in {'deployment_id','service_port'}}
    binding=bind_date(offer,request['as_of'],request.get('clock_simulation',False))
    spec={'_owner':owner,'source_task':binding,'task_name':offer['label']+' '+binding['as_of'],
        'run_spec':{'version':1,'source_task':binding,'output_requests':[]}}
    digest=canonical_hash({'identity':identity,'binding':binding})
    job_id='source-'+digest
    existing=repo.load(job_id,owner=owner)
    if existing:return existing,True
    job=JobRecord(job_id=job_id,run_id=job_id,workspace_id='source-task:'+offer['task_key'],owner=owner,
        owner_issuer=identity['issuer'],owner_subject=identity['subject'],kind='source_task',status=JobStatus.SUBMITTED,
        deployment_id=target['deployment_id'],service_port=target['service_port'],source_revision=offer['definition_ref'],
        runner_path='server.jobs.source_tasks.runner:run',job_spec=spec,run_spec_hash=canonical_hash(spec['run_spec']))
    try:return repo.create(job),False
    except sqlite3.IntegrityError:return repo.require(job_id,owner=owner),True
