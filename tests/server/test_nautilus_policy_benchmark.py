from __future__ import annotations

from tests.server import bench_nautilus_real_t_tl_policy_matrix as benchmark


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
