"""Project an explicit frozen notional margin schedule into native Instrument events."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True, slots=True)
class NotionalMarginAt:
    effective_ns: int
    initial: Decimal
    maintenance: Decimal

    def __post_init__(self):
        if type(self.effective_ns) is not int or not 0 < self.effective_ns < 2**64:
            raise ValueError("margin schedule requires an effective nanosecond timestamp")
        if any(not isinstance(ratio, Decimal) or not ratio.is_finite() or ratio < 0
               for ratio in (self.initial, self.maintenance)):
            raise ValueError("margin schedule requires nonnegative exact notional ratios")


def margin_instrument_updates(instrument, changes: Iterable[NotionalMarginAt]):
    """Build sparse FuturesContract updates without changing contract identity."""
    from nautilus_trader.model import FuturesContract

    if not isinstance(instrument, FuturesContract):
        raise TypeError("notional margin replay requires a native FuturesContract")
    baseline = instrument.to_dict()
    previous_ns = 0
    for rule in changes:
        if rule.effective_ns <= previous_ns:
            raise ValueError("margin changes must be strictly time ordered per physical contract")
        if not baseline["activation_ns"] <= rule.effective_ns <= baseline["expiration_ns"]:
            raise ValueError("margin change falls outside the physical contract lifetime")
        previous_ns = rule.effective_ns
        yield FuturesContract.from_dict({
            **baseline,
            "margin_init": str(rule.initial), "margin_maint": str(rule.maintenance),
            "ts_event": rule.effective_ns, "ts_init": rule.effective_ns,
        })


def stage_margin_update_catalog(instrument, changes: Iterable[NotionalMarginAt], folder: Path):
    """Write a small native definition-event catalog for one physical instrument."""
    from nautilus_trader.persistence import ParquetDataCatalog

    updates = list(margin_instrument_updates(instrument, changes))
    if not updates:
        raise ValueError("margin schedule has no updates")
    folder.mkdir(parents=True, exist_ok=False)
    return ParquetDataCatalog(str(folder)).write_instruments(updates)
