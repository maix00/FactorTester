from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from server.jobs.storage.couchdb_reports import (
    CouchDBObjectStore, ReportDocument, content_name, publish_job_report, write_report,
)


class FakeStore(CouchDBObjectStore):
    def __init__(self):
        super().__init__("http://couch", "reports")
        self.docs = {}
        self.files = {}

    def put_attachment(self, report_ref, name, data, content_type):
        self.files[(report_ref, name)] = (data, content_type)

    def put_report(self, report, *, overwrite=False):
        self.docs[report.report_ref] = report


def test_report_uses_content_addressed_attachments():
    html = b"<html>report</html>"
    store = FakeStore()
    report = write_report(
        store, job_id="job-1", owner="alice", revision=2,
        metadata={"kind": "backtest"},
        files={"tearsheet.html": (html, "text/html")},
    )
    assert report.report_ref == "report:job-1:2"
    assert report.attachments["tearsheet.html"] == content_name(html, "html")
    assert store.files[(report.report_ref, report.attachments["tearsheet.html"])][0] == html


def test_replication_uses_continuous_database_copy():
    config = CouchDBObjectStore("http://a", "ft_objects").replication_config(
        "http://b/ft_objects", continuous=True,
    )
    assert config == {
        "source": "http://a/ft_objects", "target": "http://b/ft_objects",
        "continuous": True,
    }


def test_conflict_resolution_deletes_non_winning_branches():
    store = FakeStore()
    calls = []
    store.conflicts = lambda ref: ["2-a", "2-b"]
    def request(method, path, body=None, content_type="application/json"):
        calls.append((method, path)); return 200, b"{}"
    store._request = request
    assert store.resolve_conflicts("report:r:1", keep_rev="2-a") == ["2-a", "2-b"]
    assert calls == [("DELETE", "report:r:1?rev=2-b")]


def test_job_test_report_document_kind_is_explicit():
    from server.jobs.storage.couchdb_reports import JobTestReportDocument
    assert JobTestReportDocument("r", "j", "alice").to_doc()["kind"] == "job_test_report"


def test_report_directory_upload_streams_file_with_fixed_length(tmp_path, monkeypatch):
    report_path = tmp_path / "orders.csv"
    report_path.write_bytes(b"client_order_id,status\n" + b"one,FILLED\n" * 150_000)
    size = report_path.stat().st_size
    with report_path.open("rb") as report:
        expected = hashlib.file_digest(report, "sha256").hexdigest()

    def no_read_bytes(_):
        raise AssertionError("publication must read bounded blocks from report files")

    monkeypatch.setattr(Path, "read_bytes", no_read_bytes)
    monkeypatch.setattr("server.identity.auth_mode.keycloak_enabled", lambda: False)
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.reply(b'{"_rev":"1-a"}')

        def do_PUT(self):
            length = int(self.headers["Content-Length"])
            digest = hashlib.sha256()
            remaining = length
            while remaining:
                chunk = self.rfile.read(min(remaining, 8192))
                if not chunk:
                    break
                digest.update(chunk)
                remaining -= len(chunk)
            received.append((
                self.path, length, remaining, digest.hexdigest(),
                self.headers.get("Transfer-Encoding"),
            ))
            self.reply(b'{"ok":true}')

        def reply(self, body):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            store = CouchDBObjectStore(f"http://127.0.0.1:{server.server_port}", "reports")
            assert publish_job_report(
                job_id="job-1", attempt=1, owner="alice", reports_dir=str(tmp_path), store=store,
            ) == "report:job-1:1"
        finally:
            server.shutdown()
            thread.join()
    assert len(received) == 3
    assert received[1] == (
        f"/reports/report:job-1:1/{expected}.csv?rev=1-a", size, 0, expected, None,
    )


def test_explicit_report_subset_excludes_other_result_files(tmp_path):
    store = FakeStore()
    (tmp_path / "orders.csv").write_text("id,status\n")
    (tmp_path / "factor_series_manifest.json").write_text("{}")
    ref = publish_job_report(
        job_id="job-1", attempt=1, owner="alice", reports_dir=str(tmp_path),
        file_names=["orders.csv"], store=store,
    )
    assert set(store.docs[ref].attachments) == {"orders.csv"}
