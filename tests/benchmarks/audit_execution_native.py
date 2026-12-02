"""Read existing native receipts; optionally hard-link a verified build context."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile


def inspect_wheel(path: Path, expected_sha256: str, facade: Path | None = None) -> dict:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected_sha256:
        raise ValueError("wheel checksum differs from retained build receipt")
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        metadata, = (name for name in names if name.endswith(".dist-info/WHEEL"))
        tags = [line[5:] for line in archive.read(metadata).decode().splitlines() if line.startswith("Tag: ")]
        if not tags or any("linux" not in tag or not tag.endswith("x86_64") or not tag.startswith("cp314-") for tag in tags):
            raise ValueError("wheel is not the required CPython 3.14 Linux amd64 build")
        binaries = []
        for name in sorted(n for n in names if n.endswith(".so")):
            with archive.open(name) as stream:
                header = stream.read(20)
                if header[:4] != b"\x7fELF" or header[4:6] != b"\x02\x01" or int.from_bytes(header[18:20], "little") != 62:
                    raise ValueError("native wheel binary is not little-endian ELF64 x86_64")
                hasher = hashlib.sha256(header)
                while block := stream.read(1024**2):
                    hasher.update(block)
            binaries.append({"path": name, "bytes": archive.getinfo(name).file_size, "sha256": hasher.hexdigest()})
        if not binaries:
            raise ValueError("wheel contains no native binary")
        count = 0
        if facade is not None:
            for source in facade.rglob("*.py"):
                if "__pycache__" in source.parts:
                    continue
                name = "nautilus_trader/" + source.relative_to(facade).as_posix()
                if name not in names or archive.read(name) != source.read_bytes():
                    raise ValueError("wheel Python facade differs from pinned Nautilus source")
                count += 1
        return {"name": path.name, "bytes": path.stat().st_size, "sha256": digest,
                "tags": tags, "binaries": binaries, "facade_files_verified": count}


def audit(repo: Path, *, stage: Path | None = None) -> dict:
    def git(root, *args):
        return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()
    nautilus, alpha = repo / "vendor/nautilus_trader", repo / "vendor/py-alpha-lib"
    revisions = [git(root, "rev-parse", "HEAD") for root in (nautilus, alpha)]
    for root, revision in zip((nautilus, alpha), revisions, strict=True):
        if revision != git(repo, "rev-parse", "HEAD:" + root.relative_to(repo).as_posix()):
            raise ValueError("checked-out native vendor differs from #443 pin")
        subprocess.run(["git", "-C", str(root), "diff", "--quiet", "HEAD"], check=True)
    subprocess.run(["git", "-C", str(repo), "diff", "--quiet", "HEAD", "--",
                    "native/traderesearch_nautilus_runtime", "traderesearch_data/rust"], check=True)
    tree = git(repo, "ls-tree", "-r", "HEAD", "--", "native/traderesearch_nautilus_runtime", "traderesearch_data/rust")
    build_id = hashlib.sha256(("\n".join([*revisions, tree, "linux/amd64"]) + "\n").encode()).hexdigest()
    cache = repo / ".artifacts/nautilus-wheels"
    native_dir = cache / build_id
    native, = native_dir.glob("nautilus_trader-*.whl")
    standalone, = (cache / ("alpha-" + revisions[1])).glob("py_alpha_lib-*.whl")
    checksums = {}
    for line in (native_dir / "checksums.sha256").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        name = Path(name.lstrip("*"))
        original = name if name.is_absolute() else native_dir / name
        checksums[original.resolve()] = digest
    records = [inspect_wheel(native, checksums[native.resolve()], repo / "vendor/nautilus_trader/python/nautilus_trader"),
               inspect_wheel(standalone, checksums[standalone.resolve()])]
    if stage is not None:
        stage.mkdir(mode=0o700, parents=False, exist_ok=False)
        for source in (native, standalone):
            os.link(source, stage / source.name)
        receipt = stage / "checksums.sha256"
        receipt.write_text("".join(f"{row['sha256']}  {row['name']}\n" for row in records))
        receipt.chmod(0o600)
    return {"build_id": build_id, "platform": "linux/amd64", "nautilus_revision": revisions[0],
            "alpha_revision": revisions[1], "wheels": records,
            "wheel_bytes": sum(row["bytes"] for row in records),
            "source_identity_matches": True, "native_compilation_required": False,
            "stage_hardlinked": stage is not None, "linux_execution_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--stage", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.repo, stage=args.stage), indent=2))


if __name__ == "__main__":
    main()
