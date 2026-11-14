from __future__ import annotations

import subprocess
import sys
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_factor_runtime_imports_do_not_load_legacy_expression_reexport():
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "import importlib.util; "
                "import tools.factors; "
                "from tools.factors.adapters.alpha.execution import batch; "
                "from tools.factors.factor_param_resolution import "
                "coerce_factor_param_expr; "
                "from tools.parameters.Parameter import FactorParam; "
                "assert callable(batch.evaluate_factors); "
                "assert callable(coerce_factor_param_expr); "
                "assert importlib.util.find_spec('tools.factors.FactorExpr') is None; "
                "assert importlib.util.find_spec('tools.factors.evaluation.batch') is None; "
                "assert 'tools.factors.FactorExpr' not in sys.modules"
            ),
        ],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr


def test_alpha_plan_lowering_lives_in_the_alpha_adapter_layer():
    import importlib.util

    try:
        old_path = importlib.util.find_spec(
            "tools.factors.evaluation.alpha_host_lowering"
        )
    except ModuleNotFoundError:
        old_path = None
    assert old_path is None
    assert importlib.util.find_spec(
        "tools.factors.adapters.alpha.planning.lowering"
    ) is not None


def test_alpha_plan_spec_lives_in_the_alpha_adapter_layer():
    import importlib.util

    try:
        old_path = importlib.util.find_spec(
            "tools.factors.evaluation.alpha_plan_spec"
        )
    except ModuleNotFoundError:
        old_path = None
    assert old_path is None
    assert importlib.util.find_spec(
        "tools.factors.adapters.alpha.planning.spec"
    ) is not None


def test_alpha_execution_and_compilers_live_in_the_alpha_adapter_layer():
    import importlib.util

    retired = (
        "tools.factors.evaluation.alpha_batch_plan",
        "tools.factors.evaluation.alpha_incremental",
        "tools.factors.evaluation.incremental",
        "tools.factors.evaluation.batch",
    )
    for module in retired:
        try:
            module_spec = importlib.util.find_spec(module)
        except ModuleNotFoundError:
            module_spec = None
        assert module_spec is None

    assert importlib.util.find_spec(
        "tools.factors.adapters.alpha.planning.batch"
    ) is not None
    assert importlib.util.find_spec(
        "tools.factors.adapters.alpha.planning.incremental"
    ) is not None
    assert importlib.util.find_spec(
        "tools.factors.adapters.alpha.execution.incremental"
    ) is not None
    assert importlib.util.find_spec(
        "tools.factors.adapters.alpha.execution.compiler"
    ) is not None


def test_alpha_input_bindings_live_in_the_alpha_adapter_layer():
    import importlib.util

    retired = (
        "tools.factors.evaluation.alpha_context",
        "tools.factors.evaluation.column_inputs",
        "tools.factors.evaluation.term_curve",
    )
    for module in retired:
        try:
            module_spec = importlib.util.find_spec(module)
        except ModuleNotFoundError:
            module_spec = None
        assert module_spec is None

    for module in (
        "tools.factors.adapters.alpha.inputs.batch",
        "tools.factors.adapters.alpha.inputs.columns",
        "tools.factors.adapters.alpha.inputs.term_curve",
        "tools.factors.adapters.alpha.inputs.timeline",
    ):
        assert importlib.util.find_spec(module) is not None

    try:
        old_timeline = importlib.util.find_spec(
            "tools.factors.evaluation.timeline"
        )
    except ModuleNotFoundError:
        old_timeline = None
    assert old_timeline is None


def test_retired_evaluation_calendar_duplicate_is_absent():
    import importlib.util

    try:
        old_calendar = importlib.util.find_spec(
            "tools.factors.evaluation.calendar_window"
        )
    except ModuleNotFoundError:
        old_calendar = None
    assert old_calendar is None
