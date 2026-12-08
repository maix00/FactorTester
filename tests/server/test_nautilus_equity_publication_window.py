"""Reporting may include the final publication tick, never a later source Bar."""
import pytest
from server.services.nautilus_bridge.reports import equity_snapshot_end_ns


def test_native_equity_keeps_original_bound_without_publication_attestation():
    assert equity_snapshot_end_ns({"performance_end_ns": 10}) == 10
    assert equity_snapshot_end_ns({}) == (1 << 64) - 1


def test_native_equity_includes_only_attested_single_nanosecond_publication():
    assert equity_snapshot_end_ns({"performance_end_ns": 10,
                                   "performance_publication_end_ns": 11}) == 11


@pytest.mark.parametrize("value", [9, 12, True, "11", (1 << 64)])
def test_native_equity_rejects_unbounded_or_invalid_publication_extension(value):
    with pytest.raises(ValueError, match="publication bound"):
        equity_snapshot_end_ns({"performance_end_ns": 10, "performance_publication_end_ns": value})
