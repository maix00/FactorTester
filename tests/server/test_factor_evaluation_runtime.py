from types import SimpleNamespace

import server.services.page_runtime as page_runtime
from server.modules.shared.factor_evaluation_runtime import (
    create_isolated_evaluation_session_for_run,
    require_run_window,
)
from server.modules.shared.submission_helpers import submission_to_dict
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


def test_isolated_evaluation_session_preserves_scope_without_registering_page_state(monkeypatch):
    selection = _selection()
    owner = SimpleNamespace(alias="alice")
    start, end = require_run_window(
        "2026-01-05T09:00:00+08:00", "2026-01-05T15:00:00+08:00",
    )

    def reject_registration(*_args, **_kwargs):
        raise AssertionError("frozen Job evaluation must not register a page object")

    monkeypatch.setattr(page_runtime, "register_page_object", reject_registration)
    session = create_isolated_evaluation_session_for_run(
        selection, run_id="job-42", start_dt=start, end_dt=end, user=owner,
    )

    assert isinstance(session, FactorEvaluationSession)
    assert session.alias == "alice:run:job-42"
    assert session._page_uuid == ""
    assert session.user is owner
    assert session.products == set(selection.products)
    assert session.selected_paths == selection.selected_paths
    assert session.product_selection is selection
    assert session.start_dt == start and session.end_dt == end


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
