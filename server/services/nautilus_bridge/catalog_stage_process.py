"""Run source-owned catalog staging outside the Nautilus replay process."""

from __future__ import annotations

from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from typing import Any, Callable

from traderesearch_data.nautilus import (
    CatalogMemberRef,
    CatalogSet,
    ContinuousAdjustmentPolicy,
    ExecutionRouteRef,
    SignalCatalogRef,
    TermCurveCatalogRef,
)

_MODULE = "server.services.nautilus_bridge.catalog_stage_process"


def _catalog_manifest(catalogs: CatalogSet) -> dict[str, Any]:
    physical_index = {ref: index for index, ref in enumerate(catalogs.refs)}
    signal_index = {ref: index for index, ref in enumerate(catalogs.signal_refs)}
    return {
        "physical": [asdict(ref) for ref in catalogs.refs],
        "signals": [asdict(ref) for ref in catalogs.signal_refs],
        "routes": [{
            "physical": physical_index[route.execution_ref],
            "signal": signal_index[route.signal_ref],
            "effective_at_ns": route.effective_at_ns,
            "observed_at_ns": route.observed_at_ns,
            "mapping_ref": route.mapping_ref,
            "availability_basis": route.availability_basis,
        } for route in catalogs.execution_routes],
    }


def _catalog_set(manifest: dict[str, Any]) -> CatalogSet:
    physical = tuple(
        CatalogMemberRef(**{**row, "catalog_dir": Path(row["catalog_dir"])})
        for row in manifest["physical"]
    )
    signals = []
    for row in manifest["signals"]:
        curve = row["term_curve_catalog"]
        if curve is not None:
            curve = TermCurveCatalogRef(
                **{**curve, "catalog_dir": Path(curve["catalog_dir"]),
                   "columns": tuple(curve["columns"]),
                   "catalog_files": tuple(map(tuple, curve["catalog_files"]))},
            )
        signals.append(SignalCatalogRef(
            **{**row, "catalog_dir": Path(row["catalog_dir"]),
               "adjustment_policy": ContinuousAdjustmentPolicy.from_value(row["adjustment_policy"]),
               "term_curve_catalog": curve},
        ))
    routes = tuple(ExecutionRouteRef(
        signal_ref=signals[row["signal"]], execution_ref=physical[row["physical"]],
        effective_at_ns=row["effective_at_ns"], observed_at_ns=row["observed_at_ns"],
        mapping_ref=row["mapping_ref"], availability_basis=row["availability_basis"],
    ) for row in manifest["routes"])
    return CatalogSet(physical, tuple(signals), routes)


def _encode_path(value: object) -> str:
    if not isinstance(value, Path):
        raise TypeError(f"unsupported catalog staging metadata type: {type(value).__name__}")
    return str(value)


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, default=_encode_path, allow_nan=False), encoding="utf-8")


def stage_catalogs_for_job(
    *, target_root: Path, check_cancelled: Callable[[], None], **request: Any,
) -> CatalogSet:
    """Wait for one staging process and read its manifest after the process exits."""
    check_cancelled()
    with TemporaryDirectory(prefix=".catalog-stage-", dir=target_root.parent) as raw:
        control = Path(raw)
        request_path = control / "request.json"
        result_path = control / "result.json"
        _write_json(request_path, {**request, "target_root": str(target_root)})
        with subprocess.Popen(
            [sys.executable, "-m", _MODULE, str(request_path), str(result_path)],
            stdin=subprocess.PIPE,
        ) as child:
            try:
                while True:
                    check_cancelled()
                    try:
                        exit_code = child.wait(timeout=0.25)
                        break
                    except subprocess.TimeoutExpired:
                        continue
                check_cancelled()
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
        if not result_path.is_file():
            raise RuntimeError(f"catalog staging process exited without a result (status {exit_code})")
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if exit_code != 0:
            raise ValueError(f"catalog staging failed: {result.get('error', exit_code)}")
        catalogs = _catalog_set(result["catalogs"])
        root = target_root.resolve()
        directories = [
            *(ref.catalog_dir for ref in catalogs.refs),
            *(ref.catalog_dir for ref in catalogs.signal_refs),
            *(ref.term_curve_catalog.catalog_dir for ref in catalogs.signal_refs
              if ref.term_curve_catalog is not None),
        ]
        if any(not path.resolve().is_relative_to(root) for path in directories):
            raise ValueError("catalog staging returned a directory outside the Job staging root")
        return catalogs


def _stop_when_parent_exits() -> None:
    # The parent leaves this pipe open for the lifetime of the staging process.
    os.read(0, 1)
    os._exit(1)


def _main(request_path: str, result_path: str) -> int:
    Thread(target=_stop_when_parent_exits, daemon=True, name="catalog-stage-lease").start()
    from .catalog_staging import stage_run_spec_catalogs

    try:
        request = json.loads(Path(request_path).read_text(encoding="utf-8"))
        request["target_root"] = Path(request["target_root"])
        request["term_columns"] = tuple(request.get("term_columns", ()))
        catalogs = stage_run_spec_catalogs(**request)
        _write_json(Path(result_path), {"catalogs": _catalog_manifest(catalogs)})
        return 0
    except Exception as exc:
        _write_json(Path(result_path), {"error": f"{type(exc).__name__}: {exc}"})
        return 1


if __name__ == "__main__":
    sys.exit(_main(*sys.argv[1:]))
