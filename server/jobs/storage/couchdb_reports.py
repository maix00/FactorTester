"""CouchDB-backed **Job test/backtest reports**, not Research Reports.

A Job report is the immutable output of one JobAttempt (tearsheet, orders,
fills, ...).  A Research Report is the independently authored research-space
document under ``apple/.../ResearchReport`` and is not stored here.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.request
from collections.abc import Iterable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Iterator


def content_name(data: bytes, suffix: str) -> str:
    return f"{hashlib.sha256(data).hexdigest()}.{suffix.lstrip('.')}"


@dataclass
class JobTestReportDocument:
    """One JobAttempt's immutable test/backtest report (not a Research Report)."""
    report_ref: str
    job_id: str
    owner: str
    schema_version: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)
    attachments: dict[str, str] = field(default_factory=dict)
    keycloak_resource_id: str = ""
    owner_subject: str = field(default="", repr=False, compare=False)

    def to_doc(self) -> dict[str, Any]:
        return {
            "_id": self.report_ref,
            "schema_version": self.schema_version,
            "kind": "job_test_report",  # legacy docs use "report"
            "job_id": self.job_id,
            "owner": self.owner,
            "metadata": dict(self.metadata),
            "attachments": dict(self.attachments),
            **({"keycloak_resource_id": self.keycloak_resource_id}
               if self.keycloak_resource_id else {}),
            "content_sha256": hashlib.sha256(
                json.dumps(self.metadata, sort_keys=True).encode()
            ).hexdigest(),
        }


class CouchDBObjectStore:
    def __init__(self, base_url: str, database: str, *, username="", password="",
                 timeout: float = 10.0) -> None:
        import urllib.parse
        parsed = urllib.parse.urlparse(base_url)
        if parsed.username is not None:
            username = urllib.parse.unquote(parsed.username)
            password = urllib.parse.unquote(parsed.password or "")
            base_url = urllib.parse.urlunparse((
                parsed.scheme, f"{parsed.hostname}:{parsed.port}" if parsed.port else parsed.hostname,
                parsed.path, "", "", "",
            ))
        self.base_url = base_url.rstrip("/")
        self.database = database.strip("/")
        self.username = username
        self.password = password
        self.timeout = timeout

    def _request(self, method: str, path: str, body: bytes | BinaryIO | None = None,
                 content_type: str = "application/json", *,
                 maximum_bytes: int | None = None) -> tuple[int, bytes]:
        if maximum_bytes is not None and (type(maximum_bytes) is not int or maximum_bytes < 0):
            raise ValueError('invalid CouchDB response byte limit')
        headers = {"Content-Type": content_type, "Accept": "application/json"}
        if body is not None and not isinstance(body, bytes):
            headers["Content-Length"] = str(os.fstat(body.fileno()).st_size - body.tell())
        request = urllib.request.Request(
            f"{self.base_url}/{self.database}/{path.lstrip('/')}",
            data=body, method=method, headers=headers,
        )
        if self.username:
            token = base64.b64encode(
                f"{self.username}:{self.password}".encode()
            ).decode()
            request.add_header("Authorization", f"Basic {token}")
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            raw = response.read() if maximum_bytes is None else response.read(maximum_bytes + 1)
            if maximum_bytes is not None and len(raw) > maximum_bytes:
                raise ValueError('CouchDB response exceeds its byte limit')
            return response.status, raw

    def put_report(self, report: JobTestReportDocument, *, overwrite: bool = False) -> None:
        from server.identity.auth_mode import keycloak_enabled
        if keycloak_enabled() and not report.keycloak_resource_id:
            from server.identity.keycloak_authorization import ensure_keycloak_resource

            report.keycloak_resource_id = ensure_keycloak_resource(
                resource_type="job_test_report", resource_ref=report.report_ref,
                owner_subject=report.owner_subject,
            )
        doc = report.to_doc()
        # ``overwrite`` is retained for caller compatibility, never permission
        # to replace immutable JobAttempt facts. Couch-managed revisions and
        # attachment transport metadata are excluded from the comparison.
        try:
            self._request("PUT", report.report_ref, json.dumps(doc).encode())
        except urllib.error.HTTPError as exc:
            if exc.code != 409:
                raise
            current = self.get_report(report.report_ref)
            if any(current.get(key) != value for key, value in doc.items()):
                raise ValueError("immutable JobAttempt report differs; publish a new attempt") from exc

    def put_attachment(self, report_ref: str, name: str, data: bytes | BinaryIO,
                       content_type: str) -> None:
        expected = name.partition(".")[0]
        if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
            raise ValueError("report attachment requires a SHA256 content name")
        if isinstance(data, bytes):
            actual = hashlib.sha256(data).hexdigest()
        else:
            position = data.tell()
            try:
                actual = hashlib.file_digest(data, "sha256").hexdigest()
            finally:
                data.seek(position)
        if actual != expected:
            raise ValueError("report attachment bytes differ from content name")
        _, raw = self._request("GET", report_ref)
        current = json.loads(raw)
        declared = current.get("attachments")
        if not isinstance(declared, dict) or name not in declared.values():
            raise ValueError("attachment is not declared by immutable report manifest")
        if name in current.get("_attachments", {}):
            return
        try:
            self._request("PUT", f"{report_ref}/{name}?rev={current['_rev']}", data,
                          content_type=content_type)
        except urllib.error.HTTPError as exc:
            if exc.code != 409 or name not in self.get_report(report_ref).get("_attachments", {}):
                raise

    def get_report(self, report_ref: str) -> dict[str, Any]:
        _, raw = self._request("GET", report_ref)
        return json.loads(raw)

    def conflicts(self, report_ref: str) -> list[str]:
        _, raw = self._request("GET", f"{report_ref}?conflicts=true")
        return list(json.loads(raw).get("_conflicts") or [])

    def resolve_conflicts(self, report_ref: str, *, keep_rev: str) -> list[str]:
        """Keep one winning revision and delete other conflict branches."""
        conflicts = self.conflicts(report_ref)
        for revision in conflicts:
            if revision != keep_rev:
                self._request("DELETE", f"{report_ref}?rev={revision}")
        return self.conflicts(report_ref)

    def get_attachment(self, report_ref: str, name: str) -> bytes:
        raw = self._request("GET", f"{report_ref}/{name}")[1]
        expected = name.partition(".")[0]
        if (len(expected) == 64 and all(char in "0123456789abcdef" for char in expected)
                and hashlib.sha256(raw).hexdigest() != expected):
            raise ValueError("stored attachment differs from SHA256 content name")
        return raw

    def start_replication(self, target_url: str, *, continuous: bool = True,
                          filter: str = "") -> dict[str, Any]:
        body = self.replication_config(
            target_url, continuous=continuous, filter=filter,
        )
        request = urllib.request.Request(
            f"{self.base_url}/_replicate", data=json.dumps(body).encode(),
            method="POST", headers={"Content-Type": "application/json"},
        )
        if self.username:
            token = base64.b64encode(
                f"{self.username}:{self.password}".encode()
            ).decode()
            request.add_header("Authorization", f"Basic {token}")
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read())

    def replication_config(self, target_url: str, *, continuous: bool = True,
                           filter: str = "") -> dict[str, Any]:
        source = f"{self.base_url}/{self.database}"
        return {
            "source": source, "target": target_url.rstrip("/"),
            "continuous": bool(continuous),
            **({"filter": filter} if filter else {}),
        }


@contextmanager
def _attachment(source: bytes | Path, suffix: str) -> Iterator[tuple[str, bytes | BinaryIO]]:
    if isinstance(source, bytes):
        yield content_name(source, suffix), source
        return
    # Hash and transfer from the same open file. Keep the full report on disk.
    with source.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
        handle.seek(0)
        yield f"{digest}.{suffix}", handle


def write_report(store: CouchDBObjectStore, *, job_id: str, owner: str,
                 revision: int, metadata: dict[str, Any],
                 files: dict[str, tuple[bytes | Path, str]],
                 owner_subject: str = "",
                 expected_content_hashes: dict[str, str] | None = None) -> JobTestReportDocument:
    report = JobTestReportDocument(
        report_ref=f"report:{job_id}:{int(revision)}", job_id=job_id,
        owner=owner, metadata=dict(metadata), owner_subject=owner_subject,
    )
    # Compute content names from the same open handles to transfer. Freeze the
    # entire logical-name/content mapping before creating the document; retries
    # cannot replace it with a different result or clear a completed manifest.
    with ExitStack() as stack:
        if expected_content_hashes is not None and set(expected_content_hashes) != set(files):
            raise ValueError("report frozen artifact manifest differs from selected files")
        prepared = []
        for name, (source, content_type) in files.items():
            suffix = name.rsplit(".", 1)[-1] if "." in name else "bin"
            stored, body = stack.enter_context(_attachment(source, suffix))
            if expected_content_hashes is not None and stored.partition('.')[0] != expected_content_hashes[name]:
                raise ValueError("report bytes differ from frozen Job artifact hash")
            report.attachments[name] = stored
            prepared.append((stored, body, content_type))
        store.put_report(report)
        uploaded = set()
        for stored, body, content_type in prepared:
            if stored in uploaded:
                continue
            store.put_attachment(report.report_ref, stored, body, content_type)
            uploaded.add(stored)
    return report


def publish_job_report(*, job_id: str, attempt: int, owner: str,
                       reports_dir: str, metadata: dict[str, Any] | None = None,
                       store: CouchDBObjectStore | None = None,
                       owner_subject: str = "",
                       file_names: Iterable[str] | None = None) -> str | None:
    """Publish a completed Job report directory; None when CouchDB is not configured."""
    if store is None:
        url = os.environ.get("FACTORTESTER_COUCHDB_URL", "").strip()
        if not url:
            return None
        store = CouchDBObjectStore(
            url, os.environ.get("FACTORTESTER_COUCHDB_DB", "ft_objects").strip(),
            username=os.environ.get("FACTORTESTER_COUCHDB_USER", ""),
            password=os.environ.get("FACTORTESTER_COUCHDB_PASSWORD", ""),
        )
    root = Path(reports_dir)
    files = {}
    if file_names is None:
        paths = sorted(root.iterdir())
    else:
        names = sorted(file_names)
        if any(Path(name).name != name or name in {"", ".", ".."} for name in names):
            raise ValueError("report files require plain names")
        paths = [root / name for name in names]
        if any(not path.is_file() or path.is_symlink() for path in paths):
            raise ValueError("report selection contains a missing or non-regular file")
    for path in paths:
        if path.is_file():
            content_type = {
                ".html": "text/html",
                ".gz": "application/gzip",
                ".json": "application/json",
            }.get(path.suffix, "text/csv")
            files[path.name] = (path, content_type)
    if not files:
        return None
    report = write_report(
        store, job_id=job_id, owner=owner, revision=max(1, int(attempt)),
        metadata={"kind": "nautilus_report", **(metadata or {})}, files=files,
        owner_subject=owner_subject,
    )
    return report.report_ref


# Backward-compatible name; new code should use JobTestReportDocument.
ReportDocument = JobTestReportDocument
