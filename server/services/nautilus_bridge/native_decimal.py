"""Exact decimal bounds at the Nautilus Rust boundary."""

from decimal import Decimal


def is_native_nonnegative_decimal(value: Decimal) -> bool:
    if not value.is_finite() or value < 0:
        return False
    _, digits, exponent = value.as_tuple()
    if not -28 <= exponent <= 28 or len(digits) > 29:
        return False
    coefficient = int("".join(map(str, digits))) * 10**max(exponent, 0)
    return coefficient < 2**96
