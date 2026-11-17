"""Authenticated inspection endpoints for source-backed Run inputs."""

from __future__ import annotations

from flask import jsonify, request

from server.modules.research import research_bp
from server.services import external_factor_artifacts
from server.services.http_auth import login_required
from server.services.run_input_inspection import inspect_strategy_source
from server.services.session_runtime import require_user


@research_bp.post("/api/run-inputs/strategy/inspect")
@login_required
def inspect_strategy_run_input():
    try:
        inspected = inspect_strategy_source(request.get_json(silent=True) or {})
    except ValueError as exc:
        return jsonify({
            "success": False,
            "valid": False,
            "code": "invalid_strategy_source",
            "error": str(exc),
        }), 400
    return jsonify({"success": True, "valid": True, **inspected})


@research_bp.post("/api/external-factor-artifacts/validate")
def validate_external_factor_artifact():
    require_user()
    data = request.get_json(silent=True) or {}
    manifest_path = str(data.get("manifest_path") or "").strip()
    if not manifest_path:
        return jsonify({"success": False, "error": "manifest_path is required"}), 400
    try:
        artifact = external_factor_artifacts.validate_and_freeze(manifest_path)
    except (FileNotFoundError, KeyError, TypeError, ValueError) as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "artifact": artifact})
