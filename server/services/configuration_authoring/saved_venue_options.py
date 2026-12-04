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


def saved_capacity_disposition(settings: Mapping[str, Any]) -> tuple[str, str]:
    """Verify that legacy capacity intent was folded into native Venue config."""
    liquidity = str(settings.get("liquidity_mode") or "infinite").strip().lower()
    matching = str(settings.get("matching_model") or "auto").strip().lower()
    capacity = str(settings.get("nt_capacity_policy") or "unconstrained").strip().lower()
    venues = settings.get("venues")

    if liquidity == "volume_participation":
        if matching != "auto" or capacity != "unconstrained":
            return "unsupported", "成交量参与率与所选撮合/容量策略冲突"
        rate = _participation_rate(settings.get("participation_rate", 0.1))
        if rate is None:
            return "unsupported", "参与率必须在 (0, 1] 范围内"
        if not isinstance(venues, list) or not venues:
            return "unsupported", "成交量参与率未冻结到 Nautilus Venue"
        for venue in venues:
            if not isinstance(venue, dict):
                return "unsupported", "成交量参与率未冻结到 Nautilus Venue"
            native = venue.get("native_config")
            fill = native.get("fill_model") if isinstance(native, dict) else None
            if (
                not isinstance(native, dict)
                or not isinstance(fill, dict)
                or fill.get("type") != "volume_participation"
                or _participation_rate(fill.get("participation_rate")) != rate
                or native.get("liquidity_consumption") is True
                or str(native.get("book_type") or "").upper() != "L1_MBP"
                or native.get("bar_execution") is not True
            ):
                return "unsupported", "成交量参与率未以相同参数冻结到所有 L1 OHLC Venue"
        return "mapped", "整 Bar 参与率已映射到每个 Venue 的原生 VolumeParticipationFillModel"

    if matching == "bar_volume_limited":
        if liquidity != "infinite" or capacity not in {"unconstrained", "bar_volume"}:
            return "unsupported", "Bar 成交量撮合与所选流动性/容量策略冲突"
        if not isinstance(venues, list) or not venues:
            return "unsupported", "Bar 成交量消耗未冻结到 Nautilus Venue"
        for venue in venues:
            if not isinstance(venue, dict):
                return "unsupported", "Bar 成交量消耗未冻结到 Nautilus Venue"
            native = venue.get("native_config")
            fill = native.get("fill_model") if isinstance(native, dict) else None
            if (
                not isinstance(native, dict)
                or native.get("liquidity_consumption") is not True
                or str(native.get("book_type") or "").upper() != "L1_MBP"
                or native.get("bar_execution") is not True
                or (isinstance(fill, dict) and fill.get("type") == "volume_participation")
            ):
                return "unsupported", "Bar 成交量消耗未以兼容配置冻结到所有 L1 OHLC Venue"
        return "mapped", "Bar 成交量限制已映射到每个 Venue 的原生 liquidity_consumption"

    if liquidity != "infinite":
        return "unsupported", "旧流动性模式与 Nautilus Venue 配置不一致"
    if matching not in {"auto", "next_bar_full_fill"}:
        return "unsupported", "旧撮合模式没有与 Nautilus Venue 参数等价的映射"
    return "not_applicable", "撮合簿类型、FillModel 与流动性消耗已按 Nautilus Venue 配置"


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
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not rate.is_finite() or rate <= 0 or rate > 1:
        return None
    return rate
