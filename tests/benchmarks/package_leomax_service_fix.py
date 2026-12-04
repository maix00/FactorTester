"""Tiny readonly service-fixture delta, keeping the original v2 source sealed."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import tarfile
from tests.benchmarks.package_leomax_managed_runner_patch import package as runner_packet,BASE_MANIFEST
from tests.benchmarks.managed_job_realm import definition
from tests.benchmarks.run_leomax_managed_job import SERVICE_FAILURE_SHA,SOURCE_PATCHES


def package(root,output,*,require_clean=True):
    root=Path(root);output=Path(output)
    runner_packet(root,output,require_clean=require_clean)
    for name in ('managed_job_realm.py','managed_job_containers.py','managed_job_probe.py'):
        (output/name).write_bytes((root/'tests/benchmarks'/name).read_bytes())
    for path in SOURCE_PATCHES:
        target=output/'source'/path;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((root/path).read_bytes())
    realm=output/'realm/import';realm.mkdir(parents=True)
    (realm/'tr443-isolated-realm.json').write_text(json.dumps(definition(),indent=2)+'\n')
    instructions=(output/'RUN.md').read_text()
    instructions=instructions.replace('# Runner-only receipt-contract patch','# Local report GET identity repair: NEW synthetic run requires approval')
    instructions=instructions.replace('No application source, wheel or image is copied or rebuilt.',
        'Three reviewed application modules are overlaid read-only at existing source file targets; no wheel or image is rebuilt.')
    marker='$arguments = @('
    lookup=f'''$previous = @(Get-ChildItem $root -Directory -Filter 'tr443-managed-job-*' | ForEach-Object {{
    $receipt = Join-Path $_.FullName 'result.json'
    if (Test-Path -LiteralPath $receipt -PathType Leaf) {{ Get-Item -LiteralPath $receipt }}
}} | Where-Object {{
    (Get-FileHash $_.FullName -Algorithm SHA256).Hash -eq '{SERVICE_FAILURE_SHA}'
}})
if ($previous.Count -ne 1) {{ throw 'Exactly one original startup failure receipt required' }}
'''
    instructions=instructions.replace(marker,lookup+marker)
    instructions=instructions.replace("    '--packet-root', $packet,", "    '--packet-root', $packet,\n    '--service-patch-root', (Get-Location).Path,\n    '--expected-service-patch-manifest-sha256', (Get-FileHash .\\manifest.json -Algorithm SHA256).Hash.ToLowerInvariant(),\n    '--previous-result', $previous[0].FullName,")
    instructions=instructions.replace('python -B @arguments\n', '# Only after Max authorizes a NEW isolated synthetic end-to-end run:\n# python -B @arguments\n')
    instructions=instructions.replace("if ($LASTEXITCODE -ne 0) { throw 'Whole-chain run failed; preserve printed receipt and logs' }", "# After an explicitly approved full run, preserve its printed receipt and logs.")
    instructions+='''
This packet does not restore the old ephemeral realm or grants. The original
seven successful stages remain evidence. A fresh run creates a legitimate new
fixture identity, Job, owner resource and CouchDB state; it must not rewrite old
ownership or claim an old-report reader-only resume. Do not start the full run
until Max explicitly approves that fresh isolated synthetic run. Preflight only
checks files and resource contracts, not execution authorization.

The archive and this directory remain counted siblings, outside the unchanged v2.
Independently verify the patch archive and manifest hashes before these commands.
Only four reviewed acceptance drivers, the generated realm and three server
modules listed in manifest.source_patches are transferred. No Alpha/Nautilus
source, wheel or image is resent. The original v2 files remain unchanged; the
effective application includes explicit read-only file overlays. The new readonly fixture
bind is /shared-cache/service-patch, under a precreated directory of owned state.
Root/source remain readonly. Runtime and independent reader use the same sealed
delta; the original owner/admission/UMA contracts are unchanged.

The exact previous failure receipt is required. Its cumulative peak 3899401913
bytes is inherited, never a new baseline. All old evidence remains counted.
4GiB total less 256MiB reserve leaves 127129927 bytes before this small delta;
actual full-root accounting and 64MiB prospective admission still decide startup.
Nothing here certifies successful Linux service startup or the full Job chain.
'''
    (output/'RUN.md').write_text(instructions,encoding='utf-8')
    manifest=json.loads((output/'manifest.json').read_text())
    manifest.update(purpose='isolated-service-startup-fix',base_packet_manifest_sha256=BASE_MANIFEST,
        previous_result_sha256=SERVICE_FAILURE_SHA,application_payload_changed=True,source_patches=list(SOURCE_PATCHES),
        files={p.relative_to(output).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(output.rglob('*')) if p.is_file() and p!=output/'manifest.json'})
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    archive=output.with_suffix('.tar.gz')
    # runner_packet owns this newly created archive; no existing packet is replaced.
    with tarfile.open(archive,'w:gz') as tar:
        for path in sorted(output.rglob('*')):
            if path.is_file():tar.add(path,arcname=path.relative_to(output).as_posix(),recursive=False)
    return dict(archive=str(archive.resolve()),archive_bytes=archive.stat().st_size,
        expanded_bytes=sum(p.stat().st_size for p in output.rglob('*') if p.is_file()),
        archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        manifest_sha256=hashlib.sha256((output/'manifest.json').read_bytes()).hexdigest(),
        runner_sha256=manifest['files']['run_leomax_managed_job.py'],source_revision=manifest['source_revision'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(package(Path(__file__).resolve().parents[2],args.output.resolve())))
