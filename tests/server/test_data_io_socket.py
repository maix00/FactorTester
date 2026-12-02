"""Same-host Arrow IPC handles are served by one bounded cache producer."""
from __future__ import annotations

from array import array
from contextlib import ExitStack, closing
import errno
from pathlib import Path
import os
import socket
from types import SimpleNamespace
import threading
import time
import uuid

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from server.data_io.client import DataIOClient
from server.data_io.protocol import DataIOProtocolError, receive_frame
from server.data_io.service import DataIOService
from traderesearch_data.shared_cache import CacheScope, SharedColumnarCache


@pytest.fixture
def data_io(tmp_path):
    pytest.importorskip("socket")
    if not hasattr(__import__("socket"), "SCM_RIGHTS"):
        pytest.skip("Unix file-descriptor passing is unavailable")
    source_root = tmp_path / "data"
    source_root.mkdir()
    cache = SharedColumnarCache(
        tmp_path / "cache", CacheScope("server", "test-manager", "platform", "test-device"),
        max_bytes=8 * 1024 * 1024, max_entry_bytes=1024 * 1024, max_entries=64,
        consumers=2,
    )
    socket_root = Path("/tmp") / f"trdio-{uuid.uuid4().hex[:12]}"
    socket_root.mkdir()
    socket_path = socket_root / "data.sock"
    service = DataIOService(socket_path=socket_path, allowed_roots=[source_root],
                            cache_factory=lambda: cache, max_requests=2)
    server = service.bind()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    deadline = time.monotonic() + 2
    while not socket_path.exists() and time.monotonic() < deadline:
        time.sleep(0.005)
    try:
        yield source_root, cache, DataIOClient(socket_path, timeout=5)
    finally:
        server.shutdown()
        server.server_close()
        socket_path.unlink(missing_ok=True)
        thread.join(timeout=2)
        socket_root.rmdir()


def _write_source(path: Path, rows=9000):
    table = pa.table({"ts_init": range(rows), "close": [float(i) for i in range(rows)]})
    pq.write_table(table, path, row_group_size=4096)


def _read_handle(handle):
    with handle:
        arrow_file = pa.PythonFile(handle, mode="r")
        try:
            reader = pa.ipc.open_file(arrow_file)
            return [reader.get_batch(i).num_rows for i in range(reader.num_record_batches)]
        finally:
            arrow_file.close()


def test_mmap_ready_handles_are_sent_without_arrow_payload_copy(data_io, tmp_path):
    source_root, cache, client = data_io
    assert client.ping()
    path = source_root / "bars.parquet"
    _write_source(path)

    first = [_read_handle(handle) for handle in client.iter_parquet_handles(path)]
    published = {item.name: item.stat().st_ino for item in cache.root.glob("*.arrow")}
    second = [_read_handle(handle) for handle in client.iter_parquet_handles(path)]

    assert first == second == [[4096], [4096], [808]]
    assert len(published) == 3
    assert {item.name: item.stat().st_ino for item in cache.root.glob("*.arrow")} == published


def test_worker_replies_use_the_shared_socket_mount(data_io, monkeypatch):
    from server.data_io import client as client_module

    source_root, cache, client = data_io
    shared_directory = Path(client.socket_path).parent
    real_socket = client_module.socket.socket

    class WorkerSocket(real_socket):
        def bind(self, address):
            assert Path(address).parent == shared_directory
            return super().bind(address)

    with monkeypatch.context() as worker:
        worker.setattr(client_module.socket, "socket", WorkerSocket)
        assert client.ping()
    assert list(shared_directory.iterdir()) == [Path(client.socket_path)]

    duplicate = DataIOService(
        socket_path=Path(client.socket_path), allowed_roots=[source_root],
        cache_factory=lambda: cache,
    )
    with pytest.raises(RuntimeError, match="already listening"):
        duplicate.bind()


def test_interleaved_streams_progress_under_one_worker_batch_slot(data_io):
    source_root, cache, client = data_io
    paths = [source_root / f"bars-{index}.parquet" for index in range(24)]
    for path in paths:
        _write_source(path, rows=4097)

    with cache.consumer(interactive=False, timeout=0), ExitStack() as readers:
        streams = [readers.enter_context(closing(client.iter_parquet_handles(path))) for path in paths]
        assert [_read_handle(next(stream)) for stream in streams] == [[4096]] * len(paths)
        # Paused streams have produced exactly the requested first chunk.
        assert len(list(cache.root.glob("*.arrow"))) == len(paths)
        assert [_read_handle(next(stream)) for stream in reversed(streams)] == [[1]] * len(paths)
        assert all(next(stream, None) is None for stream in streams)
    assert len(list(cache.root.glob("*.arrow"))) == 2 * len(paths)


@pytest.mark.parametrize(("raw", "flags"), [
    (b"missing delimiter", 0),
    (b"{}\n", getattr(socket, "MSG_CTRUNC", 0)),
])
def test_malformed_frame_releases_received_descriptor(raw, flags):
    with open(os.devnull, "rb") as source:
        descriptor = os.dup(source.fileno())
        receiver = SimpleNamespace(recvmsg=lambda *_: (
            raw, [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array("i", [descriptor]).tobytes())],
            flags, None,
        ))
        try:
            with pytest.raises(DataIOProtocolError):
                receive_frame(receiver)
            with pytest.raises(OSError) as error:
                os.fstat(descriptor)
            assert error.value.errno == errno.EBADF
        finally:
            try:
                os.close(descriptor)
            except OSError as error:
                assert error.errno == errno.EBADF


def test_cancelling_reader_does_not_close_a_transferred_descriptor(data_io, monkeypatch):
    from server.data_io import client as client_module

    source_root, _cache, client = data_io
    path = source_root / "bars.parquet"
    _write_source(path, rows=3)
    raw_closes = []
    monkeypatch.setattr(client_module, "os", SimpleNamespace(
        name=os.name, fstat=os.fstat, fdopen=os.fdopen, close=raw_closes.append,
    ))

    stream = client.iter_parquet_handles(path)
    try:
        with next(stream) as handle:
            assert not handle.closed
        stream.close()
        assert raw_closes == []
    finally:
        stream.close()


def test_source_root_is_enforced_after_symlink_resolution(data_io, tmp_path):
    source_root, _cache, client = data_io
    outside = tmp_path / "private.parquet"
    pq.write_table(pa.table({"value": [1]}), outside)
    with pytest.raises(DataIOProtocolError, match="outside the data I/O service roots"):
        list(client.iter_parquet_handles(outside))
    link = source_root / "escape.parquet"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation unavailable")
    with pytest.raises(DataIOProtocolError, match="outside the data I/O service roots"):
        list(client.iter_parquet_handles(link))


def test_invalid_request_is_rejected_and_socket_never_falls_back(data_io, tmp_path, monkeypatch):
    source_root, _cache, client = data_io
    with pytest.raises(DataIOProtocolError, match="projected columns"):
        list(client.iter_parquet_handles(source_root / "missing.parquet", columns=[]))

    monkeypatch.setenv("TR_DATA_IO_SOCKET_PATH", f"/tmp/trdio-missing-{uuid.uuid4().hex}.sock")
    from server.services.nautilus_bridge.replay.shared_inputs import _iter_handles
    with pytest.raises(FileNotFoundError):
        list(_iter_handles(source_root / "missing.parquet"))


def test_windows_does_not_fall_back_to_process_local_cache(monkeypatch, tmp_path):
    from server.data_io import client as client_module

    client = DataIOClient(tmp_path / "unused.sock")
    with monkeypatch.context() as patch:
        patch.setattr(client_module.os, "name", "nt")
        with pytest.raises(DataIOProtocolError, match="Arrow Flight transport is not implemented"):
            list(client.iter_parquet_handles(tmp_path / "input.parquet"))


def test_execution_node_compose_keeps_arrow_cache_and_socket_on_one_host():
    import yaml

    path = Path(__file__).resolve().parents[2] / "deploy/docker/execution-node/compose.yaml"
    compose = yaml.safe_load(path.read_text())
    worker = compose["services"]["worker"]
    data_io = compose["services"]["data-io"]
    assert worker["environment"]["TR_DATA_IO_SOCKET_PATH"] == "/data-io/data.sock"
    assert data_io["environment"]["TR_SHARED_DATA_CACHE_ROOT"] == "/shared-cache"
    assert "depends_on" in worker and "data-io" in worker["depends_on"]
    assert not data_io.get("ports")
    assert any("TR_DATA_IO_SOCKET_ROOT" in volume for volume in worker["volumes"])
    assert any("TR_DATA_IO_SOCKET_ROOT" in volume for volume in data_io["volumes"])
    assert any("TR_SHARED_CACHE_ROOT" in volume for volume in worker["volumes"])
    assert any("TR_SHARED_CACHE_ROOT" in volume for volume in data_io["volumes"])


def test_service_process_honors_decode_concurrency(tmp_path, monkeypatch):
    from server.data_io import service

    monkeypatch.setenv("TR_DATA_IO_SOCKET_PATH", str(tmp_path / "data.sock"))
    monkeypatch.setenv("TR_DATA_IO_ALLOWED_ROOTS", str(tmp_path))
    monkeypatch.setenv("TR_DATA_QUERY_CONCURRENCY", "1")

    def verify_slots(instance):
        assert instance._decode_slots.acquire(blocking=False)
        assert not instance._decode_slots.acquire(blocking=False)
        instance._decode_slots.release()

    monkeypatch.setattr(service.DataIOService, "serve_forever", verify_slots)
    service.main()
