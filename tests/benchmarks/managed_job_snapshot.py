"""Bounded first-party source snapshot for an offline managed-Job acceptance.

No vendor/native binaries, markets, user data, credentials, Git history or cache.
Only tracked Python source plus the Manager's declarative skill catalog is copied.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOTS=('server','tools','sources','traderesearch_data','scripts','settings.py','start_server.py','product_docs')
RESOURCES={'server/manager/skills/catalog.json'}
MAX_SOURCE_BYTES=24*1024**2
MAX_FILES=3000


def snapshot(root,output,*,data_root='/shared-cache/data',database='/shared-cache/jobs.sqlite'):
    root=Path(root);output=Path(output)
    if output.exists(): raise ValueError('fresh snapshot output required')
    manifest=json.loads((root/'product_docs/manifest.json').read_text())
    references={path for section in manifest['sections'] for page in section['pages'] for path in page.get('canonical_paths',[])}
    paths=subprocess.check_output(['git','ls-files','-z','--',*ROOTS,*sorted(references)],cwd=root).decode().split('\0')
    files=[]
    for name in paths:
        p=root/name
        referenced=any(name==ref.rstrip('/') or name.startswith(ref.rstrip('/')+'/') for ref in references)
        allowed_resource=(name.startswith('product_docs/') or referenced) and p.suffix in {'.md','.json','.swift','.ts','.tsx','.css','.toml','.yml','.yaml'}
        if p.is_symlink(): raise ValueError('source snapshot forbids symbolic links')
        if p.is_file() and (p.suffix=='.py' or name in RESOURCES or allowed_resource): files.append((name,p.stat().st_size))
    total=sum(size for _,size in files)
    if total>MAX_SOURCE_BYTES or len(files)>MAX_FILES: raise ValueError('source snapshot exceeds bounded allowance')
    source=output/'source';source.mkdir(parents=True)
    for name,_ in files:
        target=source/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,target)
    revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
    # Like the admitted runtime distribution, this is a sealed source snapshot,
    # not a Git checkout; runtime source identity is the independently sealed SHA.
    (source/'.git').write_text('sealed acceptance snapshot, not a Git checkout\n')
    (source/'.deployment-revision').write_text(revision+'\n')
    (output/'.settings').write_text(json.dumps({'data_dir':data_root,'sqlite_db_path':database})+'\n')
    return dict(source_revision=revision,files=len(files),bytes=total,
        file_sha256={p.relative_to(output).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in sorted(output.rglob('*')) if p.is_file()})
