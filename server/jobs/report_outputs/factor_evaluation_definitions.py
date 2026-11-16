"""Output choices for factor evaluation, shared with the IC test."""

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
        # IC/backtest only retain these values when the primary run requests
        # them; the report supplemental builder cannot recreate tester state.
        "before_run": False, "after_run": False, "requires": [],
        "analyses": ["factor_evaluation", "ic"],
        "result_surface": "factor_series", "result_view": "factor_series",
        "result_order": 5,
    },
}


FACTOR_EVALUATION_OUTPUT_DEFINITIONS = {
    "factor_series_values": {
        "label": "因子序列数据", "label_en": "Factor series data",
        "formats": ["json"], "presentation": "download", "viewer": "download",
        "artifacts": ["factor_series_data", "factor_series_receipt"],
        "receipt_artifact": "factor_series_receipt",
    },
    "factor_series_overview": {
        "label": "因子序列概览图", "label_en": "Factor series charts",
        "formats": ["png"], "presentation": "chart", "viewer": "factor_series",
        "artifacts": [
            "factor_series_overview_full", "factor_series_overview_intraday",
            "factor_series_overview_hourly",
        ],
        "rendition_artifacts": [
            "factor_series_overview_full", "factor_series_overview_intraday",
            "factor_series_overview_hourly",
        ],
        "receipt_artifact": "factor_series_overview_receipt",
        "result_surface": "factor_series", "result_view": "factor_series",
        "result_order": 5,
    },
    "factor_series_summary": {
        "label": "因子序列统计摘要", "label_en": "Factor series summary",
        "formats": ["csv", "json"], "presentation": "table", "viewer": "data_table",
        "artifacts": ["factor_series_summary_csv", "factor_series_summary_data"],
        "canonical_artifact": "factor_series_summary_data",
        "rendition_artifacts": ["factor_series_summary_csv"],
        "receipt_artifact": "factor_series_summary_receipt",
    },
}
for definition in FACTOR_EVALUATION_OUTPUT_DEFINITIONS.values():
    definition.update(
        analyses=["factor_evaluation", "ic"], before_run=True, after_run=False, requires=[],
    )

FACTOR_SERIES_OUTPUTS = frozenset(
    FACTOR_EVALUATION_OUTPUT_DEFINITIONS.keys() | HISTORICAL_FACTOR_OUTPUTS.keys(),
)


def expand_saved_factor_series(requests):
    """Expand the old grouped choice when reopening a saved configuration."""
    return list(dict.fromkeys(
        choice
        for name in requests
        for choice in (FACTOR_EVALUATION_OUTPUT_DEFINITIONS if name == "factor_series" else (name,))
    ))
