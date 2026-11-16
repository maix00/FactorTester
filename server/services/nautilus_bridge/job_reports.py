"""Publish native report files through the owning Job's storage path."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from server.jobs.artifacts import artifact_root
from server.jobs.models import JobRecord
from server.jobs.report_outputs.native_backtest import FACTOR_SERIES_FILE, FACTOR_SERIES_MANIFEST

_RECEIPT = "nautilus_receipt.json"
_CONTENT_TYPES = {
    ".html": "text/html",
    ".csv": "text/csv",
    ".gz": "application/gzip",
    ".json": "application/json",
}


def publish_native_job_report(
    repository: Any, record: JobRecord, directory: Path,
    receipt: dict[str, Any], *, mode: str,
) -> str | None:
    options = {
        "job_id": record.job_id,
        "attempt": record.attempt,
        "owner": record.owner,
        "owner_subject": record.owner_subject,
        "reports_dir": str(directory),
        "metadata": {"engine": "nautilus_trader", "mode": mode},
    }
    remote_publish = getattr(repository, "publish_report", None)
    if callable(remote_publish):
        # A remote execution node transfers files to the owning Manager,
        # which verifies and registers them. Its local paths are not durable.
        return remote_publish(**options)

    from server.jobs.storage.couchdb_reports import publish_job_report

    root = artifact_root()
    expected = {item["name"]: item for item in receipt["artifacts"]}
    paths = {path.name: path for path in directory.iterdir()}
    if paths.keys() != expected.keys() | {_RECEIPT}:
        raise ValueError("native report files differ from their receipt")

    metadata = []
    for name, path in sorted(paths.items()):
        if not path.is_file() or path.is_symlink():
            raise ValueError("native report entry must be a regular file")
        size = path.stat().st_size
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        item = expected.get(name)
        if item is not None and (size != item["size_bytes"] or digest != item["sha256"]):
            raise ValueError("native report file integrity check failed")
        metadata.append({
            "name": name,
            "relative_path": path.relative_to(root).as_posix(),
            "content_type": _CONTENT_TYPES[path.suffix],
            "content_hash": digest,
            "size_bytes": size,
        })
    ref = publish_job_report(**options)
    for artifact in metadata:
        repository.record_artifact(job_id=record.job_id, **artifact)
    return ref


def register_factor_artifacts(repository: Any, job_id: str, directory: Path) -> None:
    root = artifact_root()
    for name, content_type in (
        (FACTOR_SERIES_FILE, "application/gzip"),
        (FACTOR_SERIES_MANIFEST, "application/json"),
    ):
        path = directory / name
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        repository.record_artifact(
            job_id=job_id, name=name, relative_path=path.relative_to(root).as_posix(),
            content_type=content_type, content_hash=digest, size_bytes=path.stat().st_size,
        )
