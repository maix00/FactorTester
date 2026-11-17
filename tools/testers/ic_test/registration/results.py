"""IC result tabs and persisted result projections."""

from __future__ import annotations

from tools.analytics.factor_analysis.ic_result_projection import (
    ic_result_projection_contracts,
)
from tools.testers.settings.contracts import (
    ResultProjectionDefinition,
    ResultTabDefinition,
)
from tools.testers.settings.registry import ApplicationSettings


def register_result_contracts(app: ApplicationSettings) -> None:
    _register_result_tabs(app)
    _register_result_projections(app)


def _register_result_tabs(app: ApplicationSettings) -> None:
    for tab in (
        ResultTabDefinition(
            "cross_sectional_rank_ic", "Cross-sectional Rank IC", "ic_method",
            10, default=True, requires={"ic_correlation": ("rank", "both")},
        ),
        ResultTabDefinition(
            "cross_sectional_pearson_ic", "Cross-sectional Pearson IC",
            "ic_method", 20,
            requires={"ic_correlation": ("pearson", "both")},
        ),
        ResultTabDefinition("ic_summary", "IC Summary", "ic_summary", 30),
        ResultTabDefinition("ic_decay", "IC Decay", "ic_delay", 40),
        ResultTabDefinition("rolling_ic", "Rolling IC", "ic_summary", 50),
        ResultTabDefinition(
            "quantile_portfolio_statistics", "Quantile Portfolio Statistics",
            "quantile_portfolio_statistics", 55,
        ),
    ):
        app.register_result_tab(tab)


def ic_result_projections() -> tuple[ResultProjectionDefinition, ...]:
    """Return the canonical IC result surface consumed by every client.

    A projection names only persisted canonical artifacts.  A tab is therefore
    unavailable when its source was not requested or the computation produced
    no rows; the frontend never has to invent an empty capability from a
    setting or an analysis-node name.
    """

    return tuple(
        ResultProjectionDefinition(**item)
        for item in ic_result_projection_contracts()
    )


def _register_result_projections(app: ApplicationSettings) -> None:
    for projection in ic_result_projections():
        app.register_result_projection(projection)
