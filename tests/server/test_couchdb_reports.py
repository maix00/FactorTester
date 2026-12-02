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
    document = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            import json
            self.reply(json.dumps({**document, '_rev':'1-a'}).encode())

        def do_PUT(self):
            length = int(self.headers["Content-Length"])
            digest = hashlib.sha256()
            remaining = length
            metadata_chunks = []
            while remaining:
                chunk = self.rfile.read(min(remaining, 8192))
                if not chunk:
                    break
                digest.update(chunk)
                if self.path == "/reports/report:job-1:1": metadata_chunks.append(chunk)
                remaining -= len(chunk)
            if metadata_chunks:
                import json
                document.update(json.loads(b"".join(metadata_chunks)))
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
    assert len(received) == 2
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


def test_existing_attempt_is_idempotent_but_never_rewritten():
    import json,urllib.error,pytest
    from dataclasses import replace
    report=ReportDocument('report:job:1','job','alice',metadata={'finite':5},
        attachments={'values.json':content_name(b'{}','json')},keycloak_resource_id='existing-keycloak-resource')
    store=CouchDBObjectStore('http://couch','reports');doc={**report.to_doc(),'_rev':'2-current','_attachments':{}}
    calls=[]
    def request(method,path,body=None,**kwargs):
        calls.append(method)
        if method=='PUT': raise urllib.error.HTTPError('http://couch',409,'conflict',{},None)
        return 200,json.dumps(doc).encode()
    store._request=request
    store.put_report(report)
    assert calls==['PUT','GET']
    for change in ({'owner':'bob'},{'metadata':{'finite':6}},{'attachments':{'different.json':content_name(b'[]','json')}}):
        calls.clear()
        with pytest.raises(ValueError,match='immutable JobAttempt'):
            store.put_report(replace(report,**change),overwrite=True)
        assert calls==['PUT','GET']  # no revised PUT, even with overwrite=True


def test_manifest_is_complete_before_first_write_and_duplicate_blobs_upload_once():
    writes=[]
    class Store(FakeStore):
        def put_report(self,report,**kwargs): writes.append(dict(report.attachments));super().put_report(report,**kwargs)
        def put_attachment(self,*args): writes.append(args[1]);super().put_attachment(*args)
    blob=b'same bytes';report=write_report(Store(),job_id='job',owner='alice',revision=1,metadata={},
        files={'a.json':(blob,'application/json'),'b.json':(blob,'application/json')})
    assert writes[0]==report.attachments and len(writes[0])==2
    assert writes[1:]==[content_name(blob,'json')]


def test_content_addressed_bytes_are_checked_before_write_and_after_read():
    import pytest
    store=CouchDBObjectStore('http://couch','reports');calls=[]
    def request(method,path,body=None,**kwargs): calls.append(method);return 200,b'corrupt'
    store._request=request
    name=content_name(b'expected','json')
    with pytest.raises(ValueError,match='bytes differ'): store.put_attachment('r',name,b'corrupt','application/json')
    assert not calls
    with pytest.raises(ValueError,match='stored attachment differs'): store.get_attachment('r',name)


def test_attachment_retry_preserves_stream_position_and_does_not_rewrite(tmp_path):
    import json
    path=tmp_path/'result.json';path.write_bytes(b'actual bounded file')
    name=content_name(path.read_bytes(),'json');store=CouchDBObjectStore('http://couch','reports');calls=[]
    def request(method,path,body=None,**kwargs):
        calls.append(method)
        return 200,json.dumps({'_rev':'2-a','attachments':{'result.json':name},'_attachments':{name:{'length':19}}}).encode()
    store._request=request
    with path.open('rb') as stream:
        store.put_attachment('r',name,stream,'application/json')
        assert stream.tell()==0
    assert calls==['GET']


def test_equal_blob_winning_a_revision_race_is_idempotent():
    import json,urllib.error
    blob=b'constant';name=content_name(blob,'json');store=CouchDBObjectStore('http://couch','reports');calls=[]
    def request(method,path,body=None,**kwargs):
        calls.append(method)
        if method=='PUT': raise urllib.error.HTTPError('http://couch',409,'race',{},None)
        return 200,json.dumps({'_rev':'2-a','attachments':{'result.json':name},'_attachments':{name:{}} if len(calls)>1 else {}}).encode()
    store._request=request;store.put_attachment('r',name,blob,'application/json')
    assert calls==['GET','PUT','GET']


def test_content_addressed_but_undeclared_blob_cannot_extend_a_report():
    import json,pytest
    store=CouchDBObjectStore('http://couch','reports');calls=[]
    def request(method,path,*args,**kwargs): calls.append(method);return 200,json.dumps({'attachments':{}}).encode()
    store._request=request
    with pytest.raises(ValueError,match='not declared'):
        store.put_attachment('r',content_name(b'new','json'),b'new','application/json')
    assert calls==['GET']


def test_frozen_job_hash_mismatch_prevents_any_central_write():
    import pytest
    class Store:
        def put_report(self,*a,**k): raise AssertionError('must validate all frozen hashes before write')
    with pytest.raises(ValueError,match='frozen Job artifact hash'):
        write_report(Store(),job_id='job',owner='owner',revision=1,metadata={},
            files={'values.json':(b'{}','application/json')},expected_content_hashes={'values.json':'0'*64})
