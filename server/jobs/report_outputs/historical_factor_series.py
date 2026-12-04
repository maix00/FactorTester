"""Viewer declaration for the stored grouped factor-series output."""

HISTORICAL_FACTOR_OUTPUTS = {
    "factor_series": {
        # The rendered series is a real report figure: list it as a rendition so
        # the job's special section can mount it (a JSON-only output left the
        # auto-mounted section with nothing to show).
        "label": "因子序列", "formats": ["svg", "json"],
        "presentation": "chart", "viewer": "factor_series",
        "artifacts": [
            "factor_series_data", "factor_series_receipt",
            "factor_series_overview_full", "factor_series_overview_intraday",
            "factor_series_overview_hourly", "factor_series_summary_csv",
            "factor_series_summary_data",
        ],
        "canonical_artifact": "factor_series_data",
        "rendition_artifacts": [
            "factor_series_overview_full", "factor_series_overview_intraday",
            "factor_series_overview_hourly",
        ],
        "receipt_artifact": "factor_series_receipt",
        "before_run": False, "after_run": False, "requires": [],
        "analyses": ["factor_evaluation", "ic", "backtest"],
        "result_surface": "factor_series", "result_view": "factor_series",
        "result_order": 5,
    },
}
