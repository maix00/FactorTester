from __future__ import annotations

from tests.benchmarks import bench_nautilus_real_t_tl_policy_matrix as benchmark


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
