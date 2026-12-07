"""Typed immutable snapshot inputs over the existing retained-Job data plane.

Only the control projection changes; authoritative old RunSpecs stay intact.
This initial codec is the source-owned screening snapshot, never a Bar offer.
"""
from dataclasses import fields, asdict
import hashlib
import json
import os
from pathlib import Path
import tempfile

from server.jobs.artifacts import artifact_root, default_user_quota_bytes

MODE = "retained_snapshot.v1"
NAME = "snapshot_input__screening"
LIMIT = 128 * 1024**2


def requirement(spec, owner):
    source = spec["screening_input"]
    if source.get("contract") != "screening-source-input.v1":
        raise ValueError("unsupported retained snapshot contract")
    digest = str(spec["screening_input_sha256"])
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("invalid snapshot identity")
    return dict(contract=source["contract"], snapshot_ref=source["source_snapshot_ref"],
                content_hash=digest, owner=owner,
                bundle_ref=source["provider_bundle"]["snapshot_id"])


def retain(repository, record):
    identity = requirement(record.job_spec["run_spec"], record.owner)
    old = repository.load_artifact(job_id=record.job_id, name=NAME, owner=record.owner)
    if old and old.get("state") != "active":
        raise ValueError("deleted retained inputs cannot be recreated")
    if old and old.get("state") == "active":
        if old["content_hash"] != identity["content_hash"]:
            raise ValueError("retained snapshot identity changed")
        return {**identity, **{k: old[k] for k in ("name", "size_bytes", "content_hash")}}
    inputs = repository.list_artifacts(job_id=record.job_id, owner=record.owner)
    if sum(a.get("artifact_role") == "input" and a.get("state") == "active" for a in inputs) >= 256:
        raise ValueError("retained input count exceeds existing transfer budget")
    retained = sum(int(a["size_bytes"]) for a in inputs
                   if a.get("artifact_role") == "input" and a.get("state") == "active")
    quota = repository.storage_quota(owner=record.owner, default_bytes=default_user_quota_bytes())
    remaining = min(LIMIT - retained, quota - repository.storage_usage(owner=record.owner))
    folder = artifact_root() / record.job_id / "inputs" / "snapshot"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = folder / (identity["content_hash"] + ".json")
    fd, staging = tempfile.mkstemp(dir=folder, prefix=".snapshot-")
    total = 0
    h = hashlib.sha256()
    try:
        encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":"), allow_nan=False)
        with os.fdopen(fd, "wb") as stream:
            for text in encoder.iterencode(record.job_spec["run_spec"]["screening_input"]):
                block = text.encode(); total += len(block)
                if total > remaining:
                    raise ValueError("retained snapshot exceeds existing input/quota budget")
                stream.write(block); h.update(block)
        if h.hexdigest() != identity["content_hash"]:
            raise ValueError("frozen snapshot content hash mismatch")
        os.replace(staging, target)
        repository.record_artifact(
            job_id=record.job_id, name=NAME, relative_path=target.relative_to(artifact_root()).as_posix(),
            content_type="application/json", content_hash=h.hexdigest(), size_bytes=total,
            artifact_role="input", artifact_kind="retained_snapshot", file_name=target.name,
            title_zh="冻结基金快照输入",
        )
    finally:
        Path(staging).unlink(missing_ok=True)
    return {**identity, "name": NAME, "size_bytes": total}


def project_record(record, repository):
    """No asdict traversal of the bulk input before removing it."""
    manifest = retain(repository, record)
    value = {f.name: getattr(record, f.name) for f in fields(record)}
    for key in ("entitlement", "terminal_assurance"):
        if value[key] is not None:
            value[key] = asdict(value[key])
    spec = {k: v for k, v in record.job_spec["run_spec"].items() if k != "screening_input"}
    spec["screening_input_ref"] = manifest
    value["job_spec"] = {**record.job_spec, "run_spec": spec}
    plan = record.execution_plan
    if isinstance(plan, dict) and "run_spec" in plan:
        value["execution_plan"] = {**plan, "run_spec": spec}
    return value


def hydrate(record, local_files):
    """Restore exactly the original authority bytes in the attempt's scope."""
    import orjson
    from server.jobs.artifacts import resolve_artifact_path
    spec = record.job_spec["run_spec"]
    ref = spec.get("screening_input_ref")
    if ref is None:
        return None
    matches = [a for a in local_files if a["name"] == ref["name"]]
    if len(matches) != 1 or matches[0]["content_hash"] != ref["content_hash"]:
        raise ValueError("snapshot manifest identity mismatch")
    path = resolve_artifact_path(matches[0]["relative_path"], expected_hash=ref["content_hash"])
    if path.stat().st_size != ref["size_bytes"] or path.stat().st_size > LIMIT:
        raise ValueError("snapshot byte count mismatch")
    source = json.loads(path.read_bytes())
    if (source.get("contract") != ref["contract"]
            or source.get("source_snapshot_ref") != ref["snapshot_ref"]
            or record.owner != ref["owner"]):
        raise ValueError("snapshot semantic/owner identity mismatch")
    del spec["screening_input_ref"]
    spec["screening_input"] = source
    actual = hashlib.sha256(orjson.dumps(record.job_spec, option=orjson.OPT_SORT_KEYS)).hexdigest()
    if actual != record.job_spec_hash:
        del spec["screening_input"]; spec["screening_input_ref"] = ref
        raise ValueError("hydrated JobSpec differs from frozen authority")
    return ref
