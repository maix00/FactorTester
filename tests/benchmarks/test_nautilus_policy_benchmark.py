from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from tests.benchmarks import bench_nautilus_real_t_tl_policy_matrix as benchmark


def test_receipt_serialization_failure_preserves_previous_complete_evidence(tmp_path):
    path = tmp_path / "receipt.json"
    previous = {"factor_trace_order_fill_parity": True}
    benchmark._write_receipt(path, previous)
    with pytest.raises(ValueError):
        benchmark._write_receipt(path, {"incomplete": float("nan")})
    assert json.loads(path.read_text()) == previous
    assert list(tmp_path.iterdir()) == [path]


def test_real_policy_benchmark_uses_one_frozen_window_for_catalog_and_run_spec(tmp_path):
    start = "2025-01-01T00:00:00Z"
    end = "2025-02-01T00:00:00Z"
    request = benchmark._request(tmp_path, start_utc=start, end_utc=end)
    plan = benchmark._execution_plan(
        ("threshold-case",), "incremental",
        start_utc=start, end_utc=end,
    )

    assert (request.start_utc, request.end_utc) == (start, end)
    assert (request.start_ns, request.end_ns) == (
        benchmark._ns(start), benchmark._ns(end),
    )
    assert (benchmark._ns(plan.start_utc), benchmark._ns(plan.end_utc)) == (
        benchmark._ns(start), benchmark._ns(end),
    )


def test_latency_summary_reports_median_nearest_rank_p95_and_sample_count():
    summary = benchmark._latency_summary([1.0, 4.0, 2.0, 3.0])

    assert summary == {
        "samples": 4,
        "p50_seconds": 2.5,
        "p95_seconds": 4.0,
        "max_seconds": 4.0,
    }


def test_between_screen_is_bounded_around_the_higher_reference_price():
    strategies = benchmark._strategies(("T", "TL"), {"T": 100.0, "TL": 110.0})
    families = [
        strategy["family"] for strategy in strategies
        if strategy["family"].screen_rule == "between"
    ]

    assert len(families) == 3
    assert all(
        (family.screen_lower, family.screen_upper) == (105.0, 115.0)
        for family in families
    )


def test_full_report_verifier_reads_compressed_ledgers_and_checks_receipt(tmp_path):
    files = {
        "tearsheet.html": b"<html>Report</html>",
        "orders.csv": b"client_order_id\n1\n",
        "fills.csv": b"client_order_id\n1\n",
        "positions.csv": b"position_id\n1\n",
        "account.csv.gz": gzip.compress(b"currency\nCNY\nCNY\n"),
        "portfolio_equity.json": b"{}",
    }
    receipt = {"artifacts": []}
    for name, body in files.items():
        (tmp_path / name).write_bytes(body)
        receipt["artifacts"].append({
            "name": name, "size_bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
        })
    (tmp_path / "nautilus_receipt.json").write_text(json.dumps(receipt), encoding="utf-8")

    paths, rows = benchmark._verify_full_report(tmp_path)

    assert paths["account.csv"].name == "account.csv.gz"
    assert rows == {"positions.csv": 1, "account.csv": 2}
    (tmp_path / "orders.csv").write_bytes(files["orders.csv"].replace(b"1", b"2"))
    with pytest.raises(AssertionError, match="failed receipt verification: orders.csv"):
        benchmark._verify_full_report(tmp_path)


def test_isolated_data_io_process_reports_its_own_high_water_mark():
    # The Unix socket path has a tighter limit than pytest's fixture path.
    with TemporaryDirectory(prefix="tr-io-rss-", dir="/tmp") as root:
        (Path(root) / "catalogs").mkdir()
        with benchmark._local_data_io(Path(root)) as metrics:
            assert not metrics
        assert metrics["peak_rss_bytes"] > 0


def test_replay_shared_cache_uses_its_own_root_and_restores_host_policy(tmp_path, monkeypatch):
    import os

    monkeypatch.setenv("TR_SHARED_DATA_CACHE_ROOT", "/host/cache")
    monkeypatch.setenv("TR_SHARED_DATA_CACHE_BYTES", "123")
    with benchmark._isolated_shared_cache(tmp_path):
        assert os.environ["TR_SHARED_DATA_CACHE_ROOT"] == str(tmp_path / "arrow-cache")
        assert os.environ["TR_SHARED_DATA_CACHE_BYTES"] == str(96 * 1024**2)
    assert os.environ["TR_SHARED_DATA_CACHE_ROOT"] == "/host/cache"
    assert os.environ["TR_SHARED_DATA_CACHE_BYTES"] == "123"
