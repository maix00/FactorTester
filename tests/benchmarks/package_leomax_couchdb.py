"""Package only reviewed image-admission scripts; no image or data bytes."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile

PROGRAMS=('admit_leomax_couchdb.py','admit_leomax_queue_images.py')


def package(root,output):
    if output.exists(): raise ValueError('fresh packet directory required')
    output.mkdir(parents=True)
    for name in PROGRAMS: (output/name).write_bytes((root/'tests/benchmarks'/name).read_bytes())
    manifest=dict(schema_version=1,purpose='couchdb-image-admission-only',services_started=False,
        private_data=False,native_build=False,source_revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
        files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.iterdir())})
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    archive=output.with_suffix('.tar')
    with tarfile.open(archive,'w') as tar:
        for path in sorted(output.iterdir()): tar.add(path,arcname=path.name,recursive=False)
    return dict(archive=str(archive),bytes=archive.stat().st_size,archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                manifest_sha256=hashlib.sha256((output/'manifest.json').read_bytes()).hexdigest())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(package(Path(__file__).resolve().parents[2],args.output.resolve())))
