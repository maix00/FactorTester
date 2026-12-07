"""Excel-only IC panel extraction; no alternate production IC executor."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import pandas as pd

from tools.factors import Factor
from tools.analytics.factor_analysis.ic import (
    build_ic_factor, collect_ic_result, discard_ic_factor,
    ic_evaluation_end_dt, _temporal_support_for_ic_params,
)
from tools.analytics.factor_analysis.ic_diagnostics import expected_sign_for_factor
from tools.factors.adapters.alpha.execution.batch import (
    prepare_evaluation_batch, evaluate_factors, release_evaluation_batch,
)


def capture_ic_audit_tables(
    session: Any,
    params: Dict[str, Any],
    factor_list: List[Factor],
) -> Tuple[List[Factor], pd.Series, pd.Series, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Extract Excel audit panels using the current Alpha batch execution boundary."""
    ic_factor, source_freq = build_ic_factor(params, factor_list)
    temporal_support = _temporal_support_for_ic_params(params, factor_list)
    expected_sign, expected_sign_source = expected_sign_for_factor(factor_list[0]) if factor_list else (None, None)
    prepared = None
    try:
        evaluation_end_dt = ic_evaluation_end_dt(session, temporal_support)
        evaluate_kwargs: Dict[str, Any] = {
            "freq": source_freq,
            "start_dt": session.start_dt,
            "end_dt": evaluation_end_dt,
        }
        warmup_seconds = (
            temporal_support.factor_input_support_seconds
            if temporal_support is not None else None
        )
        # A known zero-support leaf does not need an explicit zero expansion;
        # omitting it preserves the narrow evaluator contract used by tests and
        # lightweight callers.  Positive support is always passed through.
        if warmup_seconds is not None and warmup_seconds > 0:
            evaluate_kwargs["warmup_window"] = pd.Timedelta(seconds=warmup_seconds)
        prepared = prepare_evaluation_batch(
            [ic_factor], products=session.products, **evaluate_kwargs,
        )
        evaluate_factors(
            [ic_factor], products=session.products, prepared=prepared,
            intermediates=("FE", "RE"), **evaluate_kwargs,
        )
        return collect_ic_result(
            session,
            ic_factor,
            factor_list,
            temporal_support=temporal_support,
            expected_sign=expected_sign,
            expected_sign_source=expected_sign_source,
        )
    finally:
        try:
            discard_ic_factor(session, ic_factor)
        finally:
            if prepared is not None:
                release_evaluation_batch(prepared)

