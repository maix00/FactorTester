"""Small reviewed Python overlay only: no wheels, private data or image layers."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import tarfile
import subprocess

MODULES=(
    'sources/research.py',
    'traderesearch_data/research/__init__.py','traderesearch_data/research/columns.py',
    'traderesearch_data/research/catalog.py',
    'server/jobs/factor_analysis/research_columns.py','server/jobs/dispatch/research_runners.py',
    'server/jobs/dispatch/dispatcher.py',
    'server/jobs/planning/research_execution.py','server/services/factor_inputs/resolver.py',
    'tools/parameters/DataColumnParam.py',
)
PROGRAMS=('run_leomax_queue_job.py','leomax_queue_job_probe.py','verify_declared_research_job.py')


def package(root, output):
    if output.exists(): raise ValueError('fresh package directory required')
    output.mkdir(parents=True)
    modules={}
    for relative in MODULES:
        target=output/'overlay'/relative;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((root/relative).read_bytes())
        name=relative.removesuffix('.py').replace('/','.')
        if name.endswith('.__init__'): name=name.removesuffix('.__init__')
        modules[name]='overlay/'+relative
    for name in PROGRAMS:
        (output/name).write_bytes((root/'tests/benchmarks'/name).read_bytes())
    # Normal module imports resolve these exact reviewed source files. No monkey
    # patching of authentication, compiler, execution or native extension occurs.
    bootstrap='''import importlib.abc,importlib.util,json,sys
from pathlib import Path
ROOT=Path(__file__).parent
MODULES=json.loads((ROOT/'modules.json').read_text())
class ReviewedOverlay(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        relative=MODULES.get(fullname)
        if relative is None: return None
        source=ROOT/relative
        return importlib.util.spec_from_file_location(fullname,source,submodule_search_locations=[str(source.parent)] if source.name=='__init__.py' else None)
sys.meta_path.insert(0,ReviewedOverlay())
import os
if os.environ.get('FACTORTESTER_JOB_DB'):
    from scripts import data_dir
    data_dir.CACHE_DB_PATH=Path(os.environ['FACTORTESTER_JOB_DB'])
    import settings
    settings.CACHE_DB_PATH=data_dir.CACHE_DB_PATH
'''
    (output/'sitecustomize.py').write_text(bootstrap)
    (output/'modules.json').write_text(json.dumps(modules,sort_keys=True))
    manifest={'schema_version':1,
              'source_revision':subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),'purpose':'isolated-synthetic-amqp-job-probe',
              'files':{p.relative_to(output).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted(output.rglob('*')) if p.is_file()},
              'private_data':False,'native_build':False,'production_registration':False}
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    archive=output.with_suffix('.tar')
    with tarfile.open(archive,'w') as tar:
        for path in sorted(output.rglob('*')):
            if path.is_file(): tar.add(path,arcname=path.relative_to(output).as_posix(),recursive=False)
    return dict(archive=str(archive),bytes=archive.stat().st_size,
                archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                manifest_sha256=hashlib.sha256((output/'manifest.json').read_bytes()).hexdigest())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(package(Path(__file__).resolve().parents[2],args.output.resolve())))
