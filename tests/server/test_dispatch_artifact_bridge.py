"""Generic local sink protocol; not authentication or broker acceptance."""

from pathlib import Path
from types import SimpleNamespace
import pytest
from server.jobs.dispatch.artifact_events import DispatchEventSink
from server.jobs.dispatch.artifact_sink import _WorkerSink


@pytest.mark.parametrize("retention", ["full", "summary"])
def test_core_result_registered_once_without_summary_overwrite(
    tmp_path, monkeypatch, retention
):
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path))
    calls = []
    context = SimpleNamespace(
        job_id="bridge-job",
        repository=SimpleNamespace(record_artifact=lambda **kw: calls.append(kw)),
        report_progress=lambda **kw: True,
        cancel_requested=lambda: False,
    )
    receiver = DispatchEventSink(context)
    sink = _WorkerSink(
        "bridge-job",
        receiver,
        artifact_root=str(tmp_path),
        retention_mode=retention,
        output_requests=[],
    )
    full = {
        "members": [
            {"product_ref": "example:1", "pool": "watch", "reason": "missing evidence"}
        ],
        "orders": [],
    }
    sink.emit_core_artifact("result", full)
    sink.emit_result_summary({"member_count": 1, "orders": []})
    assert [c["name"] for c in calls] == ["result"]
    import json, hashlib

    path = tmp_path / calls[0]["relative_path"]
    assert json.loads(path.read_text()) == full
    assert hashlib.sha256(path.read_bytes()).hexdigest() == calls[0]["content_hash"]
    assert receiver.result == {"member_count": 1, "orders": []}


def test_wrong_job_or_invalid_artifact_path_cannot_register(tmp_path, monkeypatch):
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path))
    calls = []
    context = SimpleNamespace(
        job_id="correct",
        repository=SimpleNamespace(record_artifact=lambda **kw: calls.append(kw)),
    )
    receiver = DispatchEventSink(context)
    with pytest.raises(ValueError, match="different Job"):
        receiver.put({"job_id": "wrong", "event": "result", "data": {}})
    with pytest.raises(ValueError, match="path"):
        receiver.put(
            {
                "job_id": "correct",
                "event": "artifact",
                "data": {"relative_path": "../outside.json"},
            }
        )
    assert calls == []


def test_dispatch_matching_checks_every_frozen_identity_field():
    from dataclasses import replace
    from server.jobs.dispatch.contract import DispatchMessage

    message = DispatchMessage("frozen", 1, "isolated", "a" * 64, "b" * 64, 8001)
    record = SimpleNamespace(
        job_id="frozen",
        attempt=1,
        deployment_id="isolated",
        run_spec_hash="a" * 64,
        job_spec_hash="b" * 64,
        service_port=8001,
    )
    assert message.matches(record)
    for field, value in [
        ("job_id", "other"),
        ("attempt", 2),
        ("deployment_id", "other"),
        ("run_spec_hash", "c" * 64),
        ("job_spec_hash", "c" * 64),
        ("service_port", 8002),
    ]:
        assert not replace(message, **{field: value}).matches(record)
