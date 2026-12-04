"""Profile one authority phase in a copied acceptance DB; no HTTP/auth/queue.

The caller must supply a disposable database, never production. Before/after
hash columns are checked; plan/claim change status only in the disposable copy.
Use a separate process per phase for meaningful process high-water marks.
"""
import argparse
import base64
import gc
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
import tracemalloc
import weakref


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('phase', choices=['load', 'input_block', 'binding_sql', 'list', 'plan', 'claim'])
    p.add_argument('output', type=Path)
    p.add_argument('--count', type=int, default=3)
    p.add_argument('--metadata', action='store_true')
    p.add_argument('--legacy-list', action='store_true')
    p.add_argument('--no-trace', action='store_true')
    a = p.parse_args()
    manifest = json.loads((a.root / 'manifest.json').read_text())
    assert a.root.resolve() == Path(manifest['root']).resolve()
    os.environ['GTHT_JOB_ARTIFACT_ROOT'] = str(a.root / 'data/job-results')
    for key in ['FACTORTESTER_CONTROL_DATABASE_URL', 'TRADERESEARCH_CONTROL_DATABASE_URL']:
        if os.environ.get(key):
            raise ValueError('do not run against an enabled remote control store')
    def rss():
        return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])) * 1024
    import settings
    settings.CACHE_DB_PATH = a.root / 'sqlite/unifieddata.sqlite'
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.repository import queries
    repo = JobRepository(settings.CACHE_DB_PATH)
    repo.ensure_schema()
    identity = manifest['jobs'][0]
    jid, owner = identity['job_id'], identity['owner']
    with repo._connection() as conn:
        before = [tuple(x) for x in conn.execute('select job_id,run_spec_hash,job_spec_hash from research_jobs order by job_id')]
        raw = conn.execute('select job_spec_json from research_jobs where job_id=?', (jid,)).fetchone()[0]
    # A real 256KiB input prefix; outside measured operations, not invented data.
    block = raw.encode()[:256*1024]
    del raw
    prior = repo.require(jid)
    plan = prior.execution_plan
    del prior
    gc.collect()
    if a.legacy_list:
        queries._list_spec_sql = lambda: 'jobs.job_spec_json'
    parsed = []
    original = queries._loads
    def counted(value, *args):
        if value and '"screening_input":' in value:
            parsed.append(len(value))
        return original(value, *args)
    queries._loads = counted
    samples = []
    for _ in range(a.count):
        if a.phase in {'plan', 'claim'}:
            with repo._connection() as conn:
                conn.execute('update research_jobs set status=? where job_id=?',
                             ('planning' if a.phase == 'plan' else 'queued', jid))
        gc.collect()
        if not a.no_trace:
            tracemalloc.start()
        baseline = rss()
        start = time.perf_counter()
        n = len(parsed)
        if a.phase in {'load', 'input_block'}:
            result = repo.require_node_metadata(jid) if a.metadata else repo.require(jid)
            if a.phase == 'input_block':
                encoded = json.dumps({'data': base64.b64encode(block).decode('ascii')}).encode()
        elif a.phase == 'binding_sql':
            with repo._connection() as conn:
                result = conn.execute('''select job_id,owner,owner_subject,owner_issuer,attempt,status,
                    deployment_id,service_port,json_extract(job_spec_json,'$.execution_binding')
                    from research_jobs where job_id=?''', (jid,)).fetchone()
        elif a.phase == 'list':
            result = repo.list_with_metadata(owner=owner)
        elif a.phase == 'plan':
            result = repo.set_execution_plan(jid, plan=plan, notices=[], requires_confirmation=False)
        else:
            result = repo.claim_attempt(jid, 1)
        elapsed = time.perf_counter() - start
        current, peak = (None, None) if a.no_trace else tracemalloc.get_traced_memory()
        if not a.no_trace:
            tracemalloc.stop()
        resident = rss()
        ref = weakref.ref(result) if hasattr(result, '__weakref__') else None
        del result
        if a.phase == 'input_block':
            del encoded
        gc.collect()
        samples.append(dict(seconds=elapsed, python_peak_bytes=peak, python_live_bytes=current,
            rss_before=baseline, rss_at_return=resident, rss_after_release=rss(),
            process_hwm_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024),
            decoded_spec_chars=sum(parsed[n:]), decoded_spec_count=len(parsed)-n,
            record_released=ref() is None if ref is not None else None))
    with repo._connection() as conn:
        after = [tuple(x) for x in conn.execute('select job_id,run_spec_hash,job_spec_hash from research_jobs order by job_id')]
    assert before == after
    a.output.write_text(json.dumps(dict(phase=a.phase, measurement=manifest['measurement'],
        count=a.count, samples=samples, frozen_hash_columns_unchanged=True,
        python=sys.version, platform=sys.platform), indent=2))


if __name__ == '__main__':
    main()
