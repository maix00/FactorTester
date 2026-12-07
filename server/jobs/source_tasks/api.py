"""Normal owner-scoped API shared by Manager and business-port adapters."""
from server.jobs.repository.sqlite import JobRepository
from . import schedules
from .service import actor,targets,submit

BASE='/api/test-authoring/source-tasks'
PATHS={BASE,BASE+'/runs',BASE+'/schedules'}


def dispatch(method,path,owner,payload=None):
    repo=JobRepository();identity=actor(owner);payload=payload or {}
    if method=='GET'and path==BASE:return {'success':True,'tasks':targets(repo,owner)},200
    if method=='GET'and path==BASE+'/schedules':return {'success':True,'schedules':schedules.listing(repo,identity)},200
    if method=='POST'and path==BASE+'/runs':
        job,reused=submit(repo,identity,payload)
        return {'success':True,'job_id':job.job_id,'run_id':job.run_id,'status':job.status.value,
            'service_port':job.service_port,'deployment_id':job.deployment_id,'reused':reused},200 if reused else 202
    if method=='POST'and path==BASE+'/schedules':return {'success':True,'schedule_id':schedules.put(repo,identity,payload)},200
    raise ValueError('source task API route not found')
