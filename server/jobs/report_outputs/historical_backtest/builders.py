"""Derive requested reports from retained historical result payloads."""

from ..models import GeneratedReport
from ..render import json_bytes
from ..series import metrics_rows
from ..series_plot import render_metrics_svg
from .dataset import ReportDataset


def build_historical_backtest_artifacts(result, source, names, done):
    from ..builders import series_reports, table_reports

    dataset = ReportDataset(result, source)
    series = dataset.series if set(names) & {"equity_curve", "returns_over_time", "metrics_over_time"} else []
    output = []
    if "equity_curve" in names and series:
        output.extend(series_reports("equity_curve", series, "净值曲线与回撤"))
    if "equity_curve" in names:
        done("equity_curve")
    if "returns_over_time" in names and series:
        output.extend(series_reports("returns_over_time", dataset.returns, "收益率随时间变化"))
    if "returns_over_time" in names:
        done("returns_over_time")
    if "metrics_over_time" in names and series:
        output.extend(metrics_reports(series))
    if "metrics_over_time" in names:
        done("metrics_over_time")
    if "fee_detail" in names:
        output.extend(table_reports("fee_detail", dataset.fees))
        done("fee_detail")
    if "margin_detail" in names:
        output.extend(table_reports("margin_detail", dataset.margins))
        done("margin_detail")
    if "ratio_detail" in names:
        output.extend(table_reports("ratio_detail", dataset.ratios))
        done("ratio_detail")
    table_datasets = {
        "order_detail": lambda: dataset.orders,
        "fill_detail": lambda: dataset.fills,
        "cash_detail": lambda: dataset.cash,
        "position_detail": lambda: dataset.positions,
        "exposure_detail": lambda: dataset.exposures,
        "turnover_detail": lambda: dataset.turnover,
        "drawdown_detail": lambda: dataset.drawdowns,
        "period_returns": lambda: dataset.period_returns,
    }
    for name, load_rows in table_datasets.items():
        if name in names:
            output.extend(table_reports(name, load_rows()))
            done(name)
    return output


def metrics_reports(series):
    from ..builders import _display_series

    rows = metrics_rows(series)
    receipt = {"schema_version": 1, "artifact_kind": "metrics_over_time", "row_count": len(rows),
               "metrics": ["annual_return", "sharpe_ratio", "max_drawdown",
                            "drawdown", "rolling_volatility_60"]}
    metric_series = []
    metric_labels = {
        "annual_return": "年化收益率",
        "sharpe_ratio": "Sharpe ratio",
        "max_drawdown": "历史最大回撤",
        "drawdown": "当前回撤",
        "rolling_volatility_60": "滚动波动率（60期）",
    }
    for metric, label in metric_labels.items():
        for item in series:
            item_rows = [row for row in rows if row["series"] == item["label"]]
            metric_series.append({
                "metric": metric,
                "metric_label": label,
                "label": item["label"],
                "timestamps": item["timestamps"],
                "values": [row.get(metric) for row in item_rows],
            })
    return [
        GeneratedReport(
            "metrics_over_time_report",
            render_metrics_svg("指标随时间变化", _display_series(metric_series)),
            "svg", "image/svg+xml", receipt,
        ),
        GeneratedReport("metrics_over_time_data", json_bytes({"schema_version": 1, "rows": rows}), "json", "application/json", receipt),
    ]
