"""Research authoring and Job HTTP routes."""
from urllib.parse import urlsplit

from flask import Blueprint, request

research_bp = Blueprint("research", __name__)


@research_bp.after_request
def allow_same_host_job_reads(response):
    """Allow the Job page to aggregate authenticated sibling execution ports."""
    if not request.path.startswith("/api/jobs"):
        return response
    origin = str(request.headers.get("Origin") or "")
    parsed = urlsplit(origin)
    if origin and parsed.hostname == request.host.split(":", 1)[0]:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Vary"] = "Origin"
    return response

from . import (  # noqa: F401
    agent_flow_routes,
    configuration_snapshot_routes,
    job_api,
    job_port_routes,
    research_jobs,
    research_column_routes,
    source_task_routes,
    run_input_routes,
    supplemental_routes,
    workspace_routes,
)
