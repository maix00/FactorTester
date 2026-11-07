"""Durable research-job domain, scheduling, and artifact infrastructure."""

__all__ = [
    "BackendAssuranceValidator",
    "JobRecord",
    "JobStatus",
    "SchedulingEntitlement",
    "TerminalAssuranceSummary",
]


def __getattr__(name: str):
    if name in {"BackendAssuranceValidator", "TerminalAssuranceSummary"}:
        from . import assurance

        return getattr(assurance, name)
    if name in {"JobRecord", "SchedulingEntitlement"}:
        from . import models

        return getattr(models, name)
    if name == "JobStatus":
        from .states import JobStatus

        return JobStatus
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
