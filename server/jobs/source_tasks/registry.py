"""Private installed definitions; HTTP and worker offers contain opaque refs only."""
from dataclasses import asdict
from datetime import date,datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo
from server.jobs.assurance import canonical_hash


def definitions(owner=None):
    from sources.research import installations
    values=[]
    for _,installation,config in installations(owner):
        tasks=config.get('tasks',{})
        if not isinstance(tasks,dict) or len(tasks)>32:raise ValueError('bounded installed tasks required')
        for key,definition in tasks.items():
            if not key or len(key)>128 or not isinstance(definition,dict):raise ValueError('invalid installed task')
            if set(definition)!={'label','cwd','argv','parameters','inputs','outputs','timezone','timeout_seconds','simulation_flag','omit_result_keys'}:
                raise ValueError('invalid installed task definition')
            if not 1<=definition['timeout_seconds']<=300 or not 1<=len(definition['argv'])<=64 or not 1<=len(definition['inputs'])<=128:
                raise ValueError('task runtime budget exceeded')
            ZoneInfo(definition['timezone'])
            for name in definition['outputs'].values():
                if Path(name).name!=name or Path(name).suffix not in {'.json','.csv'}:raise ValueError('bounded task output filenames required')
            if 'result'not in definition['outputs']:raise ValueError('core result output required')
            identity={'installation':asdict(installation),'task_key':key,'snapshot_id':config['snapshot_id'],'content_revision':config['content_revision']}
            offer={**identity,'definition_ref':canonical_hash(definition),'label':definition['label'],'timezone':definition['timezone'],
                'allow_simulation':bool(definition['simulation_flag'])}
            offer['task_ref']='source-task:'+canonical_hash(offer)
            values.append((offer,definition))
    return values


def offers(owner=None):return [offer for offer,_ in definitions(owner)]


def resolve(owner,task_ref):
    found=[value for value in definitions(owner)if value[0]['task_ref']==task_ref]
    if len(found)!=1:raise ValueError('installed source task revision changed or unavailable')
    return found[0]


def bind_date(offer,as_of,simulation=False,now=None):
    if type(simulation)is not bool:raise ValueError('clock simulation must be an explicit boolean')
    if not isinstance(as_of,str)or date.fromisoformat(as_of).isoformat()!=as_of:raise ValueError('explicit research business date required')
    today=(now or datetime.now(ZoneInfo(offer['timezone']))).astimezone(ZoneInfo(offer['timezone'])).date()
    if simulation and not offer['allow_simulation']:raise ValueError('source task does not support clock simulation')
    if date.fromisoformat(as_of)>today and not simulation:raise ValueError('future date requires explicit supported clock simulation')
    return {'offer':offer,'as_of':as_of,'clock_simulation':bool(simulation)}


def plan(payload):
    binding=payload['source_task'];offer,_=resolve(payload['_owner'],binding['offer']['task_ref'])
    if offer!=binding['offer']:raise ValueError('source task installation changed')
    bind_date(offer,binding['as_of'],binding['clock_simulation'])
    return {'kind':'source_task','source_task':binding,'products':[],'run_window':None},[]
