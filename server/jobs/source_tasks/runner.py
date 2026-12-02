"""Execute a trusted installation's command, never argv/paths from HTTP."""
import json
import os
from pathlib import Path
import subprocess
from server.jobs.artifacts import artifact_root
from server.jobs.source_tasks.registry import resolve
from server.jobs.planning.research_execution import verify_execution_plan


def run(payload,sink,cancel):
    verify_execution_plan('source_task',payload)
    binding=payload['source_task'];_,definition=resolve(payload['_owner'],binding['offer']['task_ref'])
    from hashlib import file_digest
    def check_inputs():
        for name,expected in definition['inputs'].items():
            with Path(name).open('rb')as stream:actual=file_digest(stream,'sha256').hexdigest()
            if actual!=expected:raise ValueError('source task frozen input changed')
    check_inputs()
    output=artifact_root()/payload['job_id']/'source-work';output.mkdir(parents=True,exist_ok=True)
    params={**definition['parameters'],'as_of':binding['as_of'],'output':str(output)}
    argv=[str(arg).format_map(params)for arg in definition['argv']]
    if binding['clock_simulation']:argv.append(definition['simulation_flag'])
    if cancel.is_set():sink.emit_error('cancelled',cancelled=True);return
    # Command is installed by the source owner, not uploaded by a Job caller.
    # Send diagnostics to bounded owned files; no credentials or stdout in result.
    logs=output/'command.log'
    with logs.open('wb')as stream:
        child=subprocess.Popen(argv,cwd=definition['cwd'],env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},stdout=stream,stderr=subprocess.STDOUT)
        import time
        deadline=time.monotonic()+definition['timeout_seconds']
        try:
            while child.poll()is None:
                if cancel.is_set():raise InterruptedError('source task cancelled')
                if time.monotonic()>deadline or logs.stat().st_size>1024*1024:raise TimeoutError('source task runtime budget exceeded')
                time.sleep(.05)
            if child.returncode:raise ValueError('source task command failed; inspect owned diagnostics')
        except InterruptedError:
            sink.emit_error('cancelled',cancelled=True);return
        finally:
            if child.poll()is None:child.terminate()
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:child.kill();child.wait()
    check_inputs()
    result=None
    for name,filename in definition['outputs'].items():
        path=output/filename
        if path.is_symlink()or path.stat().st_size>16*1024*1024:raise ValueError('source task output budget exceeded')
        if path.suffix=='.json':
            value=json.loads(path.read_bytes())
            if name=='result':
                result={key:value for key,value in value.items()if key not in definition['omit_result_keys']}
                sink.emit_core_artifact(name,result)
            else:sink.emit_core_artifact(name,value)
        else:sink.emit_bytes_artifact(name,path.read_bytes(),extension='csv',content_type='text/csv')
    sink.emit_result_summary({'source_task_ref':binding['offer']['task_ref'],'as_of':binding['as_of'],
        'clock_simulation':binding['clock_simulation'],'result_available':True,
        **{key:result[key]for key in ('current_peer_rows','current_status_counts','candidate_version')if key in result}})
