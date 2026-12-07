"""Offline image admission and commands; never contacts Docker or starts work."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


def expected_inputs(repo: Path, *, requirements_profile: Path | None = None) -> dict:
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()
    return {
        "source_revision": git("rev-parse", "HEAD"),
        "alpha_revision": git("rev-parse", "HEAD:vendor/py-alpha-lib"),
        "nautilus_revision": git("rev-parse", "HEAD:vendor/nautilus_trader"),
        "composition_lock_sha256": hashlib.sha256(
            (repo / "native/traderesearch_nautilus_runtime/Cargo.lock").read_bytes()).hexdigest(),
        "requirements_sha256": hashlib.sha256(
            (requirements_profile or repo / "deploy/requirements-public-linux.txt").read_bytes()).hexdigest(),
        "platform": "linux/amd64", "python_abi": "cp314",
    }


def plan(expected: dict, image: dict | None = None, receipt: dict | None = None) -> dict:
    blockers = []
    identity = (image or {}).get("Id", "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", identity):
        blockers.append("immutable_image_id_missing")
    if image is None or (image.get("Os"), image.get("Architecture")) != ("linux", "amd64"):
        blockers.append("linux_amd64_image_required")
    labels = ((image or {}).get("Config") or {}).get("Labels") or {}
    if labels.get("org.opencontainers.image.revision") != expected["source_revision"]:
        blockers.append("image_source_revision_mismatch")
    if labels.get("org.traderesearch.nautilus.revision") != expected["nautilus_revision"]:
        blockers.append("image_nautilus_revision_mismatch")
    for item in ((image or {}).get("Config") or {}).get("Env") or []:
        name, _, value = item.partition("=")
        if value and (name in {"TR_MANAGER_ENDPOINT", "FACTORTESTER_BROKER_URL",
                              "FACTORTESTER_COUCHDB_URL"} or "SECRET" in name or "PASSWORD" in name):
            blockers.append("image_contains_connection_or_credential_environment")
            break
    if receipt is None or receipt.get("image_id") != identity or any(
        receipt.get(key) != value for key, value in expected.items()
    ) or not re.fullmatch(r"[0-9a-f]{64}", (receipt or {}).get("extension_sha256", "")):
        blockers.append("matching_linux_native_receipt_required")
    return {
        "dry_run": True, "expected": expected, "image_id": identity or None,
        "admitted_for_offline_probe": not blockers, "blockers": blockers,
        "budgets_mib": {"io_probe": 1024, "worker_and_controller": 2048,
                        "data_io": 1024, "rabbitmq": 512, "couchdb": 1024,
                        "keycloak": 1200},
        "worker_cpus": 2, "worker_children": 1, "prefetch": 1, "swap": False,
        "total_runtime_budget_mib": 5808,
        "container_entrypoint": "python", "pull_policy": "never",
        "production_registration": False,
        "next_step": "network-none runtime/IPC probe" if not blockers else "inspect or prepare matching immutable runtime",
        "receipt_limit": "An offline receipt is a claim from a trusted build/distribution; verify the actual binary inside the image before worker acceptance.",
    }


def probe_command(image_id: str, tests_root: Path, receipt_path: Path) -> list[str]:
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise ValueError("an inspected immutable image ID is required")
    return ["docker", "run", "--rm", "--pull=never", "--network=none", "--read-only",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user=1000:1000", "--cpus=2",
            "--memory=1g", "--memory-swap=1g", "--pids-limit=128",
            "--tmpfs=/tmp:size=67108864", "--env=PYTHONDONTWRITEBYTECODE=1",
            "--mount", f"type=bind,src={tests_root.resolve()},dst=/opt/factortester/app/tests,readonly",
            "--mount", f"type=bind,src={receipt_path.resolve()},dst=/acceptance-receipt.json,readonly",
            "--workdir=/opt/factortester/app", "--entrypoint=python", image_id,
            "-m", "tests.benchmarks.verify_execution_io", "--receipt", "/acceptance-receipt.json"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--image-inspect", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--requirements-profile", type=Path)
    args = parser.parse_args()
    image = json.loads(args.image_inspect.read_text()) if args.image_inspect else None
    if isinstance(image, list):
        if len(image) != 1:
            parser.error("inspect exactly one image")
        image = image[0]
    receipt = json.loads(args.receipt.read_text()) if args.receipt else None
    value = plan(expected_inputs(args.repo, requirements_profile=args.requirements_profile), image, receipt)
    if value["admitted_for_offline_probe"]:
        value["probe_command"] = probe_command(value["image_id"], args.repo / "tests", args.receipt)
    print(json.dumps(value, indent=2))


if __name__ == "__main__":
    main()
