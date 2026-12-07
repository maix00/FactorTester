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


def _artifact_metadata(path: Path, expected: dict[str, Any] | None = None) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        raise ValueError("native report entry must be a regular file")
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    size = path.stat().st_size
    if expected is not None and (size != expected["size_bytes"] or digest != expected["sha256"]):
        raise ValueError("native report file integrity check failed")
    return {
        "name": path.name,
        "relative_path": path.relative_to(artifact_root()).as_posix(),
        "content_type": _CONTENT_TYPES[path.suffix],
        "content_hash": digest,
        "size_bytes": size,
    }


def publish_native_job_outputs(
    repository: Any, record: JobRecord, directory: Path, *,
    receipt: dict[str, Any] | None, factor_series: dict[str, Any] | None, mode: str,
) -> str | None:
    """Validate and register the requested output files for this Job."""
    if not receipt and factor_series is None:
        return None

    from .replay.factor_artifacts import factor_artifact_directory

    factors = []
    if factor_series is not None:
        factor_dir = factor_artifact_directory(directory)
        factors = [
            _artifact_metadata(factor_dir / FACTOR_SERIES_FILE, factor_series),
            _artifact_metadata(factor_dir / FACTOR_SERIES_MANIFEST),
        ]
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
        ref = remote_publish(**options) if receipt else None
        for artifact in factors:
            repository.record_artifact(job_id=record.job_id, **artifact)
        return ref

    ref = None
    reports = []
    if receipt:
        from server.jobs.storage.couchdb_reports import publish_job_report

        expected = {item["name"]: item for item in receipt["artifacts"]}
        paths = {path.name: path for path in directory.iterdir()}
        if paths.keys() != expected.keys() | {_RECEIPT}:
            raise ValueError("native report files differ from their receipt")
        reports = [_artifact_metadata(path, expected.get(name)) for name, path in sorted(paths.items())]
        ref = publish_job_report(**options)
    repository.record_artifacts(
        job_id=record.job_id, attempt=record.attempt, artifacts=[*reports, *factors],
    )
    return ref
