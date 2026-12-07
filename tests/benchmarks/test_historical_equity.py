from decimal import Decimal
import hashlib
import json

import pytest

from tests.benchmarks.verify_historical_equity import compare_equity, complete_equity, retained_equity_page


def page(job, timestamps, values, *, total=3, visible=None):
    return {
        "job_id": job, "artifact_name": "equity_curve_data", "storage_server_id": "manager",
        "data": {
            "query_mode": "series",
            "series": [{
                "currency": "CNY", "timestamps": timestamps, "values": values,
                "drawdown": [0] * len(timestamps), "max_drawdown": [0] * len(timestamps),
            }],
            "sampling": {
                "source_points": total, "returned_points": len(timestamps),
                "visible_points": len(timestamps) if visible is None else visible,
            },
        },
    }


def retained_fixture(*, job="original", count=3, currency="CNY"):
    curve = page(job, [1, 2, 3], [100, 101, 103])["data"]["series"][0]
    curve.update(label="T", currency=currency)
    data = {"schema_version": 1, "artifact_kind": "equity_curve", "series": [curve]}
    receipt = {"schema_version": 1, "artifact_kind": "equity_curve",
               "series": [{"label": "T", "points": count}]}
    raw = [json.dumps(value).encode() for value in (data, receipt)]
    manifest = {"storage_server_id": "public-manager", "artifacts": [
        {"job_id": job, "name": name, "state": "active", "size_bytes": len(value),
         "content_hash": hashlib.sha256(value).hexdigest()}
        for name, value in zip(("equity_curve_data", "equity_curve_receipt"), raw, strict=True)
    ]}
    return manifest, *raw


def test_retained_attachment_adapter_preserves_original_job_and_observations():
    manifest, data, receipt = retained_fixture()
    original = retained_equity_page("original", manifest, data, receipt)
    replay = page("native", [1, 2, 3], [100, 101, 103])
    assert compare_equity([original], [replay])["exact"]
    assert original["storage_server_id"] == "public-manager"
    assert original["data"]["series"][0]["timestamps"] == [1, 2, 3]


@pytest.mark.parametrize("changed", ["data", "receipt", "job", "missing", "duplicate", "deleted"])
def test_retained_adapter_requires_exact_manifest_bytes_and_identity(changed):
    manifest, data, receipt = retained_fixture()
    job = "original"
    if changed == "data":
        data += b" "
    elif changed == "receipt":
        receipt += b" "
    elif changed == "job":
        job = "other"
    elif changed == "missing":
        manifest["artifacts"].pop()
    elif changed == "duplicate":
        manifest["artifacts"].append(manifest["artifacts"][0])
    else:
        manifest["artifacts"][0]["state"] = "deleted"
    with pytest.raises(ValueError, match="manifest"):
        retained_equity_page(job, manifest, data, receipt)


@pytest.mark.parametrize(("count", "currency", "error"), [(4, "CNY", "every observation"),
                                                          (3, None, "explicit currency")])
def test_retained_receipt_count_and_currency_cannot_be_inferred(count, currency, error):
    manifest, data, receipt = retained_fixture(count=count, currency=currency)
    with pytest.raises(ValueError, match=error):
        retained_equity_page("original", manifest, data, receipt)


def test_equity_comparison_accepts_disjoint_unsampled_pages_in_any_order():
    reference = [page("T", [1, 2], [100, 101]), page("T", [3], [103])]
    replay = [page("new-T", [1, 2, 3], [100, 101, 103])]
    report = compare_equity(reversed(reference), replay)
    assert report["exact"]
    assert report["matching_timestamps"] == 3
    assert report["reference_job"] == "T"
    assert report["replay_job"] == "new-T"


def test_equity_comparison_reports_clock_and_value_mismatches():
    reference = [page("TL", [1, 2, 3], [100, Decimal("101.000000000000001"), 103])]
    replay = [page("new-TL", [1, 2, 4], [100, 101, 103])]
    report = compare_equity(reference, replay)
    assert not report["exact"]
    assert report["missing_timestamps"] == report["extra_timestamps"] == 1
    assert report["value_mismatches"] == {"values": 1, "drawdown": 0, "max_drawdown": 0}


@pytest.mark.parametrize("currency", [None, "", " ", 1])
def test_missing_currency_cannot_make_two_unknown_units_compare_as_equal(currency):
    reference = page("T", [1], [100], total=1)
    replay = page("new-T", [1], [100], total=1)
    for value in (reference, replay):
        value["data"]["series"][0]["currency"] = currency
    with pytest.raises(ValueError, match="explicit currency"):
        compare_equity([reference], [replay])


@pytest.mark.parametrize(("pages", "error"), [
    ([page("T", [1, 3], [100, 103], visible=3)], "sampled"),
    ([page("T", [1, 2], [100, 101])], "missing source points"),
    ([page("T", [1, 2], [100, 101]), page("T", [2], [101])], "duplicate"),
    ([page("T", [1, 2], [100, 101]), page("TL", [3], [103])], "inconsistent"),
    ([page("T", [1, 2, 3], [100, None, 103])], "nonfinite"),
])
def test_equity_comparison_rejects_incomplete_evidence(pages, error):
    with pytest.raises(ValueError, match=error):
        complete_equity(pages)


def test_full_windows_from_manager_projection_cover_all_2702_observations():
    from server.manager.services.job_artifact_query import query_artifact_value

    count = 2702
    reference = page("original-T", list(range(count)), [100] * count, total=count)
    replay = {**reference, "job_id": "replayed-T"}
    request = {"mode": "series", "max_points": 2000}

    sampled = {**reference, "data": query_artifact_value(reference["data"], request)}
    with pytest.raises(ValueError, match="sampled"):
        complete_equity([sampled])

    def project(job):
        return [
            {**job, "data": query_artifact_value(job["data"], {**request, **bounds})}
            for bounds in ({"to": 1351}, {"from": 1352})
        ]

    report = compare_equity(project(reference), project(replay))
    assert report["exact"]
    assert report["matching_timestamps"] == count
    with pytest.raises(ValueError, match="distinct Jobs"):
        compare_equity(project(reference), project(reference))


def test_historical_epoch_and_native_iso_compare_at_exact_nanosecond_precision():
    instant = 1738717200000000123
    reference = [page("T", [instant], [100], total=1)]
    replay = [page("new-T", ["2025-02-05T09:00:00.000000123+08:00"], [100], total=1)]
    assert compare_equity(reference, replay, reference_integer_unit="ns")["exact"]

    replay[0]["data"]["series"][0]["timestamps"] = ["2025-02-05T01:00:00.000000124Z"]
    assert not compare_equity(reference, replay, reference_integer_unit="ns")["exact"]

    replay[0]["data"]["series"][0]["timestamps"] = ["2025-02-05T01:00:00"]
    with pytest.raises(ValueError, match="timezone-aware"):
        compare_equity(reference, replay, reference_integer_unit="ns")
