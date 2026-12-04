"""Concurrent completed reads must not replace a normal live-policy denial."""
from __future__ import annotations

import hashlib
import time

import pytest

from server.manager.data_plane import origin
from server.manager.data_plane.context import DataPlaneRuntime
from server.manager.storage.transfers import TransferAttemptStore, TransferStore, TransferTicketStore
from server.manager.transfers.coordinator import DownloadRequest, TransferCoordinator
from server.manager.transfers.models import AttemptStatus, TransferStatus
from server.manager.transfers.planner import NodeEndpoint


def _runtime(tmp_path):
    database = tmp_path / "transfers.sqlite"
    name, raw, now = "isolated-a", b"fixture", time.time()
    coordinator = TransferCoordinator(
        manager_id=name, client_data_endpoint="http://placeholder:7997",
        requests=TransferStore(database, server_id=name),
        attempts=TransferAttemptStore(database, server_id=name),
        tickets=TransferTicketStore(database, server_id=name),
    )
    access = coordinator.prepare_download(
        DownloadRequest(idempotency_key="fixture", principal="synthetic-owner", storage_server_id=name,
                        job_id="synthetic-job", artifact_name="result.bin", expected_size=len(raw),
                        expected_sha256=hashlib.sha256(raw).hexdigest(), expires_at=4_000_000_000),
        endpoints={name: NodeEndpoint(server_id=name, peer_data_endpoint="http://placeholder:17997",
                                      peer_control_endpoint="http://placeholder:17998", observed_at=now,
                                      expires_at=4_000_000_000, online=True)}, now=now,
    )
    runtime = DataPlaneRuntime(server_id=name, transfer_database=database,
                               staging_root=tmp_path / "incoming", origin_resolver=lambda _: tmp_path / "unread")
    return runtime, runtime.context(access.path.split("/")[-2])


@pytest.mark.parametrize("race_at", ["attempt", "request"])
def test_completed_read_wins_failure_recording_without_masking_denial(tmp_path, monkeypatch, race_at):
    runtime, context = _runtime(tmp_path)
    store = runtime.attempts if race_at == "attempt" else runtime.requests
    transition = store.transition
    target = AttemptStatus.FAILED if race_at == "attempt" else TransferStatus.RETRY_WAIT
    raced = []

    def interleave(key, status, **kwargs):
        if status is target and not raced:
            raced.append(True)
            # Deterministic real-SQLite interleaving, not a timing-dependent sleep.
            runtime.lifecycle.complete(context.attempt.attempt_id)
        return transition(key, status, **kwargs)

    monkeypatch.setattr(store, "transition", interleave)

    def revoked(*args, **kwargs):
        raise PermissionError("synthetic live read revoked")

    monkeypatch.setattr(origin, "serve_local_file", revoked)
    with pytest.raises(PermissionError, match="live read revoked"):
        origin._serve_with_lifecycle(None, runtime, context, allow_compression=False)
    assert raced == [True]
    assert runtime.requests.require(context.transfer.transfer_id).status is TransferStatus.COMPLETED
    if race_at == "attempt":
        assert runtime.attempts.require(context.attempt.attempt_id).status is AttemptStatus.COMPLETED


def test_nonterminal_transition_error_is_not_swallowed(tmp_path, monkeypatch):
    runtime, context = _runtime(tmp_path)
    runtime.lifecycle.start(context.attempt.attempt_id)

    def invalid_transition(*args, **kwargs):
        raise ValueError("independent invalid transition")

    monkeypatch.setattr(runtime.attempts, "transition", invalid_transition)
    with pytest.raises(ValueError, match="independent invalid transition"):
        runtime.lifecycle.fail(context.attempt.attempt_id, PermissionError("revoked"))
