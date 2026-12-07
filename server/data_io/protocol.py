"""Small Unix-socket protocol for transferring immutable Arrow file handles.

The socket carries metadata only. Arrow bytes stay in the shared cache file and
are mapped by the consumer, so a same-host replay does not copy each batch
through Python or HTTP.
"""
from __future__ import annotations

from array import array
import json
import os
import socket


MAX_FRAME_BYTES = 64 * 1024
MAX_RIGHTS = 1
STREAM_VERSION = 2


class DataIOProtocolError(RuntimeError):
    pass


def encode_frame(value: dict) -> bytes:
    raw = json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(raw) > MAX_FRAME_BYTES:
        raise DataIOProtocolError("data I/O protocol frame exceeds byte limit")
    return raw + b"\n"


def receive_frame(sock: socket.socket) -> tuple[dict, int | None]:
    """Receive one small response and at most one transferred descriptor."""
    ancillary_size = socket.CMSG_SPACE(MAX_RIGHTS * array("i").itemsize)
    raw, ancillary, flags, _address = sock.recvmsg(MAX_FRAME_BYTES + 1, ancillary_size)
    descriptors = array("i")
    try:
        for level, kind, payload in ancillary:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                descriptors.frombytes(payload[:len(payload) - len(payload) % descriptors.itemsize])
        if flags & (getattr(socket, "MSG_TRUNC", 0) | getattr(socket, "MSG_CTRUNC", 0)):
            raise DataIOProtocolError("truncated data I/O response")
        if len(descriptors) > MAX_RIGHTS:
            raise DataIOProtocolError("unexpected number of transferred descriptors")
        if not raw.endswith(b"\n"):
            raise DataIOProtocolError("incomplete data I/O response")
        try:
            value = json.loads(raw[:-1])
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DataIOProtocolError("invalid data I/O response") from exc
        if not isinstance(value, dict):
            raise DataIOProtocolError("data I/O response must be an object")
        descriptor = descriptors[0] if descriptors else None
        if descriptor is not None:
            os.set_inheritable(descriptor, False)
        return value, descriptor
    except BaseException:
        for descriptor in descriptors:
            socket.close(descriptor)
        raise


def send_frame(sock: socket.socket, value: dict, descriptor: int | None = None,
               address=None) -> None:
    raw = encode_frame(value)
    if descriptor is None:
        if address is None:
            sock.sendall(raw)
        else:
            sock.sendto(raw, address)
        return
    rights = array("i", [descriptor])
    sent = sock.sendmsg([raw], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, rights)], 0, address)
    if sent != len(raw):
        raise DataIOProtocolError("short Unix-socket descriptor frame")

