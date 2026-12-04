"""Data-node HTTP surface: enrolled Managers request bounded local chart data.

This is not a Manager. It exposes only one authenticated
market read backed by the node-owned provider; no Job DB or generic proxy.
"""
from __future__ import annotations
import importlib
import json
from http.server import BaseHTTPRequestHandler
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from urllib.parse import urlparse, parse_qs

from server.identity.service_access import authenticate_service
from server.jobs.dispatch.node_settlement import SETTLEMENT_PLAN_BYTES, SETTLEMENT_PLAN_PATH
from server.manager.http.federation.node_control import NodeControlRoutesMixin
from server.manager.http.responses import json_response
from traderesearch_data.execution import offer_from_dict


class NodeMarketHandler(NodeControlRoutesMixin, BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        self.send_error(404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in {
            "/api/execution/market/read",
            "/api/execution/market/adjustment-inputs",
            SETTLEMENT_PLAN_PATH,
        }:
            self.send_error(404); return
        try:
            body, payload = self._node_json_body(512*1024)
            manager = authenticate_service(self, required_scope="tr:market:read")
            registrations = [item for item in self.state.descriptors()
                             if item["target"]["manager_id"] == manager.manager_id]
            if len(registrations) != 1:
                raise PermissionError("Manager does not own this service registration")
            descriptor = registrations[0]
            principal = payload.get("principal")
            if not isinstance(principal, str) or principal not in manager.principals:
                raise PermissionError("delegated principal is required")
            if path == SETTLEMENT_PLAN_PATH:
                from server.jobs.dispatch.node_settlement import read_settlement_plan

                value = read_settlement_plan(descriptor, principal=principal, payload=payload)
                response = {"success": True, **value}
                if len(json.dumps(response, ensure_ascii=True).encode()) > SETTLEMENT_PLAN_BYTES:
                    raise ValueError("settlement plan response exceeds byte budget")
                json_response(self, response)
                return
            if path == "/api/execution/market/adjustment-inputs":
                value = self._read_adjustment_inputs(descriptor, principal, payload)
                if len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()) > 4*1024**2:
                    raise ValueError("adjustment input response exceeds byte budget")
                json_response(self, {"success": True, **value})
                return
            product = payload.get("product_ref")
            offers = [offer_from_dict(item) for item in descriptor["offers"]]
            matches = [offer for offer in offers if offer.source_ref == payload.get("source_ref")
                       and offer.product_ref == product and offer.available
                       and offer.installation.owner in {"platform", principal}]
            if len(matches) != 1:
                raise PermissionError("source installation is unavailable or unauthorized")
            offer = matches[0]
            if payload.get("installation") != descriptor_offer(offer):
                raise ValueError("source installation changed; refresh selection")
            query = dict(payload.get("query") or {})
            allowed = {"start_date", "end_date", "chart_range", "chart_interval", "max_points", "adjusted", "chart_mode"}
            if set(query) - allowed:
                raise ValueError("unsupported chart request fields")
            maximum = query.get("max_points", 1000)
            if type(maximum) is not int or not 1 <= maximum <= 5000:
                raise ValueError("chart point budget is invalid")
            if not ((query.get("start_date") and query.get("end_date"))
                    or query.get("chart_range") in {"day", "month", "year", "ytd"}):
                raise ValueError("an explicit range or bounded recent range is required")
            if bool(query.get("adjusted")) != (offer.price_basis != "raw"):
                raise ValueError("price basis differs from selected source semantics")
            module, attribute = self.state.provider.split(":", 1)
            provider = getattr(importlib.import_module(module), attribute)
            # Provider owns product/source naming and actual I/O. The platform
            # adapter receives an exact offer, never a caller-selected path.
            value = provider(offer=offer, query=query)
            if not isinstance(value, dict) or not isinstance(value.get("data"), list):
                raise ValueError("market provider returned invalid chart data")
            if len(value["data"]) > maximum:
                raise ValueError("market provider exceeded point budget")
            value["source_ref"] = offer.source_ref
            value["node_id"] = offer.installation.node_id
            if len(json.dumps(value).encode()) > 4*1024**2:
                raise ValueError("chart response exceeds byte budget")
        except PermissionError as exc:
            json_response(self, {"success":False,"error":str(exc)},403); return
        except (ValueError, TypeError, KeyError, OSError, RuntimeError, ImportError, AttributeError) as exc:
            json_response(self, {"success":False,"error":str(exc)},422); return
        json_response(self, {"success":True, **value})

    def _read_adjustment_inputs(self, descriptor, principal, payload):
        from dataclasses import asdict
        from traderesearch_data.bundles import bundle_content_fingerprint
        from traderesearch_data.execution import offer_from_dict
        from tools.data.types import DataColumnRef
        from sources.registry import installed_bundles

        allowed = {
            "principal", "source_ref", "product_ref", "installation", "column_ref",
            "contract_uids", "start_date", "end_date", "max_rows",
        }
        if set(payload) != allowed:
            raise ValueError("adjustment input request has unsupported fields")
        offers = [offer_from_dict(item) for item in descriptor["offers"]]
        matches = [offer for offer in offers
                   if offer.source_ref == payload["source_ref"]
                   and offer.product_ref == payload["product_ref"]
                   and offer.available
                   and offer.installation.owner in {"platform", principal}]
        if len(matches) != 1:
            raise PermissionError("adjustment source is unavailable or unauthorized")
        offer = matches[0]
        if payload["installation"] != asdict(offer.installation):
            raise ValueError("adjustment source installation changed; refresh selection")
        raw_reference = payload["column_ref"]
        native_column = isinstance(raw_reference, dict) and raw_reference.get("kind") == "native_column"
        if native_column:
            if (set(raw_reference) != {"kind", "column", "product_ref"}
                    or raw_reference.get("product_ref") != offer.product_ref
                    or not isinstance(raw_reference.get("column"), str)
                    or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", raw_reference["column"])):
                raise ValueError("native adjustment column reference is invalid")
            reference = None
            reference_manifest = raw_reference
        else:
            reference = DataColumnRef.from_value(raw_reference)
            identity = (
                reference.authority, reference.node_id, reference.bundle_id,
                reference.bundle_version, reference.bundle_fingerprint,
                reference.installation_ref, reference.member_id, reference.product_ref,
            )
            expected_identity = (
                offer.installation.authority, offer.installation.node_id,
                offer.installation.bundle_id, offer.installation.bundle_version,
                offer.installation.bundle_fingerprint, offer.installation.installation_ref,
                offer.member_id, offer.product_ref,
            )
            if identity != expected_identity:
                raise PermissionError("column reference differs from the exact installed source")
            reference_manifest = reference.manifest()

        matched = [
            (bundle, member)
            for bundle in installed_bundles()
            if bundle.bundle_id == offer.installation.bundle_id
            and bundle.version == offer.installation.bundle_version
            and bundle_content_fingerprint(bundle) == offer.installation.bundle_fingerprint
            for member in bundle.members if member.id == offer.member_id
        ]
        if len(matched) != 1:
            raise ValueError("installed adjustment Bundle/member is unavailable")
        _bundle, member = matched[0]
        columns = {item.key: item for item in member.data_columns}
        if reference is not None:
            declared = columns.get(reference.column_key)
            if declared is None:
                raise ValueError("adjustment column is not declared by the installed Bundle member")
            for name in ("factor_name_token", "value_type", "source_column", "native_column"):
                if getattr(declared, name) != getattr(reference, name):
                    raise ValueError(f"adjustment column {name} differs from the Bundle declaration")
            declared_adjustment = (
                {} if declared.adjustment is None else {
                    key: None if value is None else str(value)
                    for key, value in asdict(declared.adjustment).items()
                }
            )
            if dict(reference.adjustment) != declared_adjustment:
                raise ValueError("adjustment column policy differs from the Bundle declaration")

        contract_uids = payload["contract_uids"]
        if (not isinstance(contract_uids, list) or not contract_uids
                or len(contract_uids) > 2048
                or any(not isinstance(item, str) or not item.strip() or len(item) > 256
                       for item in contract_uids)
                or len(set(contract_uids)) != len(contract_uids)):
            raise ValueError("adjustment contract identities are invalid or excessive")
        try:
            start = date.fromisoformat(payload["start_date"])
            end = date.fromisoformat(payload["end_date"])
        except (TypeError, ValueError) as exc:
            raise ValueError("adjustment input dates must be ISO trading days") from exc
        if end < start or (end - start).days > 36_525:
            raise ValueError("adjustment input date range is invalid or excessive")
        maximum = payload["max_rows"]
        if type(maximum) is not int or not 1 <= maximum <= 100_000:
            raise ValueError("adjustment row budget is invalid")
        integration = dict(member.integrations).get("nautilus_adjustment_reader")
        if not integration or ":" not in integration:
            raise ValueError("Bundle member has no adjustment history reader")
        module_name, _, symbol_path = integration.partition(":")
        reader = getattr(importlib.import_module(module_name), symbol_path)
        if not callable(reader):
            raise ValueError("Bundle adjustment reader is not callable")
        result = reader(
            offer=offer, column_ref=reference_manifest,
            contract_uids=contract_uids, start_date=start.isoformat(),
            end_date=end.isoformat(), max_rows=maximum,
        )
        if not isinstance(result, dict):
            raise ValueError("Bundle adjustment reader returned an invalid payload")
        intervals = result.get("contract_intervals")
        rows = result.get("rows")
        if not isinstance(intervals, list) or not isinstance(rows, list):
            raise ValueError("Bundle adjustment reader omitted intervals or observations")
        if len(intervals) > len(contract_uids) or len(rows) > maximum:
            raise ValueError("Bundle adjustment reader exceeded the request budget")
        known_uids = set(contract_uids)
        validated_intervals = []
        seen_contracts = set()
        for item in intervals:
            if not isinstance(item, dict) or set(item) != {"contract_uid", "start_day", "end_day"}:
                raise ValueError("Bundle adjustment contract interval is invalid")
            uid = item["contract_uid"]
            first = date.fromisoformat(item["start_day"])
            last = date.fromisoformat(item["end_day"]) if item["end_day"] else None
            if uid not in known_uids or uid in seen_contracts or (last and last < first):
                raise ValueError("Bundle adjustment contract interval identity is invalid")
            seen_contracts.add(uid)
            validated_intervals.append({
                "contract_uid": uid, "start_day": first.isoformat(),
                "end_day": None if last is None else last.isoformat(),
            })
        validated_rows = []
        seen_rows = set()
        for item in rows:
            if not isinstance(item, dict) or set(item) != {"contract_uid", "trading_day", "value"}:
                raise ValueError("Bundle adjustment observation is invalid")
            uid = item["contract_uid"]
            day = date.fromisoformat(item["trading_day"])
            try:
                number = Decimal(str(item["value"]))
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise ValueError("Bundle adjustment observation is not numeric") from exc
            if (uid not in known_uids or not start <= day <= end or not number.is_finite()
                    or (uid, day) in seen_rows):
                raise ValueError("Bundle adjustment observation identity or value is invalid")
            seen_rows.add((uid, day))
            validated_rows.append({
                "contract_uid": uid, "trading_day": day.isoformat(),
                "value": str(number),
            })
        return {
            "source_ref": offer.source_ref,
            "node_id": offer.installation.node_id,
            "column_ref": reference_manifest,
            "contract_intervals": validated_intervals,
            "rows": validated_rows,
        }

    def log_message(self, *_):
        pass


def descriptor_offer(offer):
    from dataclasses import asdict
    return asdict(offer.installation)
