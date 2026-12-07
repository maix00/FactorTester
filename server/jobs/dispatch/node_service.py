"""Authenticated execution-node operations over existing Job/target repositories.

Transport authenticates each request with the existing enrolled node key. This
module never accepts a caller-selected principal or another Manager's Job DB.
"""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import re
import time
from typing import Any

from server.jobs.assurance import canonical_hash
from server.jobs.models import JobRecord
from server.jobs.states import JobStatus, TERMINAL_STATUSES
from traderesearch_data.execution import (
    bind_bar_input, deployment_from_dict, offer_from_dict, requirement_from_dict,
)

_SAFE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_RESULT_FILE_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}")


def target_route(target: dict) -> str:
    """Stable broker namespace includes owning Manager and node, not IP/port."""
    parsed = deployment_from_dict(target)
    return "node-" + canonical_hash(asdict(parsed))


def record_to_wire(record: JobRecord | None, repository=None) -> dict | None:
    if record is not None and record.job_spec.get("input_projection") == "node-metadata":
        raise ValueError("node metadata is not frozen Job authority")
    if record is not None and record.kind == "screening":
        if repository is None:
            raise ValueError("snapshot projection requires authorized Job storage")
        from server.jobs.snapshot_inputs import project_record
        return project_record(record, repository)
    return asdict(record) if record else None


class ExecutionNodeService:
    def __init__(self, repository, *, manager_id: str):
        self.repository = repository
        self.manager_id = manager_id

    def _wire(self, record):
        return record_to_wire(record, self.repository)

    def bind_snapshot(self, *, target, test_type, identity):
        from server.jobs.snapshot_inputs import MODE
        parsed = deployment_from_dict(target)
        if parsed.manager_id != self.manager_id or test_type != "screening" or test_type not in parsed.test_types:
            raise ValueError("unsupported snapshot execution target")
        rows = [r for r in self.directory() if r["online"] and
                r["deployment_id"] == target_route(target) and
                canonical_hash(r["capabilities"]["execution_target"]) == canonical_hash(asdict(parsed))]
        if len(rows) != 1:
            raise ValueError("snapshot target is offline or changed")
        return dict(target=asdict(parsed), route_id=rows[0]["deployment_id"],
                    service_port=rows[0]["service_port"], test_type=test_type,
                    input_mode=MODE, snapshot_identity=identity, inputs=[])

    def register(self, node_id: str, payload: dict) -> dict:
        target = deployment_from_dict(payload["target"])
        if target.node_id != node_id or target.manager_id != self.manager_id:
            raise PermissionError("node/Manager identity mismatch")
        raw_offers = payload.get("offers")
        if not isinstance(raw_offers, list) or len(raw_offers) > 2048:
            raise ValueError("bounded installation inventory is required")
        offers = tuple(offer_from_dict(item) for item in raw_offers)
        for offer in offers:
            if (offer.installation.node_id != node_id
                    or offer.installation.authority != self.manager_id):
                raise PermissionError("installation belongs to another node/Manager")
        refs = [item.source_ref + ":" + item.product_ref + ":" + item.bar_spec for item in offers]
        if len(set(refs)) != len(refs):
            raise ValueError("duplicate installed source/product/Bar offer")
        port = payload.get("service_port")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("service_port is invalid")
        runtime = payload.get("runtime_adapters", {})
        if not isinstance(runtime, dict) or set(runtime) - {offer.source_ref for offer in offers}:
            raise ValueError("runtime adapters reference unknown installations")
        # No plugin entrypoints, paths or credentials are accepted as Manager metadata.
        allowed = {"member_key", "adapter_id", "frequency", "instrument_scope", "clock_policy"}
        if any(not isinstance(item, dict) or set(item) != allowed
               or any(not isinstance(v, str) or not v for v in item.values())
               for item in runtime.values()):
            raise ValueError("invalid source adapter metadata")
        endpoint = str(payload.get("market_endpoint") or "")
        if endpoint:
            from urllib.parse import urlparse
            url = urlparse(endpoint)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.query or url.fragment:
                raise ValueError("invalid node market endpoint")
        route = target_route(asdict(target))
        self.repository.heartbeat_worker_target(
            route, port, node_id, ttl_seconds=60,
            capabilities={"execution_target": asdict(target), "offers": [asdict(x) for x in offers],
                          "runtime_adapters": runtime, "market_endpoint": endpoint},
        )
        return {"route_id": route, "service_port": port}

    def directory(self) -> list[dict]:
        return [row for row in self.repository.list_worker_targets()
                if (row.get("capabilities", {}).get("execution_target") or {}).get("manager_id")
                == self.manager_id]

    def bind(self, *, target: dict, requirements: list[dict], selections: dict,
             test_type: str) -> dict:
        parsed_target = deployment_from_dict(target)
        if parsed_target.manager_id != self.manager_id:
            raise ValueError("submit this target to its owning Manager")
        rows = [row for row in self.directory() if row["deployment_id"] == target_route(target)
                and row["online"]]
        if len(rows) != 1:
            raise ValueError("selected execution deployment is offline or ambiguous")
        capabilities = rows[0]["capabilities"]
        offers = tuple(offer_from_dict(item) for item in capabilities["offers"])
        if not requirements or len(requirements) > 2048:
            raise ValueError("bounded data requirements are required")
        bindings = []
        for raw in requirements:
            requirement = requirement_from_dict(raw)
            source = selections.get(requirement.requirement_ref, selections.get(requirement.product_ref, ""))
            bound = bind_bar_input(requirement, parsed_target, test_type=test_type,
                                   offers=offers, selected_source_ref=source)
            adapter = capabilities["runtime_adapters"].get(bound.offer.source_ref)
            if adapter is None or adapter["member_key"] != bound.offer.member_id:
                raise ValueError("selected source has no executable adapter for its member")
            bindings.append({**asdict(bound), "source_ref": source, "runtime_adapter": adapter})
        if len({b["requirement"]["product_ref"] for b in bindings}) != len(bindings):
            raise ValueError("duplicate product requirements")
        # Catalog staging binds each tape independently. The merged replay
        # still needs a common Bar contract and frequency across its inputs.
        semantics = {
            (item["requirement"]["bar_spec"], item["requirement"]["price_basis"],
             item["requirement"]["time_semantics"], item["runtime_adapter"]["frequency"].upper())
            for item in bindings
        }
        if len(semantics) != 1:
            raise ValueError("this service requires common Bar semantics and frequency for this run")
        return {"target": asdict(parsed_target), "route_id": rows[0]["deployment_id"],
                "service_port": rows[0]["service_port"], "test_type": test_type,
                "inputs": bindings}

    def _record(self, node_id: str, payload: dict, *, metadata=False) -> JobRecord:
        reader = self.repository.require_node_metadata if metadata else self.repository.require
        record = reader(str(payload["job_id"]))
        if record.attempt != payload.get("attempt"):
            raise PermissionError("stale JobAttempt")
        binding = record.job_spec.get("execution_binding") or {}
        target = binding.get("target") or {}
        if target.get("node_id") != node_id or target.get("manager_id") != self.manager_id:
            raise PermissionError("Job is assigned to another node/Manager")
        if (binding.get("route_id") != record.deployment_id
                or binding.get("service_port") != record.service_port):
            raise PermissionError("Job route differs from frozen execution binding")
        return record

    def operation(self, node_id: str, payload: dict) -> dict:
        action = payload.get("action")
        record = self._record(node_id, payload, metadata=action in {
            "input_manifest", "input_block", "cancel", "heartbeat", "progress",
        })
        args = payload.get("args") or {}
        if action == "load":
            return {"record": self._wire(record)}
        if action in {"input_manifest", "input_block"}:
            if record.status not in {JobStatus.PLANNING, JobStatus.RUNNING}:
                raise ValueError("inputs require an active JobAttempt")
            files = [item for item in self.repository.list_artifacts(job_id=record.job_id, owner=record.owner)
                     if item["artifact_role"] == "input" and item["state"] == "active"]
            if len(files) > 256:
                raise ValueError("Job input file count exceeds budget")
            if action == "input_manifest":
                return {"files": [{key: value for key, value in item.items() if key != "relative_path"} for item in files]}
            matches = [item for item in files if item["name"] == args.get("name")]
            offset = args.get("offset")
            if len(matches) != 1 or type(offset) is not int or not 0 <= offset <= matches[0]["size_bytes"]:
                raise ValueError("invalid input block")
            from server.jobs.artifacts import resolve_artifact_path
            import base64
            with resolve_artifact_path(matches[0]["relative_path"]).open("rb") as handle:
                handle.seek(offset)
                block = handle.read(256*1024)
            return {"data": base64.b64encode(block).decode("ascii")}
        if action == "adjustment_inputs":
            if record.status not in {JobStatus.PLANNING, JobStatus.RUNNING}:
                raise ValueError("adjustment inputs require an active JobAttempt")
            from types import SimpleNamespace
            from server.manager.services.execution_adjustments import (
                read_bound_adjustment_inputs,
            )
            state = SimpleNamespace(
                server_id=self.manager_id, job_repository=self.repository,
            )
            return {"value": read_bound_adjustment_inputs(
                state, record=record, request=args,
            )}
        if action == "claim":
            # Revalidate live deployment/source before claiming or loading data.
            binding = record.job_spec["execution_binding"]
            from server.jobs.snapshot_inputs import MODE, requirement
            if binding.get("input_mode") == MODE:
                identity = requirement(record.job_spec["run_spec"], record.owner)
                if identity != binding.get("snapshot_identity"):
                    raise ValueError("snapshot binding changed")
                self.bind_snapshot(target=binding["target"], test_type=record.kind, identity=identity)
                claimed = self.repository.claim_attempt(record.job_id, record.attempt,
                    worker_id=node_id, worker_pid=args.get("worker_pid"))
                return {"record": self._wire(claimed)}
            rebound = self.bind(target=binding["target"],
                                requirements=[item["requirement"] for item in binding["inputs"]],
                                selections={requirement_from_dict(item["requirement"]).requirement_ref:
                                            item["source_ref"] for item in binding["inputs"]},
                                test_type=record.kind)
            for frozen, current in zip(binding["inputs"], rebound["inputs"], strict=True):
                if (frozen["offer"]["installation"] != current["offer"]["installation"]
                        or frozen["runtime_adapter"] != current["runtime_adapter"]):
                    raise ValueError("source installation changed; replan required")
            claimed = self.repository.claim_attempt(record.job_id, record.attempt,
                worker_id=node_id, worker_pid=args.get("worker_pid"))
            return {"record": self._wire(claimed)}
        if action == "plan":
            plan = args["plan"]
            if not isinstance(plan, dict):
                raise ValueError("plan must be an object")
            resolved = plan.get("resolved")
            if record.kind == "backtest" and (
                "catalog_inputs" in plan
                or (isinstance(resolved, dict) and "catalog_inputs" in resolved)
            ):
                raise ValueError("remote backtests stage catalogs from frozen Bundle inputs")
            plan["execution_binding"] = record.job_spec["execution_binding"]
            from server.jobs.snapshot_inputs import MODE
            if record.job_spec["execution_binding"].get("input_mode") != MODE:
                plan["run_spec"] = record.job_spec["run_spec"]
            elif "run_spec" in plan:
                raise ValueError("snapshot plan must not carry raw inputs")
            plan["execution"] = record.job_spec.get("execution_selection") or {"mode":"manual","target":record.job_spec["execution_binding"]["target"]}
            updated = self.repository.set_execution_plan(record.job_id, plan=plan,
                notices=args.get("notices", []), requires_confirmation=bool(args.get("requires_confirmation")))
            return {"record": self._wire(updated)}
        if action == "cancel":
            return {"value": self.repository.cancel_requested(record.job_id, record.attempt)}
        if action == "heartbeat":
            return {"value": self.repository.heartbeat_attempt(record.job_id, record.attempt, node_id)}
        if action == "progress":
            return {"value": self.repository.record_progress(record.job_id, record.attempt, **args)}
        if action == "terminal":
            status = JobStatus(args.pop("target"))
            if status not in TERMINAL_STATUSES:
                raise ValueError("only terminal state can be reported")
            allowed = {"result_summary", "error", "cancel_reason"}
            if set(args) - allowed:
                raise ValueError("invalid terminal fields")
            if record.status in TERMINAL_STATUSES:
                if record.status != status or record.result_summary != args.get("result_summary"):
                    raise ValueError("conflicting terminal report")
                return {"record": self._wire(record)}
            if record.status is not JobStatus.RUNNING and not (record.status is JobStatus.PLANNING and status is JobStatus.FAILED):
                raise ValueError("Job is not running or planning")
            if self.repository.cancel_requested(record.job_id, record.attempt):
                status = JobStatus.CANCELLED
            supplied_ref = (args.get("result_summary") or {}).get("report_ref")
            if supplied_ref and supplied_ref != record.report_ref:
                raise ValueError("terminal report ref was not published for this Job")
            updated = self.repository.transition(record.job_id, status,
                expected=record.status, **args)
            report_ref = (updated.result_summary or {}).get("report_ref")
            if report_ref and report_ref != record.report_ref:
                raise ValueError("terminal report ref was not published for this Job")
            return {"record": self._wire(updated)}
        raise ValueError("unsupported node Job operation")

    def _register_result_file(self, record, path, size, digest, *, discard_invalid=False):
        from server.jobs.artifacts import artifact_root

        with path.open("rb") as handle:
            actual = hashlib.file_digest(handle, "sha256").hexdigest()
        if actual != digest:
            if discard_invalid:
                path.unlink()
            raise ValueError("result hash mismatch")

        content_type = {
            ".html": "text/html", ".json": "application/json",
            ".csv": "text/csv", ".gz": "application/gzip",
        }.get(path.suffix, "application/octet-stream")
        self.repository.record_artifact(
            job_id=record.job_id, name=path.name,
            relative_path=path.relative_to(artifact_root()).as_posix(),
            content_type=content_type, content_hash=digest,
            size_bytes=size, retention_mode="retained",
        )

    def report_file(self, node_id: str, payload: dict) -> dict:
        """Bounded Job-result upload; no arbitrary paths or database access."""
        import base64
        import fcntl
        from pathlib import Path
        from server.jobs.artifacts import artifact_root, default_user_quota_bytes
        record = self._record(node_id, payload, metadata=True)
        if record.status is not JobStatus.RUNNING:
            raise ValueError("results require an active JobAttempt")
        if not _SAFE.fullmatch(record.job_id):
            raise ValueError("unsafe Job identity")
        name = payload["name"]
        if not isinstance(name, str) or not _RESULT_FILE_NAME.fullmatch(name):
            raise ValueError("invalid result file name")
        size, offset = payload["size"], payload["offset"]
        digest = payload["sha256"]
        if (type(size) is not int or type(offset) is not int or not 0 <= offset <= size <= 64*1024**2
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("invalid result size/hash")
        block = base64.b64decode(payload["data"], validate=True)
        if len(block) > 256*1024 or offset + len(block) > size:
            raise ValueError("result block exceeds budget")
        folder = artifact_root() / record.job_id / f"node-results-{record.attempt}"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder.parent / f".node-results-{record.attempt}.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            path = folder / name
            existing = path.stat().st_size if path.exists() else 0
            if path.exists() and existing == offset == size:
                self._register_result_file(record, path, size, digest)
                return {"offset": existing}
            if existing != offset:
                if not offset + len(block) <= existing <= size:
                    raise ValueError("result upload offset changed")
                with path.open("rb") as current:
                    current.seek(offset)
                    if current.read(len(block)) != block:
                        raise ValueError("result upload offset changed")
                if existing == size:
                    self._register_result_file(record, path, size, digest)
                return {"offset": existing}
            files = tuple(p for p in folder.iterdir() if p.name != ".upload.lock")
            used = sum(p.stat().st_size for p in files)
            registered = self.repository.list_artifacts(job_id=record.job_id, owner=record.owner)
            registered_paths = {item["relative_path"] for item in registered if item.get("state") == "active"}
            if path.relative_to(artifact_root()).as_posix() in registered_paths:
                raise ValueError("registered result bytes are immutable")
            staging = sum(p.stat().st_size for p in files if p.relative_to(artifact_root()).as_posix() not in registered_paths)
            quota = self.repository.storage_quota(owner=record.owner, default_bytes=default_user_quota_bytes())
            if ((len(files) >= 32 and not (folder / name).exists()) or used + len(block) > min(quota, 128*1024**2)
                    or self.repository.storage_usage(owner=record.owner) + staging + len(block) > quota):
                raise ValueError("Job result storage budget exceeded")
            with path.open("ab") as handle:
                handle.write(block)
            if path.stat().st_size == size:
                self._register_result_file(record, path, size, digest, discard_invalid=True)
            return {"offset": offset + len(block)}

    def publish_report(self, node_id: str, payload: dict) -> dict:
        from server.jobs.artifacts import artifact_root
        from server.jobs.storage.couchdb_reports import publish_job_report
        record = self._record(node_id, payload)
        if record.status is not JobStatus.RUNNING or self.repository.cancel_requested(record.job_id, record.attempt):
            raise ValueError("report requires an active uncancelled JobAttempt")
        root = artifact_root()
        folder = root / record.job_id / f"node-results-{record.attempt}"
        names = payload.get("files")
        if (not isinstance(names, list) or not 1 <= len(names) <= 32
                or any(not isinstance(name, str) or not _RESULT_FILE_NAME.fullmatch(name) for name in names)
                or len(set(names)) != len(names)):
            raise ValueError("bounded verified report files required")
        registered = self.repository.list_artifacts(job_id=record.job_id, owner=record.owner)
        verified = {item["name"]: item for item in registered if item.get("state") == "active"}
        for name in names:
            path = folder / name
            item = verified.get(name)
            if (item is None or item["relative_path"] != path.relative_to(root).as_posix()
                    or not path.is_file() or path.is_symlink()
                    or item["size_bytes"] != path.stat().st_size):
                raise ValueError("report contains unverified files for this attempt")
        ref = publish_job_report(
            job_id=record.job_id, attempt=record.attempt, owner=record.owner,
            reports_dir=str(folder), file_names=names,
            metadata={"node_id": node_id, "engine": "nautilus_trader"},
            owner_subject=record.owner_subject,
        )
        if ref:
            self.repository.set_report_ref(record.job_id, ref)
        return {"report_ref": ref}
