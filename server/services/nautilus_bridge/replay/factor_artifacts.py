"""Pack native factor publications without converting their values in Python."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from server.jobs.report_outputs.native_backtest import FACTOR_SERIES_FILE, FACTOR_SERIES_MANIFEST

MAX_FACTOR_ARTIFACT_BYTES = 32 * 1024 * 1024


def factor_artifact_directory(output: Path) -> Path:
    return output.with_name(f"{output.name}-factors")


def write_factor_manifest(directory: Path, layout: dict) -> dict:
    source = directory / FACTOR_SERIES_FILE
    with source.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = {
        "schema_version": 1,
        "encoding": "jsonl+gzip",
        "timestamp_unit": "ns",
        "layout": "output-major, then product-major",
        "file": {"name": source.name, "size_bytes": source.stat().st_size, "sha256": digest},
        **layout,
    }
    (directory / FACTOR_SERIES_MANIFEST).write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8",
    )
    return {"rows": layout["rows"], **manifest["file"]}
