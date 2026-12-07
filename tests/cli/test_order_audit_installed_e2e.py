from __future__ import annotations

import json
import hashlib
import os
import subprocess
import sys
import threading
from contextlib import contextmanager

from flask import Flask, Response, jsonify, request, session
from werkzeug.serving import make_server


@contextmanager
def order_audit_server():
    app = Flask(__name__)
    app.secret_key = "order-audit-e2e"

    @app.get("/api/session")
    def current_session():
        # The CLI no longer collects a local password. A Manager session that
        # already exists in the persisted cookie jar is verified here.
        session["username"] = "alice"
        return jsonify(success=True, username="alice")

    raw = json.dumps({
        "run_id": "run-1",
        "strategies": {"A1": {"groups": [{
            "order_group_id": "G1",
            "status": "partially_filled",
            "products": ["RB.SHF"],
            "requested_quantity": 10.0,
            "filled_quantity": 6.0,
            "active_leaves": 4.0,
            "terminal_unfilled": 4.0,
            "child_count": 1,
        }]}},
    }, separators=(",", ":")).encode()
    artifacts = {
        "order_audit": (raw, "application/json"),
        "account.csv": (
            b",total,locked,free,currency,account_id\n"
            b"2025-05-19T00:00:00Z,100.01,20.01,80.00,CNY,CFFEX-001\n",
            "text/csv",
        ),
    }

    @app.get("/api/jobs/job-1/artifacts")
    def retained_artifacts():
        assert session.get("username") == "alice"
        return jsonify(success=True, artifacts=[{"name": name, "state": "active"} for name in artifacts])

    @app.post("/api/jobs/job-1/artifacts/<name>/access")
    def artifact_access(name):
        assert session.get("username") == "alice"
        sample, content_type = artifacts[name]
        return jsonify(
            success=True,
            artifact={
                "name": name,
                "content_type": content_type,
                "content_hash": hashlib.sha256(sample).hexdigest(),
                "size_bytes": len(sample),
            },
            access={
                "url": request.host_url.rstrip("/") + f"/data/{name}",
                "bearer": f"{name}-capability",
                "expected_size": len(sample),
            },
        )

    @app.get("/data/<name>")
    def artifact_data(name):
        assert not request.cookies
        assert request.headers["Authorization"] == f"Bearer {name}-capability"
        sample, content_type = artifacts[name]
        return Response(sample, content_type=content_type)

    server = make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def run_cli(command: list[str], args: list[str], env: dict[str, str]):
    return subprocess.run(
        [*command, *args],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def test_installed_cli_reads_order_audit_over_real_http(tmp_path):
    # The supported client distribution is App-managed; a system-wide
    # ``factortester`` executable is intentionally not required.  Exercise
    # the same client entrypoint from the current checkout instead.
    command = [sys.executable, "-m", "tools.cli.app"]
    env = {
        **os.environ,
        "FACTORTESTER_HOME": str(tmp_path / "factortester-home"),
    }
    with order_audit_server() as base_url:
        run_cli(command, ["configure", "--base-url", base_url], env)
        run_cli(command, ["login"], env)
        result = run_cli(
            command, ["job", "orders", "job-1", "--json"], env,
        )
        account = run_cli(command, ["job", "account", "job-1", "--json"], env)

    payload = json.loads(result.stdout)
    assert payload["job_id"] == "job-1"
    assert payload["groups"][0] == {
        "active_leaves": 4.0,
        "child_count": 1,
        "filled_quantity": 6.0,
        "order_group_id": "G1",
        "products": ["RB.SHF"],
        "requested_quantity": 10.0,
        "status": "partially_filled",
        "strategy_id": "A1",
        "terminal_unfilled": 4.0,
    }
    assert json.loads(account.stdout) == {
        "job_id": "job-1",
        "accounts": [{
            "ts_event": "2025-05-19T00:00:00Z", "total": "100.01", "locked": "20.01",
            "free": "80.00", "currency": "CNY", "account_id": "CFFEX-001",
        }],
        "next_offset": None,
    }
