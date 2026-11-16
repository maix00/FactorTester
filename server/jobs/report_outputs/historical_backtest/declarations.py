"""Read-only wire declarations for saved outputs of the retired backtest engine."""

from __future__ import annotations

from typing import Any


HISTORICAL_BACKTEST_OUTPUTS: dict[str, dict[str, Any]] = {
    "equity_curve": {
        "label": "净值曲线与回撤", "formats": ["svg", "json"],
        "presentation": "chart", "viewer": "equity_curve",
        "artifacts": ["equity_curve_report", "equity_curve_data", "equity_curve_receipt"],
        "canonical_artifact": "equity_curve_data",
        "rendition_artifacts": ["equity_curve_report"],
        "receipt_artifact": "equity_curve_receipt",
        "before_run": False, "after_run": False, "requires": ["result"],
        "analyses": ["backtest"],
        "result_surface": "time_series", "result_view": "equity",
        "supplemental_bundle": "time_series", "result_order": 10,
        "historical_only": True,
    },
    "returns_over_time": {
        "label": "收益率随时间变化", "formats": ["svg", "json"],
        "presentation": "chart", "viewer": "line_chart",
        "artifacts": ["returns_over_time_report", "returns_over_time_data", "returns_over_time_receipt"],
        "canonical_artifact": "returns_over_time_data",
        "rendition_artifacts": ["returns_over_time_report"],
        "receipt_artifact": "returns_over_time_receipt",
        "before_run": False, "after_run": False, "requires": ["result"],
        "analyses": ["backtest"],
        "result_surface": "time_series", "result_view": "returns",
        "supplemental_bundle": "time_series", "result_order": 20,
    },
    "metrics_over_time": {
        "label": "指标随时间变化", "formats": ["svg", "json"],
        "presentation": "chart", "viewer": "metrics_chart",
        "artifacts": ["metrics_over_time_report", "metrics_over_time_data", "metrics_over_time_receipt"],
        "canonical_artifact": "metrics_over_time_data",
        "rendition_artifacts": ["metrics_over_time_report"],
        "receipt_artifact": "metrics_over_time_receipt",
        "before_run": False, "after_run": False,
        "requires": ["result", "group_execution"], "analyses": ["backtest"],
        "result_retention_mode": "full",
        "result_surface": "time_series", "result_view": "metrics",
        "supplemental_bundle": "time_series", "result_order": 30,
    },
    "fee_detail": {
        "label": "手续费明细", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": ["fee_detail_csv", "fee_detail_data", "fee_detail_receipt"],
        "canonical_artifact": "fee_detail_data",
        "rendition_artifacts": ["fee_detail_csv"],
        "receipt_artifact": "fee_detail_receipt",
        "before_run": False, "after_run": False, "requires": ["order_audit"],
        "analyses": ["backtest"],
        "result_surface": "execution_account", "result_view": "fees",
        "supplemental_bundle": "execution_account", "result_order": 60,
    },
    "margin_detail": {
        "label": "保证金明细", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": ["margin_detail_csv", "margin_detail_data", "margin_detail_receipt"],
        "canonical_artifact": "margin_detail_data",
        "rendition_artifacts": ["margin_detail_csv"],
        "receipt_artifact": "margin_detail_receipt",
        "before_run": False, "after_run": False,
        "requires": ["result", "group_execution"], "analyses": ["backtest"],
        "result_retention_mode": "full",
        "result_surface": "execution_account", "result_view": "margin",
        "supplemental_bundle": "execution_account", "result_order": 50,
    },
    "ratio_detail": {
        "label": "收益、手续费、保证金占比", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": ["ratio_detail_csv", "ratio_detail_data", "ratio_detail_receipt"],
        "canonical_artifact": "ratio_detail_data",
        "rendition_artifacts": ["ratio_detail_csv"],
        "receipt_artifact": "ratio_detail_receipt",
        "before_run": False, "after_run": False,
        "requires": ["result", "group_execution", "order_audit"],
        "analyses": ["backtest"],
        "result_retention_mode": "full",
        "result_surface": "return_analysis", "result_view": "cost_ratios",
        "supplemental_bundle": "return_risk", "result_order": 10,
    },
    "group_research_detail": {
        "label": "分组研究详情", "formats": ["json"],
        "presentation": "detail", "viewer": "group_research_detail",
        # Keep the wire declaration for frozen historical Jobs.
        "artifacts": [],
        "before_run": False, "after_run": False, "historical_only": True,
        "requires": ["strategy_analysis_source"],
        "analyses": ["backtest"],
    },
}


def _table(
    label: str,
    name: str,
    *,
    requires: list[str],
    surface: str,
    view: str,
    bundle: str,
    order: int,
    retention: str = "summary",
    historical_only: bool = False,
) -> dict[str, Any]:
    return {
        "label": label,
        "formats": ["csv", "json"],
        "presentation": "table",
        "viewer": "data_table",
        "artifacts": [f"{name}_csv", f"{name}_data", f"{name}_receipt"],
        "canonical_artifact": f"{name}_data",
        "rendition_artifacts": [f"{name}_csv"],
        "receipt_artifact": f"{name}_receipt",
        "before_run": False,
        "historical_only": historical_only,
        "after_run": False,
        "requires": requires,
        "analyses": ["backtest"],
        "result_retention_mode": retention,
        "result_surface": surface,
        "result_view": view,
        "supplemental_bundle": bundle,
        "result_order": order,
    }


BACKTEST_TABLE_DEFINITIONS: dict[str, dict[str, Any]] = {
    "order_detail": _table(
        "订单明细", "order_detail", requires=["order_audit"],
        surface="execution_account", view="orders",
        bundle="execution_account", order=10, historical_only=True,
    ),
    "fill_detail": _table(
        "成交与结算明细", "fill_detail", requires=["order_audit"],
        surface="execution_account", view="fills",
        bundle="execution_account", order=20,
    ),
    "cash_detail": _table(
        "现金变化", "cash_detail", requires=["group_execution", "order_audit"],
        surface="execution_account", view="cash",
        bundle="execution_account", order=30, retention="full",
    ),
    "position_detail": _table(
        "持仓变化", "position_detail", requires=["group_execution"], retention="full",
        surface="execution_account", view="positions",
        bundle="execution_account", order=40,
    ),
    "exposure_detail": _table(
        "风险敞口与杠杆", "exposure_detail",
        requires=["group_execution"], retention="full",
        surface="time_series", view="exposure",
        bundle="time_series", order=60,
    ),
    "turnover_detail": _table(
        "换手率", "turnover_detail", requires=["group_execution"],
        surface="time_series", view="turnover",
        bundle="time_series", order=70, historical_only=True,
    ),
    "drawdown_detail": _table(
        "回撤区间", "drawdown_detail", requires=["result"],
        surface="return_analysis", view="drawdown_episodes",
        bundle="return_risk", order=20,
    ),
    "period_returns": _table(
        "周期收益", "period_returns", requires=["result"],
        surface="return_analysis", view="period_returns",
        bundle="return_risk", order=30,
    ),
}


BACKTEST_TABLE_DESCRIPTIONS = {
    artifact: description
    for name, definition in BACKTEST_TABLE_DEFINITIONS.items()
    for artifact, description in {
        f"{name}_csv": f"{definition['label']}（CSV）",
        f"{name}_data": f"{definition['label']}（JSON）",
        f"{name}_receipt": f"{definition['label']}生成说明（JSON）",
    }.items()
}
