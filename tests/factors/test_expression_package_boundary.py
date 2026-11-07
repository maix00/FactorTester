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
                "from tools.factors.evaluation import batch; "
                "from tools.factors.factor_param_resolution import "
                "coerce_factor_param_expr; "
                "from tools.parameters.Parameter import FactorParam; "
                "assert callable(batch.evaluate_factors); "
                "assert callable(coerce_factor_param_expr); "
                "assert importlib.util.find_spec('tools.factors.FactorExpr') is None; "
                "assert 'tools.factors.FactorExpr' not in sys.modules"
            ),
        ],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
