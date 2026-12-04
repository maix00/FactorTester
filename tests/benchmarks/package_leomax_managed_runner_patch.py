"""Seal only the corrected host runner; reuse the unchanged v2 source packet."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile

BASE_MANIFEST='189e428bedaf136843f90ee08e2d233bf9c4dabd0dd6c89aecf9d3207801a6ae'
BASE_REVISION='5fb6b09022ae72a881cf675488e070c8ac8266dc'


def package(root,output,*,require_clean=True):
    root=Path(root);output=Path(output)
    archive=output.with_suffix('.tar.gz')
    if output.exists() or archive.exists(): raise ValueError('fresh sibling patch directory/archive required')
    if require_clean and subprocess.check_output(['git','status','--porcelain','--untracked-files=normal'],cwd=root):
        raise ValueError('clean committed source required')
    code=(root/'tests/benchmarks/run_leomax_managed_job.py').read_bytes()
    digest=hashlib.sha256(code).hexdigest()
    if len(code)>64*1024: raise ValueError('host-only runner patch unexpectedly large')
    output.mkdir(parents=True)
    (output/'run_leomax_managed_job.py').write_bytes(code)
    instructions=f'''# Runner-only receipt-contract patch

Keep this directory, its archive and the original v2 directory as separate siblings
under C:\\Users\\22805\\Acceptance. Do not copy these files or any archive into v2.
Keep previous failures, archives and bytecode in counted sibling directories;
do not delete them, ignore extra v2 files or modify original receipts/manifests.

The transferred patch manifest and archive must first be independently verified.
The old v2 manifest remains {BASE_MANIFEST} and source remains {BASE_REVISION}.
No application source, wheel or image is copied or rebuilt.

From this new patch directory, PowerShell (adjust existing paths only if needed):

```powershell
$root = 'C:\\Users\\22805\\Acceptance'
$packet = Join-Path $root 'tr443-managed-job-v2-20261202'
$candidates = @(Get-ChildItem "$root\\tr443-couch-image-*\\result.json" -File | Where-Object {{
    (Get-FileHash $_.FullName -Algorithm SHA256).Hash -eq '6f2a7ab64495fb601f866789f5366f578f039a270b361512b0e0929e5b583794'
}})
if ($candidates.Count -ne 1) {{ throw 'Exactly one original CouchDB admission receipt required' }}
$arguments = @(
    '.\\run_leomax_managed_job.py',
    '--packet-root', $packet,
    '--bundle-root', "$root\\tr443-phase1-43acf16a",
    '--image-admission', "$root\\tr443-queue-images-7349d30c\\result.json",
    '--couch-admission', $candidates[0].FullName,
    '--expected-manifest-sha256', '{BASE_MANIFEST}',
    '--expected-runner-sha256', '{digest}'
)
python -B @arguments --preflight-only
if ($LASTEXITCODE -ne 0) {{ throw 'Input preflight failed; no containers started' }}
python -B @arguments
if ($LASTEXITCODE -ne 0) {{ throw 'Whole-chain run failed; preserve printed receipt and logs' }}
```

Preflight reports inputs-verified, not image/service/E2E success, and makes no Docker
operation. The full run repeats validation and retains all image/config/rootfs,
identity, budget, readonly, no-network, owner and hash checks. The original 4GiB
cumulative cap, 256MiB reserve, historical peak and 5808MiB authorization remain.
'''
    (output/'RUN.md').write_text(instructions,encoding='utf-8')
    revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
    manifest=dict(schema_version=1,purpose='host-runner-only-receipt-contract-fix',source_revision=revision,
        base_packet_manifest_sha256=BASE_MANIFEST,base_packet_source_revision=BASE_REVISION,
        application_payload_changed=False,production_registration=False,native_build=False,
        files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.iterdir())})
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    with tarfile.open(archive,'w:gz') as tar:
        for path in sorted(output.iterdir()): tar.add(path,arcname=path.name,recursive=False)
    return dict(archive=str(archive.resolve()),archive_bytes=archive.stat().st_size,
        expanded_bytes=sum(p.stat().st_size for p in output.iterdir()),archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        manifest_sha256=hashlib.sha256((output/'manifest.json').read_bytes()).hexdigest(),runner_sha256=digest,source_revision=revision)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(package(Path(__file__).resolve().parents[2],args.output.resolve())))
