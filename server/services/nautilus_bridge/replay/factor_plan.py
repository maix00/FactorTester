"""Compatibility entry point for the Nautilus replay factor plan.

Alpha owns expression semantics and Rust plan serialization. The modules under
``factor_planning`` bind those plans to TradeResearch source and replay inputs.
"""

from .factor_planning.adjustments import (
    _required_adjustment_data_columns,
    _required_adjustment_input_plans,
    _required_adjustment_operators,
    _required_term_curve_columns,
)
from .factor_planning.compiler import (
    _append_signal_schedule_outputs,
    _compile_frozen_roots,
    _frozen_shared_plan,
    _source_frequency,
)
from .factor_planning.signal_inputs import (
    MAX_CONTINUOUS_FUTURE_PARAMS_BYTES,
    _native_signal_bar_inputs,
)

__all__ = [
    "MAX_CONTINUOUS_FUTURE_PARAMS_BYTES",
    "_append_signal_schedule_outputs",
    "_compile_frozen_roots",
    "_frozen_shared_plan",
    "_native_signal_bar_inputs",
    "_required_adjustment_data_columns",
    "_required_adjustment_input_plans",
    "_required_adjustment_operators",
    "_required_term_curve_columns",
    "_source_frequency",
]
