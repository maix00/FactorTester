"""Compile the authoring backtest settings into a compact Nautilus contract.

The authoring registry contains many TradeResearch controls.  This module is
the explicit boundary between those controls and Nautilus execution: it only
copies settings with a verified semantic mapping and reports every setting
that still needs an adapter instead of passing legacy keys through.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from server.services.nautilus_bridge.config import (
    UnsupportedExecutionConfig,
    parse_frozen_signal_schedule,
)
from server.services.nautilus_bridge.source_registry import (
    AdapterContract,
    NautilusSourceRegistry,
    UnsupportedNautilusSource,
    from_server_sources,
)
from server.services.nautilus_bridge.version import (
    NAUTILUS_BRIDGE_CONTRACT_VERSION,
    NAUTILUS_VERSION,
)


def freeze_execution_contract(
    settings: dict[str, Any], *, product_scope_refs: list[str],
    native_venue_plan: dict[str, Any], instrument_execution_policy: dict[str, Any],
    data_requirements: list[dict[str, Any]] | None = None,
    report_requested: bool | None = None,
) -> dict[str, Any]:
    """Freeze the exact subset currently expressible by the Nautilus adapter.

    Returned values are canonical Nautilus bridge keys.  ``blockers`` is
    persisted with the RunSpec for review but is never accepted as an
    executable contract by the runner.
    """
    contract: dict[str, Any] = {
        "contract_version": NAUTILUS_BRIDGE_CONTRACT_VERSION,
        "native_configuration_version": NAUTILUS_VERSION,
        "settings": {
            "product_scope_refs": list(product_scope_refs),
            "venues": [dict(item) for item in native_venue_plan["venues"]],
            "strategy_venue_bindings": native_venue_plan["strategy_bindings"],
            "account_model": native_venue_plan["account_model"],
            "execution_model": native_venue_plan["execution_model"],
            "shared_market_data": native_venue_plan["shared_market_data"],
            "initial_capital_major": str(_positive_decimal(settings.get("initial_capital_major")) or ""),
            "base_currency": str(settings.get("base_currency") or "").strip().upper(),
            "instrument_execution_policy": instrument_execution_policy,
        },
        "fields": [],
        "blockers": [],
    }
    target = contract["settings"]
    fields: list[dict[str, Any]] = contract["fields"]
    blockers: list[dict[str, str]] = contract["blockers"]

    def mapped(path: str, note: str = "") -> None:
        fields.append({"path": path, "status": "mapped", **({"note": note} if note else {})})

    def blocked(path: str, reason: str) -> None:
        fields.append({"path": path, "status": "unsupported", "reason": reason})
        blockers.append({"path": path, "reason": reason})

    from .factor_execution import freeze_factor_execution_mode
    try:
        target["factor_mode"] = freeze_factor_execution_mode(
            settings.get("factor_mode"),
        )
        mapped(
            "factor_mode",
            "预计算或事件增量计算由回测 RunSpec 冻结；复权策略随因子算子冻结",
        )
    except ValueError as error:
        target["factor_mode"] = "precomputed"
        blocked("factor_mode", str(error))

    try:
        signal_schedule = _freeze_signal_schedule(settings)
    except ValueError as error:
        blocked("signal_schedule", str(error))
    else:
        if signal_schedule is not None:
            target["signal_schedule"] = signal_schedule
            daily_schedule = (
                signal_schedule["daily_basepoint"] is not None
                or _is_daily_signal_frequency(signal_schedule["frequency"])
            )
            for key in (
                "signal_freq", "basepoint", "daily_basepoint",
                "calendar_frequency", "end_session_skip", "end_session_gap",
            ):
                if key in settings:
                    not_applicable = (
                        key == "end_session_gap"
                        and not signal_schedule["end_session_skip"]
                    ) or (
                        key in {"end_session_skip", "end_session_gap"}
                        and daily_schedule
                    )
                    fields.append({
                        "path": key,
                        "status": "not_applicable" if not_applicable else "mapped",
                        "note": (
                            "日频信号每个冻结交易日独立取样，尾盘 gap 重置不适用"
                            if not_applicable and daily_schedule
                            else "信号事件与预计算/增量 FactorExpr 共用冻结交易日历"
                        ),
                    })

    from .warmup import freeze_warmup_settings,warmup_configuration_schema
    try:
        target['factor_warmup']=freeze_warmup_settings(settings.get('factor_warmup')).manifest()
        for descriptor in warmup_configuration_schema():
            fields.append({**descriptor,'value':target['factor_warmup'].get(descriptor['path'].split('.')[-1]),
                'status':'mapped','review_section':'data'})
    except ValueError as error:blocked('factor_warmup',str(error))

    target["venues"] = _resolve_venue_fee_models(
        target["venues"], settings, mapped=mapped, blocked=blocked,
    )
    settings["venues"] = target["venues"]

    source_adapter = None
    if data_requirements:
        from traderesearch_data.execution import requirement_from_dict
        from server.jobs.assurance import canonical_hash
        requirements = [requirement_from_dict(item) for item in data_requirements]
        semantics = {(item.bar_spec, item.price_basis, item.time_semantics) for item in requirements}
        if len(semantics) != 1:
            raise ValueError("one run requires a common Bar/time/price contract")
        target["data_requirement_ref"] = "data-requirements:" + canonical_hash(sorted(item.requirement_ref for item in requirements))
        target["source_version"] = None
        target["bar_end_timestamps"] = True
        contract["source_adapter"] = {"feed_kind": "bar", "bar_spec": requirements[0].bar_spec,
            "price_basis": requirements[0].price_basis, "bar_time_semantics": requirements[0].time_semantics}
        for key in ("data_source", "data_source_mode", "freq_fixed", "freq_mode"):
            mapped(key, "portable Bar requirement; provider selected in ExecutionPlan")
    else:
        source_adapter, source_reason = _source_adapter(settings)
        if source_adapter is None:
            blocked("data_source", source_reason)
        else:
            target["data_source_ref"] = source_adapter.member_key
            # Source data is not yet revisioned independently of the file store.
            # Keep that limitation explicit instead of fabricating a content version.
            target["source_version"] = None
            target["bar_end_timestamps"] = True
            fields.extend((
                {"path": "data_source", "status": "mapped"},
                {"path": "freq_fixed", "status": "mapped"},
            ))
            contract["source_adapter"] = {
                "adapter_id": source_adapter.adapter_id,
                "frequency": source_adapter.frequency,
                "feed_kind": "bar",
                "bar_time_semantics": source_adapter.bar_time_semantics,
                "clock_policy": source_adapter.clock_policy,
                "timezone": source_adapter.timezone,
                "supported_book_types": list(source_adapter.supported_book_types),
            }
            supported_book_types = set(source_adapter.supported_book_types)
            for venue in target["venues"]:
                native = venue.get("native_config") or {}
                book_type = str(native.get("book_type") or "")
                if book_type not in supported_book_types:
                    blocked(
                        f"venues.{venue.get('name', '')}.native_config.book_type",
                        f"数据源适配器 {source_adapter.adapter_id} 未声明支持 Nautilus BookType {book_type or '—'}；"
                        f"可用类型：{', '.join(sorted(supported_book_types)) or '无'}",
                    )

    report_enabled = settings.get("generate_backtest_report", False)
    if report_requested is None:
        if type(report_enabled) is bool:
            mapped("generate_backtest_report", "已冻结的旧版回测报告组合")
        else:
            blocked("generate_backtest_report", "生成回测报告必须是布尔值")
        report_analysis: dict[str, Any] = {"enabled": report_enabled is True}
    else:
        report_enabled = report_requested
        report_analysis = {"selection": "explicit"}
        if "generate_backtest_report" in settings:
            fields.append({"path": "generate_backtest_report", "status": "not_applicable"})
    contract["report_analysis"] = report_analysis

    window, window_reason = _utc_window(settings)
    if window is None:
        blocked("start_date/end_date", window_reason)
    else:
        target.update(window)
        mapped("start_date/end_date/timezone", "固定为带 UTC 偏移的回测边界")
        raw_split = settings.get("evaluation_split")
        if raw_split not in (None, "") and report_enabled is not True:
            fields.append({"path": "evaluation_split", "status": "not_applicable"})
        elif raw_split not in (None, ""):
            try:
                split = date.fromisoformat(str(raw_split))
                if split.isoformat() != str(raw_split):
                    raise ValueError
            except ValueError:
                blocked("evaluation_split", "样本切分必须是 YYYY-MM-DD 格式的 UTC 报表日期")
            else:
                start_day = datetime.fromisoformat(window["start_utc"]).date()
                end_day = datetime.fromisoformat(window["end_utc"]).date()
                if not start_day <= split < end_day:
                    blocked("evaluation_split", "样本切分日必须在回测窗口内，并早于结束 UTC 日")
                else:
                    report_analysis["evaluation_split_date"] = split.isoformat()
                    mapped("evaluation_split", "按 Nautilus 的 UTC 日收益切分；切分日计入样本内")

    basis = str(settings.get("execution_price_basis") or "open").strip().lower()
    if basis != "open":
        blocked("execution_price_basis", "当前 Nautilus 合同只支持下一 Bar 开盘价")
    else:
        target["execution_price_basis"] = "open"
        target["execution_timing"] = "next_bar_open"
        mapped("execution_price_basis", "订单在下一根 Bar 的开盘撮合腿提交")

    order_type = str(settings.get("order_type") or "market").strip().lower()
    if order_type != "market":
        blocked("order_type", "当前已验证的 RunSpec 路径只接受市价单")
    else:
        mapped("order_type")

    capacity_status, capacity_note = _legacy_capacity_disposition(settings)
    if capacity_status == "unsupported":
        blocked("matching_model/liquidity_mode", capacity_note)
    else:
        fields.append({
            "path": "matching_model/liquidity_mode", "status": capacity_status,
            "note": capacity_note,
        })

    # FeeModel is a Venue property in Nautilus. The RunSpec above freezes one
    # concrete model per Venue; the old global fee selector no longer chooses
    # the execution model.
    fields.append({
        "path": "fee_mode", "status": "not_applicable",
        "note": "费用模型已按 Nautilus Venue 固定在 venues[].native_config.fee_model",
    })

    slippage = str(settings.get("slippage_mode") or "none").strip().lower()
    if slippage == "none":
        fields.append({
            "path": "slippage_mode", "status": "not_applicable",
            "note": "滑点由每个 Venue 的 Nautilus FillModel 参数决定",
        })
    else:
        blocked(
            "slippage_mode",
            "固定基点滑点尚未接入 Nautilus FillModel，不能当作零滑点执行",
        )

    # These values affect account state or order lifecycle and must be consumed
    # by a tested Nautilus adapter before the job can be submitted.
    fields.extend((
        {"path": "venues", "status": "mapped",
         "note": "按 Nautilus SimulatedVenueConfig 冻结每个 Venue 的账户、成交模型、费用、延迟和撮合参数"},
        {"path": "strategy_venue_bindings", "status": "mapped",
         "note": "策略实例可绑定多个 Venue；同 Venue 策略共用账户和撮合状态"},
        {"path": "initial_capital_major/base_currency", "status": "mapped",
         "note": "所有 Venue 初始余额之和校验为 RunSpec 总资金"},
    ))
    _append_native_venue_fields(target["venues"], fields, blockers)
    _append_execution_policy_fields(target, fields, blockers)
    unsupported_fields = {
        "margin_mode": "保证金设置尚未按品种映射为 Nautilus Instrument/账户规则",
        "margin_call_mode": "强平策略尚未映射到 Nautilus 风控/订单生命周期",
        "rollover_policy": "换月规则尚未映射到具体合约和 Nautilus 订单操作",
    }
    for key, reason in unsupported_fields.items():
        if settings.get(key) not in (None, ""):
            blocked(key, reason)

    _complete_authoring_field_coverage(
        settings, fields, blockers,
        source_adapter_available=source_adapter is not None or bool(data_requirements),
    )

    return contract


def _resolve_venue_fee_models(
    venues: list[dict[str, Any]], settings: dict[str, Any], *, mapped, blocked,
) -> list[dict[str, Any]]:
    """Freeze one explicit Nautilus FeeModel per Venue.

    A legacy global fee choice is used only to fill venues whose editor model
    remains unset. Explicit Venue FeeModels always take precedence.
    """
    mode = str(settings.get("fee_mode") or "").strip().lower()
    normalized: list[dict[str, Any]] = []
    unresolved: list[str] = []
    for original in venues:
        venue = dict(original)
        native = dict(venue.get("native_config") or {})
        fee = dict(native.get("fee_model") or {"type": "unconfigured"})
        if fee.get("type") in {"unconfigured", "inherit"}:
            if mode == "zero":
                fee = {"type": "zero"}
            elif mode == "per_contract":
                try:
                    amount = Decimal(str(settings.get("fee_per_contract")))
                except (InvalidOperation, ValueError):
                    amount = Decimal("NaN")
                currency = str(settings.get("fee_currency") or venue.get("base_currency") or "").upper()
                if amount.is_finite() and amount >= 0 and currency:
                    fee = {"type": "per_contract", "commission": f"{amount} {currency}"}
            elif mode == "historical_schedule" and settings.get("fee_schedule_ref"):
                fee = {
                    "type": "historical_schedule",
                    "schedule_ref": str(settings["fee_schedule_ref"]),
                }
        if fee.get("type") in {"unconfigured", "inherit"}:
            unresolved.append(str(venue.get("name") or "(unknown)"))
        native["fee_model"] = fee
        venue["native_config"] = native
        normalized.append(venue)
    if unresolved:
        blocked(
            "venues.native_config.fee_model",
            "Nautilus 要求每个 Venue 明确指定 FeeModel；未配置：" + ", ".join(unresolved),
        )
    else:
        mapped(
            "venues.native_config.fee_model",
            "每个 Venue 均冻结为明确的 Nautilus FeeModel",
        )
    return normalized


def _append_native_venue_fields(
    venues: list[dict[str, Any]], fields: list[dict[str, Any]],
    blockers: list[dict[str, str]],
) -> None:
    """Expose the same native schema consumed by the Venue editor and freezer."""
    from server.services.nautilus_bridge.native_configuration import native_configuration_schema

    schema = native_configuration_schema()
    for venue in venues:
        name = str(venue["name"])
        venue_values = {**venue, "base_currency": venue["base_currency"]}
        identity = schema["venue_identity"]
        fields.append({
            "path": f"venues.{name}.{identity['path']}",
            "label": f"{name} · {identity['label']}",
            "value": name,
            "status": "nt_native",
            "section": identity["section"],
            "review_section": "account",
            "type": identity["type"],
        })
        for descriptor in schema["venue_fields"]:
            path = str(descriptor["path"])
            value: Any = venue_values
            for component in path.split("."):
                value = value.get(component) if isinstance(value, dict) else None
            row: dict[str, Any] = {
                "path": f"venues.{name}.{path}",
                "label": f"{name} · {descriptor['label']}",
                "value": value,
                "status": str(descriptor.get("status") or "nt_native"),
                "section": descriptor["section"],
                "review_section": "account",
                "type": descriptor["type"],
            }
            if descriptor.get("help"):
                row["note"] = str(descriptor["help"])
            fields.append(row)
        native = venue["native_config"]
        for descriptor in schema["fields"]:
            path = str(descriptor["path"])
            value: Any = native
            for component in path.split("."):
                value = value.get(component) if isinstance(value, dict) else None
            status = str(descriptor.get("status") or "nt_native")
            reason = None
            if path == "fee_model.type" and value in {"unconfigured", "inherit"}:
                status = "unsupported"
                reason = "Nautilus 要求为每个 Venue 配置明确的 FeeModel"
            row: dict[str, Any] = {
                "path": f"venues.{name}.native_config.{path}",
                "label": f"{name} · {descriptor['label']}",
                "value": value,
                "status": status,
                "section": descriptor["section"],
                "review_section": "account" if descriptor["section"] == "account" else "execution",
                "type": descriptor["type"],
            }
            if descriptor.get("implementation_note"):
                row["note"] = str(descriptor["implementation_note"])
            if reason:
                row["reason"] = reason
                blockers.append({"path": row["path"], "reason": reason})
            fields.append(row)


def _append_execution_policy_fields(
    settings: dict[str, Any], fields: list[dict[str, Any]],
    blockers: list[dict[str, str]],
) -> None:
    """Project native timing, cost-basis and settlement policy branches.

    The capability descriptors are shared with the frontend.  DMTM remains
    frozen in RunSpec for review, but cannot be submitted until the official
    settlement event adapter and account posting path are connected.
    """
    from server.services.nautilus_bridge.native_configuration import native_configuration_schema

    schema = native_configuration_schema()
    coverage = {
        item["parameter"]: item
        for item in schema["execution_policy_coverage"]
    }

    timing = coverage["execution_timing"]
    fields.append({
        "path": timing["runspec_path"],
        "label": "成交时点",
        "value": settings.get("execution_timing"),
        "status": timing["status"],
        "section": "execution",
        "review_section": "execution",
        "type": "enum",
        "note": timing["note"],
    })

    policy = settings.get("instrument_execution_policy") or {}
    daily = policy.get("daily_settlement") or {}
    enabled = (
        daily.get("default") == "eligible_products"
        or any(value is True for value in (daily.get("scope_overrides") or {}).values())
        or any(value is True for value in (daily.get("instrument_overrides") or {}).values())
    )
    dmtm = coverage["daily_settlement"]
    dmtm_status = "unsupported" if enabled else "not_applicable"
    dmtm_note = dmtm["note"] if enabled else (
        "本次 RunSpec 已关闭 DMTM，不需要结算事件适配器。"
    )
    dmtm_row = {
        "path": dmtm["runspec_path"],
        "label": "逐日盯市（DMTM）",
        "value": daily,
        "status": dmtm_status,
        "section": "account",
        "review_section": "account",
        "type": "object",
        "note": dmtm_note,
    }
    fields.append(dmtm_row)
    if enabled:
        blockers.append({"path": dmtm["runspec_path"], "reason": dmtm_note})

    basis = policy.get("position_cost_basis") or {}
    for key in ("position_cost_basis", "position_cost_basis_by_instrument"):
        descriptor = coverage[key]
        fields.append({
            "path": descriptor["runspec_path"],
            "label": "持仓成本基准" if key == "position_cost_basis" else "持仓成本基准例外",
            "value": basis.get("default") if key == "position_cost_basis" else {
                "scope_overrides": basis.get("scope_overrides") or {},
                "instrument_overrides": basis.get("instrument_overrides") or {},
            },
            "status": descriptor["status"],
            "section": "account",
            "review_section": "account",
            "type": "enum" if key == "position_cost_basis" else "object",
            "note": descriptor["note"],
        })


def _positive_decimal(value: object) -> Decimal | None:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() and amount > 0 else None


def _complete_authoring_field_coverage(
    settings: dict[str, Any], fields: list[dict[str, Any]],
    blockers: list[dict[str, str]],
    *, source_adapter_available: bool,
) -> None:
    """Make every submitted editor field visible in the frozen contract.

    The editor serializes only visible fields.  Any field not already handled
    by a mapper must therefore either be an explicit no-op for this exact
    configuration or become a submission blocker.  This prevents a newly
    added setting from silently disappearing between the editor and Nautilus.
    """
    covered = {
        token
        for item in fields
        for token in str(item.get("path") or "").split("/")
    }
    contract_owned = {
        "product_scope_refs", "venues", "strategy_venue_bindings",
        "account_model", "execution_model", "shared_market_data",
        "factor_warmup", "instrument_execution_policy", "start_utc", "end_utc",
        "data_source_ref", "source_version", "bar_end_timestamps",
    }
    for key, value in settings.items():
        if key in covered or key in contract_owned:
            continue
        status, note_or_reason = _authoring_setting_disposition(
            key, value, settings,
            source_adapter_available=source_adapter_available,
        )
        if status == "unsupported":
            fields.append({
                "path": key, "status": status,
                "reason": note_or_reason,
            })
            blockers.append({"path": key, "reason": note_or_reason})
        else:
            fields.append({
                "path": key, "status": status,
                **({"note": note_or_reason} if note_or_reason else {}),
            })


def _integer_at_least(value: Any, minimum: int) -> bool:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return False
    return (
        number.is_finite()
        and number == number.to_integral_value()
        and number >= minimum
    )


def _authoring_setting_disposition(
    key: str, value: Any, settings: dict[str, Any], *,
    source_adapter_available: bool | None = None,
) -> tuple[str, str]:
    if key.endswith("_custom_product_fields") and not value:
        return "not_applicable", "未配置自定义产品字段"
    if key == "factor_role_bindings" and not value:
        return "not_applicable", "没有配置角色化因子绑定"
    if key == "factor_role_bindings":
        return "unsupported", (
            "顶层 factor_role_bindings 已退役；请在策略模板的 strategy binding.factor_roles 中配置"
        )
    if key == "data_source_mode":
        if value == "list" and len(settings.get("data_source") or []) == 1:
            return "mapped", "数据源已唯一解析为服务端登记的 Nautilus Bar 适配器"
        return "unsupported", "自动或多源回退尚未冻结为确定的数据输入"
    if key == "freq_mode":
        available = (
            source_adapter_available if source_adapter_available is not None
            else _source_adapter(settings)[0] is not None
        )
        if value == "fixed" and available:
            return "mapped", "频率已解析为来源注册表中已验证的 Bar 适配器"
        return "unsupported", "当前没有可用于该频率选择的已验证 Nautilus 数据适配器"
    if key == "freq_fixed":
        available = (
            source_adapter_available if source_adapter_available is not None
            else _source_adapter(settings)[0] is not None
        )
        if available:
            return "mapped", "已由来源注册表解析为 Nautilus Bar 适配器"
        return "unsupported", "当前来源没有该频率的已验证 Nautilus Bar 适配器"
    if key in {"start_time", "end_time", "time_precision"}:
        if settings.get("time_precision", "exact") == "exact":
            return "mapped", "已与日期和时区一并冻结为 UTC 边界"
        return "unsupported", "交易日边界尚未由产品交易日历解析"
    if key == "timezone":
        return "mapped", "已按 IANA 时区转换并冻结为 UTC 边界"
    if key == "data_source":
        return "mapped", "已解析为确定的数据源成员"
    if key == "nautilus_venue":
        if not value:
            return "not_applicable", "OHLC 分配参数现由各 Nautilus Venue 配置"
        configured = [
            item.get("native_config", {}) for item in settings.get("venues", [])
            if isinstance(item, dict)
        ]
        weights = value.get("bar_volume_weights_bps") if isinstance(value, dict) else None
        remainder = value.get("bar_volume_remainder_to", "close") if isinstance(value, dict) else "close"
        if configured and all(
            item.get("bar_volume_weights_bps") == weights
            and item.get("bar_volume_remainder_to") == remainder
            for item in configured
        ):
            return "mapped", "旧字段已折叠为每个 Nautilus Venue 的 BarVolumeAllocation"
        return "unsupported", "全局 OHLC 分配与每个 Venue 的原生 BarVolumeAllocation 冲突；请改用 Venue 设置"
    if key == "engine":
        if str(value or "").strip().lower() in {"native", "nautilus_trader"}:
            return "mapped", "执行内核由 execution.backend=nautilus_trader 冻结"
        return "unsupported", "旧回测引擎选择不能用于 NautilusTrader RunSpec"
    if key in {
        "engine_mode", "accounting_mode", "daily_mark_to_market_enabled",
        "cost_basis_method", "instrument_execution_policy_overrides",
    }:
        return "mapped", "已折叠为版本化的逐品种执行政策"
    if key == "product_path_selection":
        return "mapped", "已折叠为冻结的 product_scope_refs"
    if key == "evaluation_split":
        if value in (None, ""):
            return "not_applicable", "未设置样本切分"
        return "unsupported", "样本切分需要有效的 UTC 回测窗口"
    if key == "strategy_book_mode":
        if value in {"per_strategy_one_ledger", "per_account"}:
            return "unsupported", "TradeResearch 账户分账选项不对应 Nautilus 原生 Venue 账户；同 Venue 策略共用该场所账户"
        return "unsupported", "Nautilus 账户按 Venue 配置；不支持策略私有的独立现金账本"
    if key == "account_currency":
        currency = str(value or "").strip().upper()
        base_currency = str(settings.get("base_currency") or "").strip().upper()
        if currency and currency == base_currency:
            return "mapped", "与 Nautilus 账户 base_currency 相同"
        return "unsupported", "账户币种必须与冻结的 base_currency 一致；跨币种资金尚未接通"
    if key == "counterparty_profile":
        if value in (None, ""):
            return "not_applicable", "没有使用已退役的经纪商预设"
        return "unsupported", "经纪商预设入口已退役；费用与保证金规则必须显式冻结到 Venue 配置"
    if key == "bar_open_visibility_delay":
        if str(value or "").strip().lower() == "1us":
            return "mapped", "由 Nautilus 的下一 Bar 开盘撮合事件取代旧时间戳偏移"
        return "unsupported", "Nautilus 原生开盘事件不使用旧 bar-open 人工时间偏移"
    if key == "bar_end_visibility_delay":
        if str(value or "").strip().lower() in {"0ns", "0", "0s"}:
            return "mapped", "行情字段在已完成 Bar 事件发布时可用"
        return "unsupported", "非零 Bar 结束可见延迟尚未接入 FactorExpr 发布时钟"
    if key == "transaction_fee_source":
        if _has_explicit_venue_fee_models(settings):
            return "not_applicable", "每个 Venue 已固定 Nautilus FeeModel；旧费用来源字段不再生效"
        if settings.get("fee_mode") == "zero":
            return "not_applicable", "零手续费模式不读取费率来源"
        return "unsupported", "费用来源尚未冻结为逐品种、逐有效时刻的 Nautilus FeeModel 输入"
    if key == "fixed_fee_rate":
        if _has_explicit_venue_fee_models(settings) and _zero(value):
            return "not_applicable", "手续费已由每个 Venue 的 Nautilus FeeModel 决定"
        if settings.get("fee_mode") != "fixed" and _zero(value):
            return "not_applicable", "固定费率模式未启用"
        return "unsupported", "旧固定费率尚未映射到 Nautilus FeeModel"
    if key in {"fee_per_contract", "fee_currency", "fee_schedule_ref"}:
        if settings.get("fee_mode") in {"per_contract", "historical_schedule"}:
            return "mapped", "旧草稿值已折叠为每个 Venue 的明确 Nautilus FeeModel"
        if _has_explicit_venue_fee_models(settings):
            return "not_applicable", "费用已按 Venue 固定；全局旧费用字段不再生效"
        if value in (None, ""):
            return "not_applicable", "没有使用此旧费用字段"
        return "unsupported", "此旧费用字段没有与所选 Nautilus FeeModel 对应"
    if key == "fee_custom_product_fields":
        if not value:
            return "not_applicable", "未配置自定义费用字段"
        return "unsupported", "费用覆盖必须先冻结为逐品种历史费率时间轴"
    if key == "slippage_bps":
        if settings.get("slippage_mode") == "none" and _zero(value):
            return "not_applicable", "未启用基点滑点"
        return "unsupported", "固定基点滑点尚未映射到 Nautilus FillModel"
    if key == "slippage_mode":
        if str(value or "none").strip().lower() == "none":
            return "not_applicable", "滑点由每个 Venue 的 Nautilus FillModel 决定"
        return "unsupported", "旧滑点模式没有一一对应的 Nautilus FillModel 参数"
    if key == "matching_model":
        selected = str(value or "auto").strip().lower()
        if selected == "bar_volume_limited":
            return _legacy_capacity_disposition(settings)
        if selected in {"auto", "next_bar_full_fill"}:
            return "not_applicable", "撮合由 Venue 的 Nautilus BookType、FillModel 和 Bar 撮合参数决定"
        return "unsupported", "旧撮合模式没有与 Nautilus Venue 参数等价的映射"
    if key == "liquidity_mode":
        selected = str(value or "infinite").strip().lower()
        if selected == "volume_participation":
            return _legacy_capacity_disposition(settings)
        if selected == "infinite":
            if str(settings.get("matching_model") or "auto").strip().lower() == "bar_volume_limited":
                return _legacy_capacity_disposition(settings)
            return "not_applicable", "流动性限制由各 Venue 的 liquidity_consumption 与数据簿类型决定"
        return "unsupported", "旧流动性模式与 Nautilus 按 Bar 撮合腿或真实盘口消耗的语义不同"
    if key == "nt_capacity_policy":
        selected = str(value or "unconstrained").strip().lower()
        native = [item.get("native_config", {}) for item in settings.get("venues", []) if isinstance(item, dict)]
        if selected == "unconstrained":
            return "not_applicable", "容量策略已按 Venue 的 Nautilus 原生参数冻结"
        if selected == "bar_volume" and native and all(
            item.get("liquidity_consumption") is True
            and item.get("bar_execution") is True
            and item.get("book_type") == "L1_MBP" for item in native
        ):
            return "mapped", "旧草稿选项已折叠为每个 Venue 的 Bar-volume liquidity_consumption"
        if selected == "recorded_depth" and native and all(
            item.get("liquidity_consumption") is True
            and item.get("book_type") in {"L2_MBP", "L3_MBO"} for item in native
        ):
            return "mapped", "旧草稿选项已折叠为每个 Venue 的盘口流动性消耗"
        return "unsupported", "旧全局容量模式与按 Venue 冻结的 Nautilus 参数不一致"
    if key == "nt_price_protection_points":
        native = [item.get("native_config", {}) for item in settings.get("venues", []) if isinstance(item, dict)]
        if native and all(item.get("price_protection_points") == value for item in native):
            return "mapped", "已折叠为各 Venue 的 price_protection_points"
        if _zero(value):
            return "not_applicable", "未启用市价保护点数，使用各 Venue 的原生设置"
        return "unsupported", "全局保护点数与按 Venue 冻结的 Nautilus 参数不一致"
    if key == "participation_rate":
        if settings.get("liquidity_mode", "infinite") == "infinite":
            return "not_applicable", "不限制成交量时参与率不生效"
        status, note = _legacy_capacity_disposition(settings)
        if status == "mapped":
            return status, "参与率已冻结为每个 Nautilus Venue 的 VolumeParticipationFillModel"
        return "unsupported", note
    if key == "volume_execution_price_basis":
        if settings.get("liquidity_mode", "infinite") == "infinite":
            return "not_applicable", "没有启用旧成交量容量模型"
        return "unsupported", "旧成交量容量价格基准未映射到 Nautilus 撮合事件"
    if key == "custom_product_fields":
        rows = value if isinstance(value, list) else []
        unsupported = [
            row for row in rows if isinstance(row, dict)
            and row.get("field") not in {"DailyMarkToMarketEnabled", "CostBasisMethod"}
        ]
        if not unsupported:
            return "mapped", "DMTM 与持仓成本规则已折叠到逐品种政策"
        return "unsupported", "自定义产品字段必须先冻结为 Nautilus Instrument/历史规则事件"
    if key=='warmup_mode':
        native=(settings.get('factor_warmup') or {}).get('mode','auto')
        if str(value)=='auto' and native=='auto':return 'mapped','由alpha推导预热，冻结factor_warmup与正式交易起点'
        if str(value)=='none' and native=='disabled' and (settings.get('factor_warmup') or {}).get('diagnostic_only') is True:return 'mapped','仅诊断，禁止输出正式绩效'
        return 'unsupported','请配置factor_warmup；固定历史须显式冻结数据起点，不能猜交易日日历'
    if key=='warmup_window':
        if str(settings.get('warmup_mode') or 'auto')!='fixed':return 'not_applicable','自动模式使用alpha需求；旧固定窗口未启用'
        return 'unsupported','固定窗口改为factor_warmup的显式源数据起点'
    if key in {"signal_freq", "basepoint", "daily_basepoint",
               "calendar_frequency", "end_session_skip", "end_session_gap"}:
        try:
            schedule = _freeze_signal_schedule(settings)
        except ValueError as error:
            return "unsupported", str(error)
        if schedule is None:
            return "not_applicable", "没有冻结独立的策略信号事件节奏"
        daily_schedule = (
            schedule["daily_basepoint"] is not None
            or _is_daily_signal_frequency(schedule["frequency"])
        )
        if key in {"end_session_skip", "end_session_gap"} and daily_schedule:
            return "not_applicable", "日频信号每个冻结交易日独立取样，不使用尾盘 gap 重置"
        if key == "end_session_gap" and not schedule["end_session_skip"]:
            return "not_applicable", "仅在启用尾盘跳过时使用"
        return "mapped", "信号事件由 Alpha Rust FactorPlan 和冻结交易日历生成"
    strategy_parameter_defaults = {
        "split_count": 5,
        "group_index": 1,
        "screen_rule": "disabled",
        "screen_lower": 0,
        "screen_upper": 0,
        "allocation_policy": "equal_notional",
        "position_policy": "rebalance_to_target",
        "rebalance_trigger": "on_factor_signal",
        "sizing_transform": "proportional",
        "volatility_lookback": 20,
        "volatility_warmup": "equal_notional",
        "threshold_mode": "absolute",
        "entry_threshold": 1,
        "exit_threshold": 0,
        "quantile_entry": 0.8,
        "quantile_exit": 0.6,
        "side_mode": "long_short",
        "quantity_rounding_policy": "floor_to_lot",
    }
    if key in strategy_parameter_defaults:
        default = strategy_parameter_defaults[key]
        if value is None or (not isinstance(value, bool) and value == default):
            return "not_applicable", (
                "策略参数由对应策略模板的 strategy binding.parameters 冻结；"
                "RunSpec 顶层默认值不参与执行"
            )
        return "unsupported", (
            "顶层策略参数入口已退役；请在对应策略模板的 strategy binding.parameters 中配置"
        )
    if key in {"strategy_intent_mode", "term_carry_near_rank",
               "term_carry_far_rank", "term_carry_entry_threshold",
               "term_carry_exit_threshold", "term_carry_gross_weight",
               "category"}:
        return "unsupported", "该旧策略字段没有活动的 strategy-template 参数映射"
    if key in {"margin_mode", "fixed_margin_ratio", "collateral_fraction",
               "margin_call_mode", "liquidation_target_buffer",
               "margin_custom_product_fields", "target_margin_utilization",
               "max_margin_utilization", "margin_utilization_tolerance"}:
        return "unsupported", "Nautilus 账户/保证金/强平配置尚未由历史交易规则编译并接入撮合账户"
    if key in {"force_close_before_expiry", "rollover_policy",
               "rollover_before_expiry"}:
        return "unsupported", "换月需要数据源提供的冻结主力切换表和可交易合约映射"
    if key in {"historical_field_policy", "trading_rule_custom_product_fields"}:
        return "unsupported", "必须冻结有版本的交易所历史规则时间轴，不能按最新快照或旧配置推断"
    if key in {"use_minor_units", "use_int_position"}:
        return "unsupported", "下单数量尚未按 Nautilus Instrument 的 size_increment 和 lot 规则冻结"
    if key in {"cash_reserve_ratio", "cash_reserve_major", "currency_conversion_fee_rate",
               "ledger_session_policy"}:
        return "unsupported", "旧资金池/账本配置不能隐式改写 Nautilus 子账户资金语义"
    if key == "equity_compute_live":
        return "not_applicable", "权益曲线由 Nautilus 账户事件和原生报告提供"
    if value in (None, "", [], {}):
        return "not_applicable", "此字段未设置"
    return "unsupported", "该 RunSpec 设置没有已验证的 Nautilus 原生映射或 TradeResearch 适配器"


def _legacy_capacity_disposition(settings: dict[str, Any]) -> tuple[str, str]:
    """Verify that legacy capacity intent was folded into native Venue config."""
    liquidity = str(settings.get("liquidity_mode") or "infinite").strip().lower()
    matching = str(settings.get("matching_model") or "auto").strip().lower()
    capacity = str(settings.get("nt_capacity_policy") or "unconstrained").strip().lower()
    venues = settings.get("venues")

    if liquidity == "volume_participation":
        if matching != "auto" or capacity != "unconstrained":
            return "unsupported", "成交量参与率与所选撮合/容量策略冲突"
        rate = _participation_rate_value(settings.get("participation_rate", 0.1))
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
                or _participation_rate_value(fill.get("participation_rate")) != rate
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


def _participation_rate_value(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        rate = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not rate.is_finite() or rate <= 0 or rate > 1:
        return None
    return rate


def _freeze_signal_schedule(settings: dict[str, Any]) -> dict[str, Any] | None:
    """Freeze the legacy strategy clock into an explicit native schedule.

    Alpha's Rust Signal node owns the runtime event clock. The bridge only
    binds the authoring fields to the same Alpha signal-plan compiler used by
    FactorExpr nodes; it never samples Bars in Python.
    """
    raw = settings.get("signal_schedule")
    if raw is not None:
        if not isinstance(raw, dict):
            raise ValueError("signal_schedule must be an object")
        frequency = raw.get("frequency")
        basepoint = raw.get("basepoint", "last")
        daily_basepoint = raw.get("daily_basepoint")
        end_session_skip = raw.get("end_session_skip", False)
        end_session_gap = raw.get("end_session_gap", "3h")
        end_session_gap_ns = raw.get("end_session_gap_ns")
    else:
        calendar_frequency = settings.get("calendar_frequency")
        frequency = (
            calendar_frequency
            if calendar_frequency not in (None, "", "auto")
            else settings.get("signal_freq")
        )
        has_clock = any(
            key in settings
            for key in (
                "signal_freq", "basepoint", "daily_basepoint", "calendar_frequency",
                "end_session_skip", "end_session_gap",
            )
        )
        if not has_clock:
            return None
        frequency = frequency or "1d"
        basepoint = settings.get("basepoint", "last")
        daily_basepoint = settings.get("daily_basepoint")
        end_session_skip = settings.get("end_session_skip", False)
        end_session_gap = settings.get("end_session_gap", "3h")
        end_session_gap_ns = None

    frequency = str(frequency or "").strip()
    if not frequency:
        raise ValueError("signal frequency must be explicit")
    try:
        import pandas as pd

        parse_frequency = (
            frequency[:-1] + "D" if frequency.lower().endswith("d") else frequency
        )
        interval = pd.Timedelta(parse_frequency)
    except (TypeError, ValueError) as error:
        raise ValueError("signal frequency must be a positive fixed duration") from error
    if interval <= pd.Timedelta(0):
        raise ValueError("signal frequency must be a positive fixed duration")
    basepoint = str(basepoint or "last").strip().lower()
    if basepoint not in {"last", "first"}:
        raise ValueError("signal basepoint must be 'last' or 'first'")
    if end_session_skip in (False, None, "", 0):
        end_session_skip = False
    elif end_session_skip is not True:
        raise ValueError("end_session_skip must be a boolean")
    daily_frequency = interval % pd.Timedelta(days=1) == pd.Timedelta(0)
    if daily_frequency and end_session_skip:
        # A daily signal already resets on each authoritative trading-day
        # boundary; the intraday gap policy has no additional effect.
        end_session_skip = False
    if end_session_skip:
        if end_session_gap_ns is None:
            try:
                end_session_gap_ns = int(pd.Timedelta(end_session_gap).value)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError("end_session_gap must be a positive duration") from error
    else:
        end_session_gap_ns = None
    frozen = {
        "frequency": frequency,
        "basepoint": basepoint,
        "daily_basepoint": (
            str(daily_basepoint).strip()
            if daily_basepoint not in (None, "") else None
        ),
        "end_session_skip": end_session_skip,
        "scope_anchor": "end" if interval >= pd.Timedelta(days=1)
        and interval % pd.Timedelta(days=1) == pd.Timedelta(0) else "start",
    }
    if end_session_skip:
        frozen["end_session_gap_ns"] = end_session_gap_ns
    parsed = parse_frozen_signal_schedule(frozen)
    if parsed is None:
        return None
    return parsed.manifest()


def _is_daily_signal_frequency(frequency: object) -> bool:
    import pandas as pd

    try:
        value = str(frequency or "").strip()
        value = value[:-1] + "D" if value.lower().endswith("d") else value
        interval = pd.Timedelta(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return (
        not pd.isna(interval)
        and interval > pd.Timedelta(0)
        and interval % pd.Timedelta(days=1) == pd.Timedelta(0)
    )


def _zero(value: object) -> bool:
    try:
        return Decimal(str(value)) == 0
    except (InvalidOperation, ValueError):
        return False


def _has_explicit_venue_fee_models(settings: dict[str, Any]) -> bool:
    venues = settings.get("venues")
    if not isinstance(venues, list) or not venues:
        return False
    return all(
        isinstance(item, dict)
        and item.get("native_config", {}).get("fee_model", {}).get("type")
        not in {None, "unconfigured", "inherit"}
        for item in venues
    )


def _source_adapter(
    settings: dict[str, Any], *, registry: NautilusSourceRegistry | None = None,
) -> tuple[AdapterContract | None, str]:
    mode = str(settings.get("data_source_mode") or "auto").strip().lower()
    frequency_mode = str(settings.get("freq_mode") or "auto").strip().lower()
    frequency = str(settings.get("freq_fixed") or "").strip().upper()
    sources = settings.get("data_source")
    if mode != "list" or not isinstance(sources, list) or len(sources) != 1:
        return None, "请明确选择单一数据源；自动/多源回退尚未冻结为确定的 Nautilus 输入"
    if frequency_mode != "fixed":
        return None, "Nautilus RunSpec 要求明确固定数据频率"
    selected = str(sources[0] or "").strip()
    try:
        source_registry = registry or from_server_sources()
        return source_registry.adapter_for(
            source_key=selected, frequency=frequency,
            instrument_scope="physical_contract",
        ), ""
    except UnsupportedNautilusSource as exc:
        return None, str(exc)


def _utc_window(settings: dict[str, Any]) -> tuple[dict[str, str] | None, str]:
    start_date = str(settings.get("start_date") or "").strip()
    end_date = str(settings.get("end_date") or "").strip()
    precision = str(settings.get("time_precision") or "exact").strip().lower()
    zone_name = str(settings.get("timezone") or "UTC").strip()
    if not start_date or not end_date:
        return None, "RunSpec 必须包含开始和结束日期"
    if precision != "exact":
        return None, "当前合同要求明确时刻；交易日边界需由交易日历适配器解析"
    try:
        zone = ZoneInfo(zone_name)
        start_day = date.fromisoformat(start_date)
        end_day = date.fromisoformat(end_date)
        start_clock = time.fromisoformat(str(settings.get("start_time") or "00:00"))
        end_clock = time.fromisoformat(str(settings.get("end_time") or "23:59"))
    except (ValueError, ZoneInfoNotFoundError):
        return None, "日期、时刻或时区无效，无法生成确定的 UTC 回测窗口"

    def localize(day: date, clock: time) -> datetime:
        local = datetime.combine(day, clock).replace(tzinfo=zone)
        roundtrip = local.astimezone(timezone.utc).astimezone(zone)
        if roundtrip.replace(tzinfo=None) != local.replace(tzinfo=None):
            raise ValueError("nonexistent local time")
        return local.astimezone(timezone.utc)

    try:
        start = localize(start_day, start_clock)
        end = localize(end_day, end_clock)
    except ValueError:
        return None, "时区在指定边界存在无效的本地时间"
    if start >= end:
        return None, "结束时间必须晚于开始时间"
    return {"start_utc": start.isoformat(), "end_utc": end.isoformat()}, ""


__all__ = ["freeze_execution_contract"]
