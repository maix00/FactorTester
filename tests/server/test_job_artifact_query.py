from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from server.jobs.artifacts import load_json_artifact, resolve_artifact_path
from server.manager.services.job_artifact_query import query_artifact_value


def test_artifact_path_verifies_content_without_loading_a_whole_file(tmp_path, monkeypatch):
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path))
    path = tmp_path / "fills.csv"
    payload = b"price,qty\n101,1\n"
    path.write_bytes(payload)
    expected_hash = hashlib.sha256(payload).hexdigest()

    def fail_read_bytes(_):
        pytest.fail("hash verification materialized the artifact")

    monkeypatch.setattr(Path, "read_bytes", fail_read_bytes)
    assert resolve_artifact_path(path.name, expected_hash=expected_hash) == path
    path.write_bytes(b"price,qty\n103,1\n")
    with pytest.raises(RuntimeError, match="integrity check failed"):
        resolve_artifact_path(path.name, expected_hash=expected_hash)


def test_json_artifact_hashes_the_same_bytes_it_deserializes(tmp_path, monkeypatch):
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path))
    path = tmp_path / "receipt.json"
    payload = b'{"ok":true}'
    path.write_bytes(payload)
    expected_hash = hashlib.sha256(payload).hexdigest()
    read_bytes = Path.read_bytes
    reads = []

    def observed_read_bytes(target):
        assert target == path
        reads.append(target)
        return read_bytes(target)

    monkeypatch.setattr(Path, "read_bytes", observed_read_bytes)
    assert load_json_artifact(path.name, expected_hash) == {"ok": True}
    assert reads == [path]
    path.write_bytes(b'{"ok":false}')
    with pytest.raises(RuntimeError, match="integrity check failed"):
        load_json_artifact(path.name, expected_hash)


def test_table_query_returns_only_requested_page() -> None:
    value = {
        "schema_version": 1,
        "artifact_kind": "order_detail",
        "columns": ["strategy", "order_id"],
        "rows": [
            {"strategy": "A", "order_id": f"order-{index}"}
            for index in range(105)
        ],
    }

    result = query_artifact_value(
        value, {"mode": "table", "page": 3, "page_size": 20},
    )

    assert result["query_mode"] == "table"
    assert result["page"] == 3
    assert result["page_size"] == 20
    assert result["total"] == 105
    assert result["columns"] == ["strategy", "order_id"]
    assert [row["order_id"] for row in result["rows"]] == [
        f"order-{index}" for index in range(40, 60)
    ]


def test_table_query_applies_filters_and_returns_facets_and_distinct_relations() -> None:
    value = {"rows": [
        {"strategy": "A", "account_id": "a1", "cash_pool_id": "p1"},
        {"strategy": "A", "account_id": "a2", "cash_pool_id": "p1"},
        {"strategy": "B", "account_id": "b1", "cash_pool_id": "p2"},
    ]}

    result = query_artifact_value(value, {
        "mode": "table",
        "filters": {"strategy": {
            "fields": ["strategy_id", "strategy"], "values": ["A"],
        }},
        "facets": {
            "account": ["account_id", "account"],
            "cash_pool": ["cash_pool_id", "cash_pool"],
        },
        "distinct": {"relations": {
            "strategy": ["strategy_id", "strategy"],
            "account": ["account_id", "account"],
            "cash_pool": ["cash_pool_id", "cash_pool"],
        }},
    })

    assert result["total"] == 2
    assert result["facets"] == {"account": ["a1", "a2"], "cash_pool": ["p1"]}
    assert result["distinct"]["relations"] == [
        {"strategy": "A", "account": "a1", "cash_pool": "p1"},
        {"strategy": "A", "account": "a2", "cash_pool": "p1"},
    ]


def test_series_query_downsamples_initial_view_and_refines_zoom_window() -> None:
    value = {
        "schema_version": 1,
        "artifact_kind": "equity_curve",
        "series": [{
            "label": "A",
            "timestamps": list(range(10_000)),
            "values": [float(index) for index in range(10_000)],
            "drawdown": [-(index % 100) / 100 for index in range(10_000)],
        }],
    }

    initial = query_artifact_value(
        value, {"mode": "series", "max_points": 600},
    )
    zoomed = query_artifact_value(value, {
        "mode": "series", "from": 4_000, "to": 4_199,
        "max_points": 600,
    })

    assert initial["query_mode"] == "series"
    assert len(initial["series"][0]["timestamps"]) <= 600
    assert len(initial["series"][0]["values"]) == len(
        initial["series"][0]["timestamps"],
    )
    assert len(initial["series"][0]["drawdown"]) == len(
        initial["series"][0]["timestamps"],
    )
    assert zoomed["series"][0]["timestamps"] == list(range(4_000, 4_200))
    assert zoomed["sampling"]["source_points"] == 10_000
    assert zoomed["sampling"]["visible_points"] == 200


def test_time_rows_query_filters_fields_range_and_point_count() -> None:
    value = {
        "schema_version": 1,
        "artifact_kind": "metrics_over_time",
        "rows": [
            {
                "series": strategy,
                "timestamp": timestamp,
                "annual_return": timestamp / 100,
                "unused": "large-field",
            }
            for strategy in ("A", "B")
            for timestamp in range(1_000)
        ],
    }

    result = query_artifact_value(value, {
        "mode": "time_rows", "from": 200, "to": 699,
        "max_points": 120,
        "fields": ["series", "timestamp", "annual_return"],
    })

    assert result["query_mode"] == "time_rows"
    assert len(result["rows"]) <= 240
    assert {row["series"] for row in result["rows"]} == {"A", "B"}
    assert all(200 <= row["timestamp"] <= 699 for row in result["rows"])
    assert all(
        set(row) == {"series", "timestamp", "annual_return"}
        for row in result["rows"]
    )


def test_time_rows_filters_instrument_and_strategy_before_sampling() -> None:
    rows = [
        {"timestamp": index, "instrument": "AU.SHF", "strategy": "chosen", "price": index}
        for index in range(100)
    ] + [
        {"timestamp": index, "instrument": "RB.SHF", "strategy": "chosen", "price": index}
        for index in range(100)
    ] + [
        {"timestamp": index, "instrument": "AU.SHF", "strategy": "other", "price": index}
        for index in range(100)
    ] + [{"timestamp": 50, "strategy": "chosen", "price": 50}]
    result = query_artifact_value({"rows": rows}, {
        "mode": "time_rows", "max_points": 20,
        "filters": {
            "instrument": {"fields": ["instrument", "product"], "values": ["AU.SHF"]},
            "strategy": {"fields": ["strategy_id", "strategy"], "values": ["chosen"]},
        },
    })
    assert result["sampling"]["source_rows"] == len(rows)
    assert result["sampling"]["visible_rows"] == 100
    assert len(result["rows"]) <= 20
    assert all(row["instrument"] == "AU.SHF" and row["strategy"] == "chosen"
               for row in result["rows"])


def test_time_rows_uses_native_order_submission_time() -> None:
    rows = [
        {"submitted_at": "2025-04-10T14:30:00+08:00", "product": "SHFE|F|AU|2506",
         "strategy": "screen_AU", "order_id": "first"},
        {"submitted_at": "2025-04-11T14:30:00+08:00", "product": "SHFE|F|AU|2506",
         "strategy": "screen_AU", "order_id": "later"},
    ]
    result = query_artifact_value({"rows": rows}, {
        "mode": "time_rows", "from": 1744266600000, "to": 1744266600000,
        "max_points": 20,
        "fields": ["submitted_at", "product", "strategy", "order_id"],
        "filters": {"product": {
            "fields": ["contract_uid", "instrument", "product"],
            "values": ["SHFE|F|AU|2506"],
        }},
    })
    assert [row["order_id"] for row in result["rows"]] == ["first"]


def test_time_rows_retains_order_with_later_lifecycle_phase() -> None:
    submitted = 1_744_266_600_000
    later = submitted + 86_400_000
    rows = [{
        "submitted_at": submitted, "product": "SHFE|F|AU|2506",
        "strategy": "screen_AU", "order_id": "first",
        "lifecycle": [
            {"kind": "submitted", "timestamp": submitted},
            {"kind": "action", "action": "cancel", "timestamp": later},
        ],
    }]
    result = query_artifact_value({"rows": rows}, {
        "mode": "time_rows", "from": later - 1000, "to": later + 1000,
        "fields": ["submitted_at", "product", "order_id", "lifecycle"],
        "filters": {"product": {
            "fields": ["product"], "values": ["SHFE|F|AU|2506"],
        }},
    })
    assert [row["order_id"] for row in result["rows"]] == ["first"]
    assert result["rows"][0]["lifecycle"][1]["action"] == "cancel"


def test_time_rows_matches_native_nanosecond_fills_by_order_id() -> None:
    rows = [
        {"timestamp": 1744266660000000000, "order_id": "selected", "fill_id": "one"},
        {"timestamp": 1744266660000000000, "order_id": "other", "fill_id": "two"},
    ]
    result = query_artifact_value({"rows": rows}, {
        "mode": "time_rows", "from": 1744266600000, "to": 1744266720000,
        "filters": {"order": {"fields": ["order_id"], "values": ["selected"]}},
    })
    assert [row["fill_id"] for row in result["rows"]] == ["one"]


def test_chart_range_uses_milliseconds_for_second_epoch_artifacts() -> None:
    value = {"series": [{
        "label": "A",
        "timestamps": [1_700_000_000, 1_700_000_060],
        "values": [100, 101],
    }]}

    result = query_artifact_value(value, {
        "mode": "series",
        "from": 1_700_000_000_000,
        "to": 1_700_000_030_000,
        "max_points": 20,
    })

    assert result["series"][0]["timestamps"] == [1_700_000_000]
    assert result["series"][0]["values"] == [100]


def test_series_projection_preserves_extrema_of_the_selected_drawdown():
    value = {"series": [{
        "timestamps": list(range(100)),
        "values": [100] * 100,
        "drawdown": [-0.71 if index == 45 else 0 for index in range(100)],
    }]}
    equities = query_artifact_value(value, {"mode": "series", "max_points": 20})
    drawdowns = query_artifact_value(value, {
        "mode": "series", "max_points": 20, "sample_by": "drawdown",
    })
    assert len(drawdowns["series"][0]["timestamps"]) <= 20
    assert -0.71 not in equities["series"][0]["drawdown"]
    assert -0.71 in drawdowns["series"][0]["drawdown"]
    with pytest.raises(ValueError, match="sampling field"):
        query_artifact_value(value, {"mode": "series", "sample_by": "unknown"})


def test_artifact_projection_rejects_same_size_result_replacement(tmp_path, monkeypatch):
    import os

    from server.manager.services import job_artifact_query as projections

    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path))
    path = tmp_path / "equity.json"
    original = b'{"series":[{"timestamps":[1],"values":[4]}]}'
    modified = original.replace(b"[4]", b"[8]")
    path.write_bytes(original)
    stamp = path.stat().st_mtime_ns
    metadata = {
        "name": "equity_curve_data", "state": "active", "content_type": "application/json",
        "relative_path": path.name, "size_bytes": len(original),
        "content_hash": hashlib.sha256(original).hexdigest(),
    }
    monkeypatch.setattr(projections.JobArtifactCatalog, "list", lambda *_args, **_kwargs: [metadata])
    query = projections.JobArtifactQueryService(object())
    args = dict(job_id="job", name="equity_curve_data", principal="alice", request={"mode": "series"})

    assert query.query(**args)["series"][0]["values"] == [4]
    path.write_bytes(modified)
    os.utime(path, ns=(stamp, stamp))
    with pytest.raises(RuntimeError, match="integrity check failed"):
        query.query(**args)
