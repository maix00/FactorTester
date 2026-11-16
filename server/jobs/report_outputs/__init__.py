"""Public output contract used by workers, HTTP routes, and the CLI."""

from .bundles import ReportBundle, bundle_reports
from .definitions import (
    OUTPUT_DEFINITIONS,
    artifact_description,
    output_declarations,
    normalize_output_requests,
    output_capabilities,
    output_requests_for_analysis,
    output_requests_for_artifacts,
    result_retention_mode_for,
    source_artifacts_for,
    validate_output_requests,
    validate_test_output_requests,
)
from .models import GeneratedReport

__all__ = [
    "GeneratedReport", "ReportBundle", "bundle_reports", "OUTPUT_DEFINITIONS",
    "artifact_description",
    "build_report_artifacts", "normalize_output_requests",
    "output_capabilities", "output_declarations", "source_artifacts_for",
    "output_requests_for_analysis",
    "output_requests_for_artifacts",
    "result_retention_mode_for",
    "validate_output_requests",
    "validate_test_output_requests",
]


def __getattr__(name: str):
    if name == "build_report_artifacts":
        from .builders import build_report_artifacts

        return build_report_artifacts
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
