"""Client for the host-local Arrow file-descriptor service."""
from __future__ import annotations

import os
from pathlib import Path
import socket
import uuid
from typing import Iterator, Sequence

from .protocol import DataIOProtocolError, STREAM_VERSION, encode_frame, receive_frame


class DataIOClient:
    def __init__(self, socket_path: str | Path, *, timeout: float = 300.0):
        self.socket_path = str(socket_path)
        self.timeout = timeout

    def iter_parquet_handles(
        self,
        path: str | Path,
        *,
        columns: Sequence[str] | None = None,
        row_groups: Sequence[int] | None = None,
        filters=(),
        revision: str | None = None,
    ) -> Iterator:
        """Yield read-only cache handles; each handle owns an OS descriptor."""
        if os.name == "nt" or not hasattr(socket, "SCM_RIGHTS"):
            raise DataIOProtocolError(
                "local file-handle transport requires Unix descriptor passing; "
                "run worker and data-I/O together on Linux (including WSL2); "
                "Windows-native and cross-host Arrow Flight transport is not implemented"
            )
        request = {
            "operation": "parquet_handles",
            "stream_version": STREAM_VERSION,
            "path": str(path),
            "columns": None if columns is None else list(columns),
            "row_groups": None if row_groups is None else list(row_groups),
            "filters": [list(item) for item in filters],
            "revision": revision,
        }
        response, descriptor = self._request(request, timeout=self.timeout)
        if response.get("state") == "error":
            if descriptor is not None:
                os.close(descriptor)
            raise DataIOProtocolError(str(response.get("message") or "data I/O request failed"))
        if (response.get("state") != "stream" or response.get("stream_version") != STREAM_VERSION
                or descriptor is None):
            if descriptor is not None:
                os.close(descriptor)
            raise DataIOProtocolError("incompatible local Data I/O stream service")
        try:
            stream = socket.socket(fileno=descriptor)
        except BaseException:
            os.close(descriptor)
            raise
        with stream:
            stream.settimeout(self.timeout)
            try:
                expected_index = 0
                while True:
                    stream.send(b"next")
                    response, descriptor = receive_frame(stream)
                    state = response.get("state")
                    if state == "done":
                        if descriptor is not None:
                            os.close(descriptor)
                            raise DataIOProtocolError("done response unexpectedly carried a descriptor")
                        if response.get("chunks") != expected_index:
                            raise DataIOProtocolError("data I/O chunk count changed in transit")
                        return
                    if state == "error":
                        if descriptor is not None:
                            os.close(descriptor)
                        raise DataIOProtocolError(str(response.get("message") or "data I/O request failed"))
                    if state != "chunk" or descriptor is None:
                        if descriptor is not None:
                            os.close(descriptor)
                        raise DataIOProtocolError("invalid Arrow handle response")
                    if response.get("index") != expected_index:
                        os.close(descriptor)
                        raise DataIOProtocolError("data I/O chunk sequence is invalid")
                    if type(response.get("size_bytes")) is not int or response["size_bytes"] < 0:
                        os.close(descriptor)
                        raise DataIOProtocolError("invalid Arrow handle size")
                    try:
                        actual_size = os.fstat(descriptor).st_size
                        if actual_size != response["size_bytes"]:
                            raise DataIOProtocolError("Arrow handle size changed in transit")
                        handle = os.fdopen(descriptor, "rb", closefd=True)
                    except BaseException:
                        try:
                            os.close(descriptor)
                        except OSError:
                            pass
                        raise
                    # The file owns this descriptor after fdopen. Cancelling
                    # the reader must never close the raw fd a second time.
                    yield handle
                    expected_index += 1
            finally:
                stream.setblocking(False)
                try:
                    stream.send(b"close")
                except OSError:
                    pass

    def _request(self, request: dict, *, timeout: float) -> tuple[dict, int | None]:
        # The listener may run in a different mount namespace. Both ends
        # can address the reply socket through the shared listener directory.
        local_path = Path(self.socket_path).with_name(f".dio-{uuid.uuid4().hex[:16]}")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.bind(str(local_path))
            try:
                sock.connect(self.socket_path)
                sock.send(encode_frame(request))
                return receive_frame(sock)
            finally:
                local_path.unlink(missing_ok=True)

    def ping(self) -> bool:
        value, descriptor = self._request({"operation": "ping"}, timeout=min(self.timeout, 2.0))
        if descriptor is not None:
            os.close(descriptor)
            return False
        return value.get("state") == "ready" and value.get("stream_version") == STREAM_VERSION
