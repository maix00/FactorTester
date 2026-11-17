"""Output choices registered by the IC test."""

IC_FULL_RESULT = "ic_full_result"

IC_OUTPUT_DEFINITIONS = {
    IC_FULL_RESULT: {
        "label": "完整 IC 运行结果", "label_en": "Full IC run result",
        "formats": ["json"], "presentation": "download", "viewer": "download",
        "artifacts": ["result"], "result_retention_mode": "full",
        "before_run": True, "after_run": False, "requires": [],
    },
    "ic_series": {
        "label": "IC 序列", "label_en": "IC time series", "formats": ["svg", "json"],
        "presentation": "chart", "viewer": "line_chart",
        "artifacts": [
            "ic_series_report", "ic_series_data",
            "ic_series_receipt",
        ],
        "canonical_artifact": "ic_series_data",
        "rendition_artifacts": ["ic_series_report"],
        "receipt_artifact": "ic_series_receipt",
        "before_run": True, "after_run": True, "requires": ["result"],
    },
    "ic_statistics": {
        "label": "IC 统计表", "label_en": "IC statistics", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": [
            "ic_statistics_csv", "ic_statistics_data",
            "ic_statistics_receipt",
        ],
        "canonical_artifact": "ic_statistics_data",
        "rendition_artifacts": ["ic_statistics_csv"],
        "receipt_artifact": "ic_statistics_receipt",
        "before_run": True, "after_run": True, "requires": ["result"],
    },
    "ic_statistics_summary": {
        "label": "IC 统计摘要表", "label_en": "IC summary statistics", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": [
            "ic_statistics_summary_csv", "ic_statistics_summary_data",
            "ic_statistics_summary_receipt",
        ],
        "canonical_artifact": "ic_statistics_summary_data",
        "rendition_artifacts": ["ic_statistics_summary_csv"],
        "receipt_artifact": "ic_statistics_summary_receipt",
        "before_run": True, "after_run": True, "requires": ["result"],
    },
    "ic_rolling_stability": {
        "label": "滚动 IC 稳定性表", "label_en": "Rolling IC stability", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": [
            "ic_rolling_stability_csv", "ic_rolling_stability_data",
            "ic_rolling_stability_receipt",
        ],
        "canonical_artifact": "ic_rolling_stability_data",
        "rendition_artifacts": ["ic_rolling_stability_csv"],
        "receipt_artifact": "ic_rolling_stability_receipt",
        "before_run": True, "after_run": True, "requires": ["result"],
    },
    "ic_period_diagnostics": {
        "label": "IC 周期诊断表", "label_en": "IC period diagnostics", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": [
            "ic_period_diagnostics_csv", "ic_period_diagnostics_data",
            "ic_period_diagnostics_receipt",
        ],
        "canonical_artifact": "ic_period_diagnostics_data",
        "rendition_artifacts": ["ic_period_diagnostics_csv"],
        "receipt_artifact": "ic_period_diagnostics_receipt",
        "before_run": True, "after_run": True, "requires": ["result"],
    },
    "ic_quantile_portfolio_statistics": {
        "label": "IC 分组组合统计表", "label_en": "IC quantile portfolio statistics", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": [
            "ic_quantile_portfolio_statistics_csv", "ic_quantile_portfolio_statistics_data",
            "ic_quantile_portfolio_statistics_receipt",
        ],
        "canonical_artifact": "ic_quantile_portfolio_statistics_data",
        "rendition_artifacts": ["ic_quantile_portfolio_statistics_csv"],
        "receipt_artifact": "ic_quantile_portfolio_statistics_receipt",
        "before_run": True, "after_run": True, "requires": ["result"],
    },
    "ic_holding_half_life": {
        "label": "真实持有期 IC 半衰期图", "label_en": "IC half-life by holding period", "formats": ["svg", "json"],
        "presentation": "chart", "viewer": "line_chart",
        "artifacts": [
            "ic_holding_half_life_report", "ic_holding_half_life_data",
            "ic_holding_half_life_receipt",
        ],
        "canonical_artifact": "ic_holding_half_life_data",
        "rendition_artifacts": ["ic_holding_half_life_report"],
        "receipt_artifact": "ic_holding_half_life_receipt",
        "before_run": True, "after_run": True, "requires": ["result"],
    },
    "ic_resample_stability": {
        "label": "IC 重采样稳定性表", "label_en": "IC resampling stability", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": [
            "ic_resample_stability_csv", "ic_resample_stability_data",
            "ic_resample_stability_receipt",
        ],
        "canonical_artifact": "ic_resample_stability_data",
        "rendition_artifacts": ["ic_resample_stability_csv"],
        "receipt_artifact": "ic_resample_stability_receipt",
        "before_run": True, "after_run": True, "requires": ["result"],
    },
    "ic_autocorrelation": {
        "label": "IC 自相关表", "label_en": "IC autocorrelation", "formats": ["csv", "json"],
        "presentation": "table", "viewer": "data_table",
        "artifacts": [
            "ic_autocorrelation_csv", "ic_autocorrelation_data",
            "ic_autocorrelation_receipt",
        ],
        "canonical_artifact": "ic_autocorrelation_data",
        "rendition_artifacts": ["ic_autocorrelation_csv"],
        "receipt_artifact": "ic_autocorrelation_receipt",
        "before_run": True, "after_run": True, "requires": ["result"],
    },
}
