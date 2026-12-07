"""HTTP routes for the canonical Strategy library domain."""

from __future__ import annotations

from urllib.parse import parse_qs, unquote

from server.manager.http.responses import json_response
from server.services.strategy_library import StrategyLibraryService


STRATEGY_LIBRARY_PREFIX = "/api/strategy-library"


class StrategyLibraryRoutesMixin:
    """Keep Strategy CRUD out of the product/factor catalog dispatcher."""

    def _strategy_library_service(self) -> StrategyLibraryService:
        return self.state.strategy_library

    def _serve_strategy_library(self, parsed, *, method: str) -> bool:
        if not parsed.path.startswith(STRATEGY_LIBRARY_PREFIX):
            return False
        session = self._session()
        if session is None:
            json_response(self, {"success": False, "error": "login required"}, 401)
            return True
        principal = str(session.get("username") or "").strip()
        parts = [unquote(item) for item in parsed.path.split("/") if item]
        # Keep the read-only public factor templates separate from user-authored
        # Nautilus Strategy source and revision CRUD.
        if len(parts) < 3 or parts[:2] != ["api", "strategy-library"]:
            json_response(self, {"success": False, "error": "strategy library route not found"}, 404)
            return True
        if parts[2] == "factor-strategies":
            if method != "GET":
                json_response(self, {"success": False, "error": "public factor strategies are read-only"}, 405)
                return True
            from server.services.factor_strategy_templates import factor_strategy_catalog, factor_strategy_template
            if len(parts) == 3:
                from server.services.screening_strategy_templates import screening_catalog
                catalog, screening = factor_strategy_catalog(), screening_catalog()
                catalog["items"] = [*catalog["items"], *screening["items"]]
                catalog["families"] = [*catalog.get("families", []), *screening["families"]]
                json_response(self, catalog)
                return True
            revision_refs = parse_qs(parsed.query, keep_blank_values=True).get("revision_ref", [])
            if len(revision_refs) > 1 or revision_refs == [""]:
                json_response(self, {"success": False, "error": "one strategy revision is required"}, 400)
                return True
            item = (
                factor_strategy_template(parts[3], revision_refs[0] if revision_refs else None)
                if len(parts) == 4 else None
            )
            if item is None and len(parts) == 4:
                from server.services.screening_strategy_templates import screening_template
                item = screening_template(parts[3], revision_refs[0] if revision_refs else None)
            if item is None:
                json_response(self, {"success": False, "error": "factor strategy template not found"}, 404)
                return True
            json_response(self, {"success": True, "template": item})
            return True
        if parts[2] != "strategies":
            json_response(self, {"success": False, "error": "strategy library route not found"}, 404)
            return True
        try:
            service = self._strategy_library_service()
            if method == "GET":
                client = getattr(self.state, 'client_state', None)
                if client is not None:
                    client._refresh_account_domain_async(principal)
                value = self._strategy_library_get(
                    service, parts[3:], principal,
                    parse_qs(parsed.query, keep_blank_values=True),
                )
                json_response(self, value)
                return True
            payload = (
                {key: values[0] for key, values in parse_qs(
                    parsed.query, keep_blank_values=True,
                ).items() if values}
                if method == "DELETE" else self._json_body(2 * 1024 * 1024)
            )
            value, status = self._strategy_library_write(
                service, method, parts[3:], principal, payload,
            )
            synchronizer = getattr(self.state, 'account_domain_sync', None)
            if synchronizer is not None:
                from server.manager.storage.account_domain.strategy_sync import publish_strategy
                strategy_ref = parts[3] if len(parts) > 3 else value['strategy']['strategy_ref']
                publish_strategy(synchronizer, strategy_ref, principal)
                self.state.client_state._refresh_account_domain_async(principal, force=True)
            json_response(self, value, status)
            return True
        except PermissionError as exc:
            json_response(self, {"success": False, "error": str(exc)}, 403)
        except KeyError as exc:
            json_response(self, {"success": False, "error": str(exc)}, 404)
        except (TypeError, ValueError) as exc:
            json_response(self, {"success": False, "error": str(exc)}, 400)
        except (OSError, RuntimeError) as exc:
            json_response(self, {"success": False, "error": "strategy library is unavailable"}, 503)
        return True

    @staticmethod
    def _strategy_library_get(
        service: StrategyLibraryService,
        tail: list[str],
        principal: str,
        query: dict[str, list[str]],
    ) -> dict:
        if not tail:
            return service.list(
                principal=principal,
                scope=str(query.get("scope", ["mine"])[0] or "mine"),
                page=int(query.get("page", [1])[0] or 1),
                limit=int(query.get("limit", [20])[0] or 20),
                query=str(query.get("query", [""])[0] or ""),
            )
        strategy_ref = tail[0]
        if len(tail) == 1:
            return service.get(
                strategy_ref,
                principal=principal,
                include_source=StrategyLibraryRoutesMixin._include_source(query),
            )
        if tail[1] == "revisions":
            if len(tail) == 2:
                value = service.get(
                    strategy_ref, principal=principal, include_source=False,
                )
                return {
                    "success": True,
                    "strategy_ref": strategy_ref,
                    "revisions": value["strategy"]["revisions"],
                }
            if len(tail) == 3:
                return service.get_revision(
                    strategy_ref, tail[2], principal=principal,
                    include_source=StrategyLibraryRoutesMixin._include_source(query),
                )
        if tail[1] == "shares" and len(tail) == 2:
            return service.shares(strategy_ref, principal=principal)
        raise KeyError("strategy library route not found")

    @staticmethod
    def _include_source(query: dict[str, list[str]]) -> bool:
        value = str(query.get("include_source", ["0"])[0] or "0").strip().lower()
        return value not in {"0", "false", "no", "off"}

    @staticmethod
    def _strategy_library_write(
        service: StrategyLibraryService,
        method: str,
        tail: list[str],
        principal: str,
        payload: dict,
    ) -> tuple[dict, int]:
        if method == "POST" and not tail:
            return service.create(payload, principal=principal), 201
        if not tail:
            raise KeyError("strategy library route not found")
        strategy_ref = tail[0]
        if method in {"PATCH", "PUT"} and len(tail) == 1:
            return service.update(strategy_ref, payload, principal=principal), 200
        if method == "DELETE" and len(tail) == 1:
            return service.delete(strategy_ref, principal=principal), 200
        if len(tail) == 2 and tail[1] == "visibility" and method in {"PATCH", "PUT"}:
            return service.update(
                strategy_ref, {"visibility": payload.get("visibility")},
                principal=principal,
            ), 200
        if len(tail) == 2 and tail[1] == "shares" and method == "POST":
            target = payload.get("principal_ref") or payload.get("username")
            return service.grant(strategy_ref, str(target or ""), principal=principal), 200
        if len(tail) == 3 and tail[1] == "shares" and method == "DELETE":
            return service.revoke(strategy_ref, tail[2], principal=principal), 200
        raise KeyError("strategy library route not found")
