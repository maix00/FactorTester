"""Register a dispatched worker's progress and artifacts with its owning Job."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Any

from server.jobs.artifacts import artifact_root

from .worker import ExecutionContext


class CancellationFlag:
    def __init__(self, context: ExecutionContext) -> None:
        self._context = context

    def is_set(self) -> bool:
        return self._context.cancel_requested()


class DispatchEventSink:
    """Consume the established worker-sink events without an intermediate queue."""

    def __init__(self, context: ExecutionContext) -> None:
        self.context = context
        self._lock = threading.Lock()
        self._sequence = 0
        self.result: dict[str, Any] | None = None
        self.error: dict[str, Any] | None = None
        self.cancelled = False

    def put(self, event: dict[str, Any]) -> None:
        if not isinstance(event, dict) or event.get("job_id") != self.context.job_id:
            raise ValueError("runner emitted an event for a different Job")
        kind = str(event.get("event") or "")
        data = event.get("data")
        if not isinstance(data, dict):
            raise ValueError("runner event data must be an object")
        if kind == "artifact":
            self._register_artifact(data)
        elif kind == "result":
            self.result = dict(data)
        elif kind == "error":
            self.cancelled = bool(data.get("cancelled")) or self.context.cancel_requested()
            self.error = {
                "code": str(data.get("code") or "job_execution_failed"),
                "message": str(data.get("message") or data.get("error") or "Job execution failed"),
            }
        elif kind in {"start", "progress", "signal_progress"}:
            self._record_progress(data)

    def _record_progress(self, data: dict[str, Any]) -> None:
        with self._lock:
            self._sequence += 1
            sequence = self._sequence
        completed = max(0, int(data.get("completed") or 0))
        total = max(0, int(data.get("total") or 0))
        percent_value = data.get("percent")
        percent = (
            100.0 if total <= 0 else completed / total * 100.0
        ) if percent_value is None else float(percent_value)
        self.context.report_progress(
            sequence=sequence,
            phase=str(data.get("phase") or "event_replay"),
            completed=completed,
            total=total,
            percent=max(0.0, min(100.0, percent)),
            message=str(data.get("message") or ""),
        )

    def _register_artifact(self, data: dict[str, Any]) -> None:
        relative = Path(str(data.get("relative_path") or ""))
        root = artifact_root()
        path = (root / relative).resolve()
        if (
            relative.is_absolute() or not relative.parts
            or any(part in {"", ".", ".."} for part in relative.parts)
            or root not in path.parents or not path.is_file()
        ):
            raise ValueError("runner artifact path is invalid or missing")
        self.context.repository.record_artifact(
            job_id=self.context.job_id,
            name=str(data.get("name") or ""),
            relative_path=relative.as_posix(),
            content_type=str(data.get("content_type") or "application/octet-stream"),
            content_hash=str(data.get("content_hash") or ""),
            size_bytes=int(data.get("size_bytes") or 0),
            retention_mode="retained",
        )
