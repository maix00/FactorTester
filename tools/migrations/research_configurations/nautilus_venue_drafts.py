"""Translate saved global draft options into per-Venue authoring fields."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any


def saved_bar_allocation(settings: Mapping[str, Any]) -> Mapping[str, Any] | None:
    options = settings.get("nautilus_venue")
    if options is not None and (
        not isinstance(options, Mapping)
        or set(options) - {"bar_volume_weights_bps", "bar_volume_remainder_to"}
    ):
        raise ValueError("nautilus_venue must contain only legacy OHLC allocation fields")
    return options


def migrate_venue_draft_config(
    native_config: object,
    settings: Mapping[str, Any],
    base_currency: str,
    bar_allocation: Mapping[str, Any] | None,
) -> object:
    """Adapt saved options before the native Venue schema validates them."""
    if native_config is None:
        native_config = {
            "price_protection_points": settings.get("nt_price_protection_points", 0),
        }
        if str(settings.get("nt_capacity_policy") or "") in {"bar_volume", "recorded_depth"}:
            native_config["liquidity_consumption"] = True
        if bar_allocation is not None:
            native_config.update({
                "bar_volume_weights_bps": bar_allocation.get("bar_volume_weights_bps"),
                "bar_volume_remainder_to": bar_allocation.get("bar_volume_remainder_to", "close"),
            })
    if not isinstance(native_config, Mapping):
        return native_config
    result = _map_legacy_capacity(native_config, settings)
    fee = result.get("fee_model", {"type": "unconfigured"})
    if (
        isinstance(fee, Mapping) and set(fee) == {"type"}
        and str(fee["type"]).strip().lower() in {"unconfigured", "inherit"}
        and (migrated_fee := _draft_fee_model(settings, base_currency)) is not None
    ):
        result["fee_model"] = migrated_fee
    return result


def _draft_fee_model(settings: Mapping[str, Any], base_currency: str) -> dict[str, str] | None:
    """Translate only supported saved global fees before validating the Venue."""
    mode = str(settings.get("fee_mode") or "").strip().lower()
    if mode == "zero":
        return {"type": "zero"}
    if mode == "per_contract":
        try:
            amount = Decimal(str(settings.get("fee_per_contract")))
        except (InvalidOperation, TypeError, ValueError):
            return None
        if amount.is_finite() and amount >= 0:
            currency = str(settings.get("fee_currency") or base_currency).strip().upper()
            return {"type": "per_contract", "commission": f"{amount} {currency}"}
    if mode == "historical_schedule" and settings.get("fee_schedule_ref"):
        return {"type": "historical_schedule", "schedule_ref": str(settings["fee_schedule_ref"])}
    return None


def _map_legacy_capacity(
    native_config: Mapping[str, Any], settings: Mapping[str, Any],
) -> dict[str, Any]:
    """Fold supported global draft capacity controls into native Venue fields.

    The mapper is intentionally conservative: incompatible combinations keep
    their native configuration unchanged so RunSpec can report a blocker
    instead of silently changing the selected execution policy.
    """
    result = dict(native_config)
    liquidity = str(settings.get("liquidity_mode") or "infinite").strip().lower()
    matching = str(settings.get("matching_model") or "auto").strip().lower()
    capacity = str(settings.get("nt_capacity_policy") or "unconstrained").strip().lower()
    fill_value = result.get("fill_model")
    fill = dict(fill_value) if isinstance(fill_value, Mapping) else {"type": "default"}
    fill_type = str(fill.get("type") or "default").strip().lower()

    if liquidity == "volume_participation":
        rate = _participation_rate(settings.get("participation_rate", 0.1))
        if (
            rate is None
            or matching != "auto"
            or capacity != "unconstrained"
            or result.get("liquidity_consumption") is True
            or (fill_value is not None and fill_type != "volume_participation")
        ):
            return result
        if fill_type == "volume_participation":
            current_rate = _participation_rate(fill.get("participation_rate", 0.1))
            if current_rate != rate:
                return result
        else:
            fill["type"] = "volume_participation"
            fill["participation_rate"] = str(rate)
            result["fill_model"] = fill
        return result

    if matching == "bar_volume_limited":
        if (
            liquidity != "infinite"
            or capacity not in {"unconstrained", "bar_volume"}
            or str(result.get("book_type") or "L1_MBP").upper() != "L1_MBP"
            or result.get("bar_execution", True) is not True
            or fill_type == "volume_participation"
            or result.get("liquidity_consumption") is False
        ):
            return result
        result["liquidity_consumption"] = True
    return result


def _participation_rate(value: object) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        rate = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not rate.is_finite() or rate <= 0 or rate > 1:
        return None
    return rate
