"""Initialize private phase-2 state inside the admitted phase-1 image, offline.

No market data or credentials are transferred by this script. Service starts and
replay are deliberately separate operations requiring qualified local inputs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil


def initialize(root: Path, seed: Path) -> dict:
    from tests.benchmarks.package_leomax_phase1 import validate_seed
    from tests.benchmarks.prepare_execution_fixture import prepare

    root, seed = Path(root), Path(seed)
    # Validate the complete allowlisted metadata before creating private state.
    validate_seed(seed)
    if not root.is_dir() or any(root.iterdir()):
        raise ValueError("acceptance root must be an existing empty private directory")
    with seed.open("rb") as stream:
        seed_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    root.chmod(0o700)
    result = prepare(root / "fixture")
    shutil.copyfile(seed, root / "metadata.sqlite")
    (root / "metadata.sqlite").chmod(0o600)
    (root / "tmp").mkdir(mode=0o700)
    report = {
        "schema": "tr443-private-execution-preparation-v1",
        "fixture": result,
        "metadata_sha256": seed_hash,
        "services_started": False,
        "production_contacted": False,
        "market_data_copied": False,
        "replay_ready": False,
        "remaining_gates": ["qualified_local_market_snapshot", "isolated_service_image_ids",
                            "service_health_and_keycloak_import", "runtime_memory_and_storage_admission"],
        "runtime_memory_mib": {"worker_and_controller": 2048, "data_io": 1024,
                               "rabbitmq": 512, "couchdb": 1024, "keycloak": 1200},
        "additional_disk_limit_bytes": 4 * 1024**3,
    }
    with (root / "preparation.json").open("x", encoding="utf-8") as stream:
        (root / "preparation.json").chmod(0o600)
        json.dump(report, stream, indent=2)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acceptance-root", required=True, type=Path)
    parser.add_argument("--metadata-seed", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(initialize(args.acceptance_root, args.metadata_seed), indent=2))


if __name__ == "__main__":
    main()
