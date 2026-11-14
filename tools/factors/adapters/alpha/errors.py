"""Errors raised while binding TradeResearch inputs to Alpha plans."""


class UnsupportedStreamingFactor(ValueError):
    """An expression cannot be represented by Alpha's incremental Rust plan."""
