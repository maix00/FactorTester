"""Daily mandates in the existing Job DB; due checks run in its dispatch loop."""
from datetime import datetime,timezone
import json
import re
from zoneinfo import ZoneInfo
from server.jobs.assurance import canonical_hash
from .service import targets,submit


def connection(repo):
    return repo._connection()


def ensure(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS source_task_schedules(
      schedule_id TEXT PRIMARY KEY,owner TEXT NOT NULL,issuer TEXT NOT NULL,subject TEXT NOT NULL,
      selector_json TEXT NOT NULL,at_time TEXT NOT NULL,enabled INTEGER NOT NULL,last_checked REAL NOT NULL DEFAULT 0,
      last_job_id TEXT NOT NULL DEFAULT '',last_task_ref TEXT NOT NULL DEFAULT '',last_error TEXT NOT NULL DEFAULT '')''')


def put(repo,identity,request):
    if 'schedule_id' in request:
        if set(request)!={'schedule_id','enabled'} or request['enabled'] is not False:raise ValueError('existing mandate may only be disabled by ID')
        with connection(repo)as conn:
            ensure(conn)
            changed=conn.execute('UPDATE source_task_schedules SET enabled=0 WHERE schedule_id=? AND owner=? AND issuer=? AND subject=?',
                (request['schedule_id'],identity['owner'],identity['issuer'],identity['subject'])).rowcount
            if changed!=1:raise ValueError('owned schedule not found')
        return request['schedule_id']
    if type(request.get('enabled',True)) is not bool:raise ValueError('explicit enabled boolean required')
    if set(request)-{'task_ref','at_time','enabled'}or not re.fullmatch(r'\d\d:\d\d',request.get('at_time','')):raise ValueError('daily HH:MM and installed task required')
    datetime.strptime(request['at_time'],'%H:%M')
    choices=[o for o in targets(repo,identity['owner'])if o['task_ref']==request['task_ref']]
    if len(choices)!=1:raise ValueError('source-owner worker is offline or ambiguous')
    offer=choices[0];selector={'installation':{key:offer['installation'][key]for key in ('authority','node_id','installation_id','bundle_id','owner')},'task_key':offer['task_key'],'timezone':offer['timezone']}
    key=canonical_hash({'identity':identity,'selector':selector})
    with connection(repo)as conn:
        ensure(conn)
        exists=conn.execute('SELECT 1 FROM source_task_schedules WHERE schedule_id=?',(key,)).fetchone()
        count=conn.execute('SELECT COUNT(*) FROM source_task_schedules WHERE owner=? AND issuer=? AND subject=?',(identity['owner'],identity['issuer'],identity['subject'])).fetchone()[0]
        if not exists and count>=256:raise ValueError('source-task schedule limit reached')
        conn.execute('''INSERT INTO source_task_schedules(schedule_id,owner,issuer,subject,selector_json,at_time,enabled)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(schedule_id) DO UPDATE SET at_time=excluded.at_time,enabled=excluded.enabled,last_checked=0''',
            (key,identity['owner'],identity['issuer'],identity['subject'],json.dumps(selector),request['at_time'],bool(request.get('enabled',True))))
    return key


def listing(repo,identity):
    with connection(repo)as conn:
        ensure(conn);rows=conn.execute('SELECT schedule_id,selector_json,at_time,enabled,last_job_id,last_error FROM source_task_schedules WHERE owner=? AND issuer=? AND subject=? ORDER BY schedule_id LIMIT 256',
            (identity['owner'],identity['issuer'],identity['subject'])).fetchall()
    return [{**{key:row[key]for key in ('schedule_id','at_time','enabled','last_job_id','last_error')},'selector':json.loads(row['selector_json'])}for row in rows]


def due_once(repo,now=None):
    now=now or datetime.now(timezone.utc);checked=now.timestamp();result={'submitted':0,'reused':0,'waiting':0}
    with connection(repo)as conn:
        ensure(conn);rows=conn.execute('SELECT * FROM source_task_schedules WHERE enabled=1 AND last_checked<=? ORDER BY last_checked LIMIT 100',(checked-60,)).fetchall()
    for row in rows:
        identity={'owner':row['owner'],'issuer':row['issuer'],'subject':row['subject']};selector=json.loads(row['selector_json']);job_id='';error=''
        try:
            found=[o for o in targets(repo,row['owner'])if all(o['installation'][key]==value for key,value in selector['installation'].items())and o['task_key']==selector['task_key']and o['timezone']==selector['timezone']]
            if len(found)!=1:raise ValueError('source_worker_unavailable')
            local=now.astimezone(ZoneInfo(found[0]['timezone']))
            if local.strftime('%H:%M')>=row['at_time']or(row['last_task_ref']and row['last_task_ref']!=found[0]['task_ref']):
                # An explicit verified-owner schedule is a persistent mandate;
                # no browser token is stored or manufactured for a background Job.
                job,reused=submit(repo,identity,{'task_ref':found[0]['task_ref'],'as_of':local.date().isoformat()})
                job_id=job.job_id;result['reused'if reused else 'submitted']+=1
        except (ValueError,KeyError):error='waiting_for_source_worker_or_revision';result['waiting']+=1
        with connection(repo)as conn:
            conn.execute("""UPDATE source_task_schedules SET last_checked=?,
                last_job_id=CASE WHEN ?!='' THEN ? ELSE last_job_id END,
                last_task_ref=CASE WHEN ?!='' THEN ? ELSE last_task_ref END,
                last_error=? WHERE schedule_id=?""",
                (checked,job_id,job_id,job_id,found[0]['task_ref']if job_id else '',error,row['schedule_id']))

    return result
