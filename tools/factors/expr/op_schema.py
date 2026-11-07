"""Operator names accepted by the legacy-to-Alpha plan adapter.

This module is schema only. Factor arithmetic and temporal kernels execute in
py-alpha-lib's Rust plan; keeping the wire vocabulary here does not provide a
Python evaluation path.
"""

POINTWISE_OPS = frozenset({
    "add", "sub", "mul", "div",
    "neg", "abs", "sign", "sqrt", "log", "tanh",
    "pow", "bimax", "bimin", "max", "min",
    "gt", "lt", "ge", "le", "eq", "ne",
    "and", "or", "not",
})
