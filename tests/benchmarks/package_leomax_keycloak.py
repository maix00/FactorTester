"""Small source-only isolated Keycloak fixture; no image/native/private data."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
from tests.benchmarks.leomax_keycloak_probe import realm_definition

MODULES=('server/identity/keycloak.py','server/identity/user_session.py',
         'server/identity/realm_groups.py','server/manager/domain/federation_transport.py')
PROGRAMS=('run_leomax_keycloak.py','leomax_keycloak_probe.py','run_leomax_queue_job.py')


def package(root,output):
    if output.exists(): raise ValueError('fresh package directory required')
    output.mkdir(parents=True);mapping={}
    for relative in MODULES:
        target=output/'overlay'/relative;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((root/relative).read_bytes())
        mapping[relative.removesuffix('.py').replace('/','.')]='overlay/'+relative
    for name in PROGRAMS: (output/name).write_bytes((root/'tests/benchmarks'/name).read_bytes())
    (output/'modules.json').write_text(json.dumps(mapping,sort_keys=True))
    (output/'sitecustomize.py').write_text('''import importlib.abc,importlib.util,json,sys
from pathlib import Path
ROOT=Path(__file__).parent
MODULES=json.loads((ROOT/'modules.json').read_text())
class ReviewedIdentitySource(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        source=MODULES.get(fullname)
        return importlib.util.spec_from_file_location(fullname,ROOT/source) if source else None
sys.meta_path.insert(0,ReviewedIdentitySource())
''')
    realm=output/'realm'/'import';realm.mkdir(parents=True)
    (realm/'tr443-isolated-realm.json').write_text(json.dumps(realm_definition(),indent=2))
    manifest=dict(schema_version=1,purpose='isolated-keycloak-service-identity',private_data=False,
        production_registration=False,native_build=False,source_revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
        files={p.relative_to(output).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.rglob('*')) if p.is_file()})
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    archive=output.with_suffix('.tar')
    with tarfile.open(archive,'w') as tar:
        for path in sorted(output.rglob('*')):
            if path.is_file(): tar.add(path,arcname=path.relative_to(output).as_posix(),recursive=False)
    return dict(archive=str(archive),bytes=archive.stat().st_size,archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                manifest_sha256=hashlib.sha256((output/'manifest.json').read_bytes()).hexdigest())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(package(Path(__file__).resolve().parents[2],args.output.resolve())))
