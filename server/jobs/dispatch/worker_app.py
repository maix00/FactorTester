"""Celery CLI entry point for one (deployment_id, service_port) worker."""

from __future__ import annotations

import os

from server import branding
import socket
import threading
import uuid

from celery.signals import worker_ready

from .celery_app import create_app, repository_from_env


app = create_app(
    broker_url=branding.env("BROKER_URL", "").strip() or None,
    queue=branding.env("JOB_QUEUE", "factortester.jobs"),
    target_deployment=branding.env("DEPLOYMENT_ID", "").strip() or None,
    target_port=(
        int(os.environ["FACTORTESTER_SERVICE_PORT"])
        if branding.env("SERVICE_PORT", "").strip()
        else None
    ),
)


def heartbeat_target_once(
    *, deployment: str | None = None, service_port: int | None = None,
) -> bool:
    deployment = (deployment or branding.env("DEPLOYMENT_ID", "")).strip()
    raw_port = service_port if service_port is not None else branding.env("SERVICE_PORT", "")
    if os.environ.get("TR_MANAGER_ENDPOINT"):
        repository_from_env().register()
        return True
    if not deployment or str(raw_port).strip() == "" or not branding.env("JOB_DB", "").strip():
        return False
    port = int(raw_port)
    interval = max(5.0, float(os.environ.get("FACTORTESTER_TARGET_HEARTBEAT_SECONDS", "20")))
    repository = repository_from_env()
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:12]}"
    from server.jobs.source_tasks.registry import offers as source_task_offers
    repository.heartbeat_worker_target(
        deployment, port, worker_id,
        capabilities={
            "executor": branding.env("NAUTILUS_EXECUTOR", ""),
            "source_tasks": source_task_offers(),
        },
        ttl_seconds=max(interval * 3, 60.0),
    )
    return True


_HEARTBEAT_SIGNAL_UID = "traderesearch.worker_app.target_heartbeat"
_heartbeat_lock = threading.Lock()
_heartbeat_started = False


def _target_heartbeat_configured() -> bool:
    if os.environ.get("TR_MANAGER_ENDPOINT"):
        return True
    deployment = branding.env("DEPLOYMENT_ID", "").strip()
    raw_port = branding.env("SERVICE_PORT", "").strip()
    return bool(deployment and raw_port and branding.env("JOB_DB", "").strip())


def _start_target_heartbeat(sender=None, **_kwargs) -> None:
    """Start target liveness after Celery has finished starting its pool.

    The heartbeat owns a background thread. Starting it during module import
    would leave a dead thread state in a prefork child, so defer it until the
    parent worker reports ready.
    """
    global _heartbeat_started
    with _heartbeat_lock:
        if _heartbeat_started or not _target_heartbeat_configured():
            return
        _heartbeat_started = True

    interval = max(5.0, float(os.environ.get("FACTORTESTER_TARGET_HEARTBEAT_SECONDS", "20")))

    def loop() -> None:
        while True:
            try:
                heartbeat_target_once()
            except Exception:
                pass
            threading.Event().wait(interval)

    thread = threading.Thread(target=loop, name="job-target-heartbeat", daemon=True)
    try:
        thread.start()
    except Exception:
        with _heartbeat_lock:
            _heartbeat_started = False
        raise


# Make test reloads and development reloads replace the callback instead of
# accumulating receivers. `worker_ready` runs in the Celery parent after the
# configured pool has started, which is safe for the heartbeat thread.
worker_ready.disconnect(dispatch_uid=_HEARTBEAT_SIGNAL_UID)
worker_ready.connect(
    _start_target_heartbeat,
    weak=False,
    dispatch_uid=_HEARTBEAT_SIGNAL_UID,
)
