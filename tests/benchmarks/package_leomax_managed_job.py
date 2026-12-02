"""Seal a bounded source-only whole-Job packet; no market/native/image copying."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
from tests.benchmarks.managed_job_realm import definition
from tests.benchmarks.managed_job_snapshot import snapshot

PROGRAMS=('managed_job_realm.py','managed_job_source.py','managed_job_probe.py','managed_job_containers.py',
          'run_leomax_managed_job.py','admit_leomax_queue_images.py','verify_declared_research_job.py')
NATIVE_LABELS={
    'org.traderesearch.alpha.revision':'1e88eda062556fbb415c253bf5ecc0d863088569',
    'org.traderesearch.nautilus.revision':'850675772f632ceeb7f81dd7a42f645bff72e270',
    'org.traderesearch.runtime.role':'isolated-execution-acceptance'}


def package(root,output,*,require_clean=True):
    root=Path(root).resolve();output=Path(output).resolve()
    if require_clean and subprocess.check_output(['git','status','--porcelain','--untracked-files=normal'],cwd=root):
        raise ValueError('clean committed source required for a transferable packet')
    for path,key in (('vendor/py-alpha-lib','org.traderesearch.alpha.revision'),('vendor/nautilus_trader','org.traderesearch.nautilus.revision')):
        pin=subprocess.check_output(['git','rev-parse','HEAD:'+path],cwd=root,text=True).strip()
        if pin!=NATIVE_LABELS[key]: raise ValueError('source native dependency pin differs from admitted runtime')
    identity=snapshot(root,output)
    for name in PROGRAMS: shutil.copyfile(root/'tests/benchmarks'/name,output/name)
    realm=output/'realm/import';realm.mkdir(parents=True)
    (realm/'tr443-isolated-realm.json').write_text(json.dumps(definition(),indent=2)+'\n')
    manifest=dict(schema_version=1,purpose='isolated-normal-manager-job-central-readback',
        private_data=False,production_registration=False,native_build=False,source_revision=identity['source_revision'],
        native_labels=NATIVE_LABELS,source_bytes=identity['bytes'],source_files=identity['files'],
        files={p.relative_to(output).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
               for p in sorted(output.rglob('*')) if p.is_file()})
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    archive=output.with_suffix('.tar.gz')
    if archive.exists(): raise ValueError('do not replace a prior sealed archive')
    with tarfile.open(archive,'w:gz') as tar:
        for path in sorted(output.rglob('*')):
            if path.is_file(): tar.add(path,arcname=path.relative_to(output).as_posix(),recursive=False)
    return dict(archive=str(archive),bytes=archive.stat().st_size,extracted_bytes=sum(p.stat().st_size for p in output.rglob('*') if p.is_file()),
        archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        manifest_sha256=hashlib.sha256((output/'manifest.json').read_bytes()).hexdigest(),source_revision=identity['source_revision'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(package(Path(__file__).resolve().parents[2],args.output)))
