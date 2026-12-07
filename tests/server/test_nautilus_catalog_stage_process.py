"""Exercise the private staging subprocess and its typed result boundary."""

from concurrent.futures import CancelledError
import json
import subprocess
import sys

import pytest

from server.services.nautilus_bridge import catalog_stage_process as stage
from traderesearch_data.nautilus import (
    CatalogMemberRef, CatalogSet, ExecutionRouteRef, SignalCatalogRef, TermCurveCatalogRef,
)


def test_catalog_stage_wire_round_trip_preserves_frozen_routes_and_curve(tmp_path):
    fingerprint = "sha256:" + "a" * 64
    common = {
        "authority": "fixture", "bundle_id": "Local", "bundle_version": "1",
        "bundle_fingerprint": fingerprint, "source_revision": fingerprint,
        "source_product_ref": "T.CFE",
    }
    curve = TermCurveCatalogRef(
        **common, signal_member_id="minute", member_id="daily", product_ref="signal:T",
        installation_ref="", manager_id="", node_id="", catalog_dir=tmp_path / "daily",
        columns=("CLOSE",), catalog_files=(("curve.parquet", "FactorTermCurveSnapshot", 7, "b" * 64),),
        count=1, first_available_ns=1, last_available_ns=1,
    )
    signal = SignalCatalogRef(
        **common, member_id="minute", series_ref="T.causal", product_ref="signal:T",
        instrument_id="SIG.CFFEX", catalog_dir=tmp_path / "signal",
        bar_type="SIG.CFFEX-1-MINUTE-LAST-EXTERNAL", price_basis="raw",
        term_curve_catalog=curve,
    )
    physical = CatalogMemberRef(
        **common, member_id="physical", product_ref="contract:T2406", contract_uid="CFFEX|F|T|2406",
        catalog_dir=tmp_path / "physical", bar_type="T2406.CFFEX-1-MINUTE-LAST-EXTERNAL",
    )
    route = ExecutionRouteRef(signal, physical, 1, 1, "mapping:1", "source_timestamp")
    catalogs = CatalogSet((physical,), (signal,), (route,))
    manifest = tmp_path / "result.json"

    stage._write_json(manifest, stage._catalog_manifest(catalogs))

    assert stage._catalog_set(json.loads(manifest.read_text())) == catalogs


def test_catalog_stage_reports_child_failure_and_cleans_control_files(tmp_path):
    with pytest.raises(ValueError, match="catalog staging request has no members"):
        stage.stage_catalogs_for_job(
            target_root=tmp_path / "catalogs", check_cancelled=lambda: None,
            staging_requests=[], source_key="", frequency="", start_utc="", end_utc="",
        )
    assert list(tmp_path.iterdir()) == []


def test_catalog_stage_cancellation_reaps_child(tmp_path, monkeypatch):
    child = None
    popen = subprocess.Popen

    def start(*args, **kwargs):
        nonlocal child
        child = popen(*args, **kwargs)
        return child

    class CancelAfterSpawn:
        def __call__(self):
            if child is not None:
                raise CancelledError()

    monkeypatch.setattr(stage.subprocess, "Popen", start)
    with pytest.raises(CancelledError):
        stage.stage_catalogs_for_job(target_root=tmp_path / "catalogs", check_cancelled=CancelAfterSpawn())
    assert child is not None and child.poll() is not None
    assert list(tmp_path.iterdir()) == []


def test_catalog_stage_parent_lease_exits_at_eof():
    command = [
        sys.executable, "-c",
        "from server.services.nautilus_bridge.catalog_stage_process import _stop_when_parent_exits; "
        "_stop_when_parent_exits()",
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as child:
        assert child.stdin is not None
        child.stdin.close()
        try:
            assert child.wait(timeout=3) == 1
        finally:
            if child.poll() is None:
                child.kill()
