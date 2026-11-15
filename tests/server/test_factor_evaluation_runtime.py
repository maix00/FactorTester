from types import SimpleNamespace

import pandas as pd

import server.services.page_runtime as page_runtime
from server.modules.shared.factor_evaluation_runtime import (
    create_evaluation_session_for_run,
    create_isolated_evaluation_session_for_run,
    require_run_window,
)
from server.modules.shared.submission_helpers import submission_to_dict
from tools.data.types import DataTime
from tools.factors.adapters.alpha.evaluation.session import FactorEvaluationSession
from tools.products.product_path_selection import ProductPathSelection
from tools.products.Product import Product


def _selection() -> ProductPathSelection:
    product = Product(name="SESSION.PRODUCT", point_value=1, currency="CNY")
    return ProductPathSelection(
        selection_id="selection:42",
        selected_paths=["products/SESSION.PRODUCT"],
        label="session",
        product_group="group",
        product_group_template_id="group-template",
        source_type="manual_selection",
        source_key="selection:42",
        _products=[product],
    )


def test_registered_evaluation_session_preserves_selection_and_run_window():
    selection = _selection()
    page_uuid = page_runtime.create_page_uuid()
    owner = SimpleNamespace(alias="alice")
    start = DataTime(pd.Timestamp("2026-01-05 09:00", tz="Asia/Shanghai"))
    end = DataTime(pd.Timestamp("2026-01-05 15:00", tz="Asia/Shanghai"))

    session = create_evaluation_session_for_run(
        selection, page_uuid=page_uuid, start_dt=start, end_dt=end, user=owner,
    )
    try:
        assert isinstance(session, FactorEvaluationSession)
        assert session.products == set(selection.products)
        assert session.selected_paths == selection.selected_paths
        assert session.product_selection is selection
        assert session.user is owner
        assert session.start_dt == start and session.end_dt == end
        assert page_runtime.find_page_object(
            page_runtime.FACTOR_EVALUATION_SESSION,
            selection.selection_id,
            page_uuid=page_uuid,
        ) is session
    finally:
        page_runtime.clear_page_objects(
            page_runtime.FACTOR_EVALUATION_SESSION, page_uuid=page_uuid,
        )
    assert session.products == set()


def test_isolated_evaluation_session_does_not_register_page_state():
    selection = _selection()
    start, end = require_run_window(
        "2026-01-05T09:00:00+08:00", "2026-01-05T15:00:00+08:00",
    )

    session = create_isolated_evaluation_session_for_run(
        selection, run_id="job-42", start_dt=start, end_dt=end,
    )

    assert isinstance(session, FactorEvaluationSession)
    assert session.alias == "run:job-42"
    assert session._page_uuid == ""
    assert session.products == set(selection.products)
    assert not page_runtime.iter_page_objects(
        page_runtime.FACTOR_EVALUATION_SESSION, page_uuid="isolated-unregistered",
    )


def test_run_window_requires_both_ordered_bounds():
    try:
        require_run_window("2026-01-06", "2026-01-05")
    except ValueError as exc:
        assert "start_date" in str(exc)
    else:
        raise AssertionError("a reversed evaluation window must be rejected")


def test_submission_payload_uses_evaluation_session_naming():
    session = create_isolated_evaluation_session_for_run(
        _selection(), run_id="42",
        start_dt="2026-01-05T09:00:00+08:00",
        end_dt="2026-01-05T15:00:00+08:00",
    )
    session.selected_paths.clear()
    payload = submission_to_dict(session)

    assert payload["evaluation_session_serial"] == "#42"
    assert "factor_tester_name" not in payload
    assert "factor_tester_serial" not in payload
