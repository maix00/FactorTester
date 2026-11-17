"""Bounded text artifact writing for native Nautilus reports."""

from __future__ import annotations

import gzip
from pathlib import Path
import shutil


class _ReportByteLimit(ValueError):
    pass


class _BoundedFile:
    def __init__(self, path: Path, max_bytes: int):
        self.path = path
        self.file = path.open("wb")
        self.max_bytes = max_bytes
        self.written = 0

    def write(self, data: bytes) -> int:
        if self.written + len(data) > self.max_bytes:
            raise _ReportByteLimit(
                f"Nautilus execution report {self.path.name} exceeds {self.max_bytes} bytes"
            )
        self.file.write(data)
        self.written += len(data)
        return len(data)

    def flush(self) -> None:
        self.file.flush()


class BoundedTextWriter:
    """Write UTF-8 CSV, optionally rolling over to a bounded gzip artifact."""

    encoding = "utf-8"

    def __init__(self, path: Path, max_bytes: int, *, compress_on_limit: bool = False):
        self._target = _BoundedFile(path, max_bytes)
        self._compress_on_limit = compress_on_limit
        self._compressed = (
            gzip.GzipFile(filename="", mode="wb", fileobj=self._target, mtime=0, compresslevel=1)
            if path.suffix == ".gz" else None
        )

    @property
    def path(self) -> Path:
        return self._target.path

    @property
    def closed(self) -> bool:
        return self._target.file.closed

    def writable(self) -> bool:
        return not self.closed

    def write(self, value: str) -> int:
        if not isinstance(value, str):
            raise TypeError("report writer accepts text only")
        encoded = value.encode(self.encoding)
        if self._compressed is not None:
            self._compressed.write(encoded)
        else:
            try:
                self._target.write(encoded)
            except _ReportByteLimit:
                if not self._compress_on_limit:
                    raise
                self._rollover()
                self._compressed.write(encoded)
        return len(value)

    def _rollover(self) -> None:
        raw_path = self.path
        self._target.file.close()
        self._target = _BoundedFile(raw_path.with_suffix(".csv.gz"), self._target.max_bytes)
        self._compressed = gzip.GzipFile(
            filename="", mode="wb", fileobj=self._target, mtime=0, compresslevel=1,
        )
        with raw_path.open("rb") as source:
            shutil.copyfileobj(source, self._compressed, length=1024 * 1024)
        raw_path.unlink()

    def flush(self) -> None:
        if self._compressed is not None:
            self._compressed.flush()
        self._target.file.flush()

    def close(self) -> None:
        try:
            if self._compressed is not None and not self._compressed.closed:
                self._compressed.close()
        finally:
            self._target.file.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
