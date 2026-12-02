from pathlib import Path

import pytest

from tests.benchmarks import bench_historical_duration_native as benchmark


def test_raw_diagnostic_stages_one_physical_and_one_unadjusted_scope_per_product(tmp_path, monkeypatch):
    def stage(request):
        signals, execution = request.staging_requests
        assert tuple(path.rsplit("/", 1)[-1] for path in signals.paths) == (
            "T.CFE::primary_raw", "TL.CFE::primary_raw",
        )
        assert signals.role == "signal"
        assert execution.role == "execution"
        assert len(execution.paths) == 2
        assert request.source_manager_id == request.source_node_id == "duration-diagnostic"
        assert request.source_installation_ref
        assert request.source_authority == request.source_installation_ref
        return benchmark.CatalogSet(())

    monkeypatch.setattr(benchmark.source_catalog, "stage_catalogs", stage)
    refs, peak = benchmark.stage_raw_catalogs(
        tmp_path, "2024-01-01T00:00:00Z", "2025-05-30T00:00:00Z",
    )
    assert refs == ((), (), ())
    assert peak > 0


def test_duration_comparison_requires_finite_post_warmup_output_for_both_products(tmp_path):
    path = Path(tmp_path) / "trace.jsonl"
    path.write_text(
        '{"available_at_ns":1,"values":[1,1]}\n'
        '{"available_at_ns":2,"values":[2,null]}\n'
    )
    with pytest.raises(ValueError, match="did not produce a finite result"):
        benchmark.trace_summary(path, start_ns=2, product_count=2)

    path.write_text(
        '{"available_at_ns":1,"values":[9,9]}\n'
        '{"available_at_ns":2,"values":[2,null]}\n'
        '{"available_at_ns":3,"values":[3,4]}\n'
    )
    report = benchmark.trace_summary(path, start_ns=2, product_count=2)
    assert report["rows"] == 2
    assert report["finite_values"] == [2, 1]


@pytest.mark.parametrize("field,event", [
    ("ts_init", "10"),
    ("ts_event", "1970-01-01T00:00:00.000000010Z"),
])
def test_diagnostic_refuses_ledger_activity_during_warmup(tmp_path, field, event):
    ledger = tmp_path / "ledger.csv"
    ledger.write_text(f"{field}\n{event}\n")
    assert benchmark.checked_ledger_bounds(ledger, field=field, start_ns=10, end_ns=20) == (10, 10)
    with pytest.raises(ValueError, match="outside the formal trading window"):
        benchmark.checked_ledger_bounds(ledger, field=field, start_ns=11, end_ns=20)
