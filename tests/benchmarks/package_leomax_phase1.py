"""Seal committed source and verified binary inputs for the authorized LeoMax run."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile

from tests.benchmarks.audit_execution_native import audit
from tests.benchmarks.plan_linux_execution_acceptance import expected_inputs

TOPS = ("server", "tools", "sources", "traderesearch_data", "scripts", "tests", "settings.py")
RECIPE = "tests/benchmarks/fixtures/worker-runtime"


def validate_seed(path: Path) -> None:
    if path.stat().st_size > 1024**2:
        raise ValueError("fixture seed exceeds byte budget")
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as database:
        tables = {row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables != {"local_cnfutures_products", "factor_family_sources", "factor_family_source_metadata"}:
            raise ValueError("fixture seed contains unrelated tables")
        products = database.execute("SELECT _product_name FROM local_cnfutures_products ORDER BY 1").fetchall()
        if products != [("T.CFE",), ("TL.CFE",)] or any(database.execute("SELECT count(*) FROM " + table).fetchone()[0]
                                                          for table in ("factor_family_sources", "factor_family_source_metadata")):
            raise ValueError("fixture seed contains unrelated records")


def selected_source(name: str) -> bool:
    if name.split("/", 1)[0] not in TOPS:
        return False
    if name.startswith("tests/"):
        return name.endswith(".py") or name in {
            RECIPE + ".Dockerfile", RECIPE + ".Dockerfile.dockerignore", RECIPE + "-requirements.txt"}
    return name.endswith((".py", ".json", ".toml"))


def link_wheels(source: Path, target: Path) -> dict[str, str]:
    target.mkdir()
    hashes = {}
    for line in (source / "checksums.sha256").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        name = name.lstrip("*")
        if Path(name).name != name or not name.endswith(".whl"):
            raise ValueError("wheel manifest must contain only flat relative wheel names")
        path = source / name
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("wheel bytes changed")
        os.link(path, target / name)
        hashes[name] = digest
    (target / "checksums.sha256").write_text("".join(f"{digest}  {name}\n" for name, digest in sorted(hashes.items())))
    return hashes


def package(repo: Path, output: Path, python_wheels: Path, native_wheels: Path, metadata: Path) -> dict:
    validate_seed(metadata)
    subprocess.run(["git", "-C", str(repo), "diff", "--quiet", "HEAD", "--", *TOPS], check=True)
    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    native = audit(repo)
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    source = output / "source"
    source.mkdir()
    process = subprocess.Popen(["git", "-C", str(repo), "archive", "HEAD", *TOPS], stdout=subprocess.PIPE)
    total = 0
    seen = set()
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for item in archive:
                if not selected_source(item.name) or item.isdir():
                    continue
                relative = Path(item.name)
                if (not item.isfile() or relative.is_absolute() or ".." in relative.parts
                        or any(char in item.name for char in '<>:"\\|?*') or item.name.casefold() in seen):
                    raise ValueError("unsupported portable source path")
                seen.add(item.name.casefold())
                total += item.size
                if item.size > 8 * 1024**2 or total > 64 * 1024**2:
                    raise ValueError("source context exceeds byte budget")
                destination = source / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(item) as stream, destination.open("xb") as file:
                    shutil.copyfileobj(stream, file, 1024**2)
        if process.wait(timeout=10):
            raise RuntimeError("committed source export failed")
    finally:
        process.stdout.close()
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
    py_hashes = link_wheels(python_wheels, output / "python-wheels")
    py_receipt = json.loads((python_wheels / "pypi-receipt.json").read_text())
    if py_hashes != {row["name"]: row["sha256"] for row in py_receipt["wheels"]}:
        raise ValueError("Python wheel context differs from verified PyPI inputs")
    native_hashes = link_wheels(native_wheels, output / "native-wheels")
    if native_hashes != {row["name"]: row["sha256"] for row in native["wheels"]}:
        raise ValueError("native context differs from exact current source build")
    shutil.copyfile(python_wheels / "pypi-receipt.json", output / "python-wheels/pypi-receipt.json")
    (output / "seed").mkdir()
    shutil.copyfile(metadata, output / "seed/metadata.sqlite")
    expected = expected_inputs(repo, requirements_profile=source / (RECIPE + "-requirements.txt"))
    if expected["source_revision"] != revision:
        raise RuntimeError("source HEAD changed while packaging")
    files = {}
    for path in sorted(output.rglob("*")):
        if path.is_file():
            with path.open("rb") as stream:
                files[path.relative_to(output).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = {"expected": expected, "files": files, "source_bytes": total,
                "extension_sha256": next(row["sha256"] for row in native["wheels"][0]["binaries"] if "_libnautilus" in row["path"]),
                "native_build_id": native["build_id"], "production_credentials_included": False}
    (output / "bundle-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    logical = sum(path.stat().st_size for path in output.rglob("*") if path.is_file())
    if logical > 512 * 1024**2:
        raise ValueError("bundle exceeds byte budget")
    packed = Path(str(output) + ".tar")
    with packed.open("xb") as file, tarfile.open(fileobj=file, mode="w", dereference=True) as archive:
        for path in sorted(output.rglob("*")):
            if path.is_file():
                archive.add(path, arcname=path.relative_to(output).as_posix(), recursive=False)
    with packed.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"archive": str(packed), "archive_bytes": packed.stat().st_size, "sha256": digest,
            "bundle_bytes": logical, "source_revision": revision, "files": len(files),
            "source_bytes": total, "native_build_id": native["build_id"], "docker_executed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    for name in ("output", "python-wheels", "native-wheels", "metadata"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(package(args.repo, args.output, args.python_wheels, args.native_wheels, args.metadata), indent=2))


if __name__ == "__main__":
    main()
