"""Create isolated Alpha evaluation sessions for frozen research Jobs."""

from __future__ import annotations

from typing import Any

from server.jobs.planning.run_window import require_run_window
from tools.products.product_path_selection import ProductPathSelection


def create_isolated_evaluation_session_for_run(
    selection: ProductPathSelection,
    *,
    run_id: str,
    start_dt: Any,
    end_dt: Any,
    user: Any | None = None,
):
    """Create a worker-local session without registering PageRuntime."""
    start_dt, end_dt = require_run_window(start_dt, end_dt)

    from tools.factors.adapters.alpha.evaluation.session import FactorEvaluationSession

    session = FactorEvaluationSession(
        products=selection.products,
        alias=f"run:{str(run_id)}",
        start_dt=start_dt,
        end_dt=end_dt,
        user=user,
    )
    session.selected_paths = list(selection.selected_paths)
    session.label = selection.label
    session.product_group = selection.product_group
    session.product_group_template_id = selection.product_group_template_id
    session.selection_source_type = selection.source_type
    session.selection_source_key = selection.source_key
    session.product_selection = selection
    return session
