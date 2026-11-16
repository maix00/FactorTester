import json
import queue

import pytest

from server.jobs.dispatch.artifact_sink import _WorkerSink


def test_report_generation_owns_the_terminal_progress_tail(tmp_path) -> None:
    output = queue.Queue()
    sink = _WorkerSink(
        "job-progress-tail",
        output,
        artifact_root=str(tmp_path),
        retention_mode="summary",
        output_requests=["ic_statistics"],
    )
    sink.emit_activity_manifest([
        {"key": "pre_replay", "label": "回放准备", "flows": []},
        {"key": "event_replay", "label": "事件回放", "flows": []},
        {"key": "post_replay", "label": "结果整理", "flows": []},
    ])
    sink.emit_signal_progress(
        completed=1, total=1, phase="done", percent=100.0,
    )
    sink.emit_result({"success": True, "factors": []})

    events = list(output.queue)
    manifest = next(
        item["data"]["phases"] for item in events
        if item.get("event") == "activity_manifest"
    )
    assert [item["key"] for item in manifest] == [
        "pre_replay", "event_replay", "post_replay",
    ]
    post_replay = manifest[-1]
    assert post_replay["weight"] == 20.0
    assert [item["flow_key"] for item in post_replay["flows"]][-2:] == [
        "build_requested_outputs", "publish_artifacts",
    ]
    engine_done = next(
        item["data"] for item in events
        if item.get("event") == "signal_progress"
    )
    assert engine_done["percent"] == 85.0
    assert engine_done["percent_scope"] == "global"
    stages = [
        item["data"]["phase"] for item in events
        if item.get("event") == "activity"
    ]
    assert stages[-2:] == ["post_replay", "post_replay"]
    output_flows = [
        item["data"]["flow_key"] for item in events
        if item.get("event") == "activity"
        and item["data"].get("flow_key") in {
            "build_requested_outputs", "publish_artifacts",
        }
    ]
    assert output_flows[0] == "build_requested_outputs"
    assert output_flows[-1] == "publish_artifacts"
    assert output_flows.count("publish_artifacts") == 1
    tail = [
        item["data"] for item in events
        if item.get("event") == "progress"
        and item["data"].get("phase") == "post_replay"
    ]
    assert all(item["percent_scope"] == "global" for item in tail)
    assert [item["percent"] for item in tail] == sorted(
        item["percent"] for item in tail
    )
    assert tail[-1]["percent"] == 100.0
    assert tail[-1]["completed"] == tail[-1]["total"]
    assert events[-1]["event"] == "result"


def test_summary_retention_generates_requested_ic_artifacts(tmp_path) -> None:
    output = queue.Queue()
    sink = _WorkerSink(
        "job-ic",
        output,
        artifact_root=str(tmp_path),
        retention_mode="summary",
        output_requests=["ic_series", "ic_statistics", "ic_holding_half_life"],
    )

    sink.emit_result({
        "success": True,
        "factors": [{
            "factor_alias": "MmRateOfChg|P:CA|N:20d|$F:1d",
            "ic_method": "rank",
            "primary_forward_return_horizon": "DAY1",
            "ic_series_by_forward_horizon": [{
                "horizon": "DAY1",
                "entry_delay_bars": 0,
                "dates": ["2024-01-02", "2024-01-03"],
                "values": [0.2, 0.4],
            }],
            "ic_stats_by_forward_horizon": {
                "DAY1": {"0": {"mean": 0.3, "std": 0.1, "IR": 3.0}},
                "DAY2": {"0": {"mean": 0.2, "std": 0.1, "IR": 2.0}},
                "DAY3": {"0": {"mean": 0.1, "std": 0.1, "IR": 1.0}},
            },
        }],
    })

    names = {
        item["data"]["name"]
        for item in list(output.queue)
        if item.get("event") == "artifact"
    }
    assert {
        "ic_series_report", "ic_series_data",
        "ic_statistics_csv", "ic_statistics_data",
        "ic_holding_half_life_report", "ic_holding_half_life_data",
    } <= names


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        ([], set()),
        (["factor_series_summary"], {
            "factor_series_summary_csv", "factor_series_summary_data", "factor_series_summary_receipt",
        }),
        (["factor_series_values"], {"factor_series_data", "factor_series_receipt"}),
    ],
)
def test_optional_series_are_published_only_as_selected_artifacts(tmp_path, requested, expected):
    output = queue.Queue()
    sink = _WorkerSink(
        "job-factor", output, artifact_root=str(tmp_path),
        retention_mode="full", output_requests=requested,
    )
    sink.emit_result({
        "success": True,
        "factor_series": {"series": [{"product": "T", "dates": ["2024-01-02"], "values": [42]}]},
    })
    assert {item["data"]["name"] for item in output.queue if item["event"] == "artifact"} == {
        "result", *expected,
    }
    result = json.loads((tmp_path / "job-factor" / "result.json").read_bytes())
    assert result == {"success": True}
    assert output.queue[-1]["data"] == result


@pytest.mark.parametrize(
    ("requests", "expected"),
    [
        ([], set()),
        (["ic_full_result"], {"result"}),
        (["ic_statistics"], {"ic_statistics_csv", "ic_statistics_data", "ic_statistics_receipt"}),
        (["ic_full_result", "ic_statistics"], {
            "result", "ic_statistics_csv", "ic_statistics_data", "ic_statistics_receipt",
        }),
    ],
)
def test_full_ic_result_is_independent_of_derived_reports(tmp_path, requests, expected):
    output = queue.Queue()
    sink = _WorkerSink(
        "job-ic", output, artifact_root=str(tmp_path), output_requests=requests,
    )
    sink.emit_result({"success": True, "factors": []})

    assert {event["data"]["name"] for event in output.queue if event["event"] == "artifact"} == expected
    assert output.queue[-1]["event"] == "result"
