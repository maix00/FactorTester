"""Authenticated HTTP gateway for private Manager federation."""

from __future__ import annotations

import base64
import json
import secrets
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request

from server.identity.federation_identity_sync import identity_sync_disable_signature
from server.manager.domain.federation_transport import FederationTransport
from server.manager.http.gateway import GatewayResponse

from .models import ServiceRoute

MAX_ENVELOPE_BYTES = 16 * 1024 * 1024

class FederatedGateway:
    """Forward one request through a registered Manager proxy."""

    def __init__(
        self,
        *,
        timeout: float = 15.0,
        transport: FederationTransport | None = None,
        state=None,
    ) -> None:
        self.timeout = max(1.0, float(timeout))
        self.transport = transport or FederationTransport()
        self.state = state

    @staticmethod
    def _peer_url(route: ServiceRoute, path: str) -> str:
        endpoint = str(route.peer_control_endpoint or "").strip().rstrip("/")
        if endpoint.lower() in {"", "none", "null"}:
            raise ConnectionError("peer control endpoint is unavailable")
        return endpoint + path

    def request(
        self,
        route: ServiceRoute,
        *,
        path: str,
        principal: str,
        method: str = "GET",
        body: bytes | None = None,
        content_type: str = "application/json",
        origin_server_id: str = "",
    ) -> GatewayResponse:
        if not route.remote or not route.proxy_token:
            raise ValueError("invalid federated service route")
        payload = {
            "server_id": route.server_id,
            "port": route.port,
            "path": path,
            "principal": principal,
            "method": method,
            "content_type": content_type,
            "body_b64": base64.b64encode(body or b"").decode("ascii"),
        }
        if str(origin_server_id or "").strip():
            payload["origin_server_id"] = str(origin_server_id).strip()
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            self._peer_url(route, "/api/federation/proxy"),
            data=raw,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {route.proxy_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with self.transport.open(request, timeout=self.timeout) as response:
                response_body = response.read(MAX_ENVELOPE_BYTES)
                status = response.status
                content_type_header = response.headers.get_content_type()
        except HTTPError as exc:
            response_body = exc.read(MAX_ENVELOPE_BYTES)
            status = exc.code
            content_type_header = exc.headers.get_content_type()
        except (URLError, OSError) as exc:
            raise ConnectionError("federated service is unavailable") from exc
        try:
            envelope = json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
            raise ConnectionError("federated service returned invalid response") from exc
        if not isinstance(envelope, dict):
            raise ConnectionError("federated service returned invalid response")
        encoded = str(envelope.get("body_b64") or "")
        try:
            result_body = base64.b64decode(encoded.encode("ascii"), validate=True)
        except (ValueError, UnicodeEncodeError) as exc:
            raise ConnectionError("federated service returned invalid body") from exc
        return GatewayResponse(
            status=int(envelope.get("status") or status),
            body=result_body,
            content_type=str(envelope.get("content_type") or content_type_header),
            content_disposition=str(envelope.get("content_disposition") or ""),
            etag=str(envelope.get("etag") or ""),
        )

    def json(
        self,
        route: ServiceRoute,
        *,
        path: str,
        principal: str,
    ) -> dict[str, object]:
        response = self.request(route, path=path, principal=principal)
        if not 200 <= response.status < 300:
            raise ConnectionError(f"federated service returned HTTP {response.status}")
        return response.json_object()

    def query_jobs(
        self,
        route: ServiceRoute,
        *,
        requester_server_id: str,
        principal: str,
        delegated_user_token: str,
        scope: str,
        page: int = 1,
        limit: int = 100,
        cursor: str = "",
        username: str = "",
        object_kind: str = "",
        object_ref: str = "",
        object_owner_ref: str = "",
        object_alias: str = "",
    ) -> dict[str, object]:
        """Query one peer's local job projection through WireGuard 17998.

        This is deliberately separate from ``/api/federation/proxy``: the
        peer must call its own local service projection with federation
        disabled, otherwise two Managers could recursively fan out to one
        another.  The endpoint returns summaries only; details and artifacts
        still use the selected job's normal 7998/7997 route.
        """
        if not route.remote or not route.online or self.state is None:
            raise ValueError("invalid federated service route")
        delegated_user_token = str(delegated_user_token or "").strip()
        if not delegated_user_token or len(delegated_user_token) > 32_768:
            raise ValueError("verified user session is required for federated job queries")
        from server.identity.federated_peer_delegation import bound_peer, exchange_for_peer
        from server.manager.transfers.node_client import NodeControlClient

        if str(requester_server_id) != str(self.state.server_id):
            raise PermissionError("requesting Manager identity does not match its node key")
        binding = bound_peer(self.state, route.server_id, expected_endpoint=route.peer_control_endpoint)
        assertion, identity_id = exchange_for_peer(self.state, binding,
            token=delegated_user_token, principal=principal)
        payload = {
            "requester_server_id": str(requester_server_id),
            "identity_id": identity_id,
            "delegation_assertion": assertion,
            "scope": str(scope),
            "page": max(1, int(page)),
            "limit": max(1, min(100, int(limit))),
        }
        if username:
            if scope == "mine":
                if str(username) != str(principal):
                    raise PermissionError("mine scope may only query the authenticated principal")
            elif scope == "subordinates":
                from server.identity.federation_identity_sync import manager_keycloak_admin_adapter
                user = manager_keycloak_admin_adapter().user_representation(str(username))
                attributes = user.get("attributes") if isinstance(user, dict) else None
                ids = attributes.get("tr_identity_id") if isinstance(attributes, dict) else None
                if not isinstance(user, dict) or user.get("enabled") is not True or not isinstance(ids, list) or len(ids) != 1 or not ids[0]:
                    raise PermissionError("subordinate stable identity is unavailable")
                payload["target_identity_id"] = ids[0]
            else:
                raise ValueError("username is unsupported for this scope")
        if cursor:
            payload["cursor"] = str(cursor)
        for key, value in (
            ("object_kind", object_kind),
            ("object_ref", object_ref),
            ("object_owner_ref", object_owner_ref),
            ("object_alias", object_alias),
        ):
            if str(value or "").strip():
                payload[key] = str(value).strip()
        try:
            return NodeControlClient(binding.endpoint, key=self.state.node_key,
                transport=self.transport).signed_json("/api/federation/jobs/query", payload,
                                                     timeout=self.timeout)
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise PermissionError("federated job query was denied") from exc
            raise ConnectionError(f"federated job query returned HTTP {exc.code}") from exc
        except (URLError, OSError) as exc:
            raise ConnectionError("federated job query is unavailable") from exc

    def public_data(
        self,
        route: ServiceRoute,
        *,
        kind: str,
        operation: str,
        principal: str,
        payload: dict[str, object] | None = None,
        delegated_user_token: str = "",
    ) -> dict[str, object]:
        """Read one bounded safe projection from a peer Manager.

        This control-plane request is deliberately separate from the generic
        service proxy.  The peer endpoint owns the allow-list for research,
        Profile, and factor metadata operations and never accepts source-code
        or device-local path requests.
        """
        if kind in {"execution", "shared-report"}:
            if not route.remote or not route.online or self.state is None:
                raise ValueError("remote Manager is unavailable")
            from server.identity.federated_peer_delegation import bound_peer, exchange_for_peer
            from server.manager.transfers.node_client import NodeControlClient
            binding = bound_peer(self.state, route.server_id, expected_endpoint=route.peer_control_endpoint)
            assertion, identity_id = exchange_for_peer(self.state, binding,
                token=str(delegated_user_token or ""), principal=principal)
            try:
                # The RunSpec view carries the immutable configuration and its
                # formatted JSON projection. Use the existing control response cap.
                large_projection = kind == "shared-report" or (
                    kind == "execution" and operation == "run-spec"
                )
                options = {"max_response_bytes": 12 * 1024 * 1024} if large_projection else {}
                return NodeControlClient(binding.endpoint, key=self.state.node_key,
                    transport=self.transport).signed_json("/api/federation/public-data", {
                        "kind": kind, "operation": operation,
                        "requester_server_id": self.state.server_id,
                        "identity_id": identity_id, "delegation_assertion": assertion,
                        "payload": dict(payload or {}),
                    }, timeout=self.timeout, **options)
            except HTTPError as exc:
                if exc.code in (401, 403):
                    raise PermissionError("federated operation was denied") from exc
                raise ConnectionError(f"federated operation returned HTTP {exc.code}") from exc
            except (URLError, OSError) as exc:
                raise ConnectionError("federated operation is unavailable") from exc
        if not route.remote or not route.proxy_token:
            raise ValueError("invalid federated service route")
        request_payload = {
            "kind": str(kind or "").strip(),
            "operation": str(operation or "").strip(),
            "principal": str(principal or "").strip(),
            "payload": dict(payload or {}),
        }
        if not request_payload["kind"] or not request_payload["operation"]:
            raise ValueError("federated public-data request is incomplete")
        raw = json.dumps(request_payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            self._peer_url(route, "/api/federation/public-data"),
            data=raw,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {route.proxy_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with self.transport.open(request, timeout=self.timeout) as response:
                response_body = response.read(MAX_ENVELOPE_BYTES)
                status = response.status
        except HTTPError as exc:
            response_body = exc.read(MAX_ENVELOPE_BYTES)
            status = exc.code
        except (URLError, OSError) as exc:
            raise ConnectionError("federated public data is unavailable") from exc
        try:
            value = json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
            raise ConnectionError("federated public data response is invalid") from exc
        if not isinstance(value, dict):
            raise ConnectionError("federated public data response is invalid")
        if status == 403:
            raise PermissionError(str(value.get('error') or 'federated resource access is denied'))
        if status == 404:
            raise ValueError(str(value.get('error') or 'federated resource was not found'))
        if not 200 <= status < 300 or value.get("success") is False:
            raise ConnectionError(
                str(value.get("error") or f"federated public data returned HTTP {status}")
            )
        return value

    def capabilities(
        self,
        route: ServiceRoute,
        *,
        payload: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """Read a peer Manager's local data-source capability projection.

        This is a control-plane request.  It intentionally does not go
        through a peer's service port, so a data-source catalog remains
        available even when the peer's selected execution port is stopped.
        """
        if not route.remote or not route.proxy_token:
            raise ValueError("invalid federated service route")
        request_payload = dict(payload or {})
        # A host may advertise more than one execution service.  Keep the
        # target identity in the control-plane request so a peer can report
        # which branch/port its snapshot belongs to instead of returning an
        # ambiguous host-wide answer.
        request_payload.setdefault("server_id", route.server_id)
        request_payload.setdefault("port", route.port)
        request_payload.setdefault("branch", route.branch)
        raw = json.dumps(request_payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            self._peer_url(route, "/api/federation/capabilities"),
            data=raw,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {route.proxy_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with self.transport.open(request, timeout=self.timeout) as response:
                response_body = response.read(4 * 1024 * 1024)
                status = response.status
        except HTTPError as exc:
            response_body = exc.read(4 * 1024 * 1024)
            status = exc.code
        except (URLError, OSError) as exc:
            raise ConnectionError("federated capability service is unavailable") from exc
        try:
            value = json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
            raise ConnectionError("federated capability response is invalid") from exc
        if not isinstance(value, dict):
            raise ConnectionError("federated capability response is invalid")
        if not 200 <= status < 300:
            raise ConnectionError(
                str(value.get("error") or f"federated capability returned HTTP {status}")
            )
        return value

    def sync_events(
        self,
        route: ServiceRoute,
        *,
        requester_server_id: str,
        after_sequence: int = 0,
        limit: int = 100,
    ) -> dict[str, object]:
        """Pull this peer's relevant control events through WireGuard 17998."""
        if not route.remote or not route.proxy_token:
            raise ValueError("invalid federated service route")
        payload = json.dumps({
            "requester_server_id": str(requester_server_id),
            "after_sequence": max(0, int(after_sequence)),
            "limit": max(1, min(int(limit), 200)),
        }, ensure_ascii=False).encode("utf-8")
        request = Request(
            self._peer_url(route, "/api/federation/sync/events"),
            data=payload,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {route.proxy_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with self.transport.open(request, timeout=self.timeout) as response:
                raw = response.read(8 * 1024 * 1024)
                status = response.status
        except HTTPError as exc:
            raw = exc.read(8 * 1024 * 1024)
            status = exc.code
        except (URLError, OSError) as exc:
            raise ConnectionError("federated control sync is unavailable") from exc
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
            raise ConnectionError("federated control sync response is invalid") from exc
        if not isinstance(value, dict):
            raise ConnectionError("federated control sync response is invalid")
        if not 200 <= status < 300:
            raise ConnectionError(
                str(value.get("error") or f"federated control sync returned HTTP {status}")
            )
        return value

    def check_identity_sync_disable(
        self,
        route: ServiceRoute,
        *,
        requester_server_id: str,
        requester_proxy_token: str,
        group_path: str,
    ) -> dict[str, object]:
        """Ask the registered public Manager for one live policy decision.

        The requester proves its registered identity with an HMAC using its
        own peer token. The token itself is never sent in the request body.
        This operation is only called when an administrator submits a change;
        it is not a polling or per-login path.
        """
        if not route.remote or not route.online or not route.proxy_token:
            raise ConnectionError("public Manager is offline or unregistered")
        requester = str(requester_server_id or "").strip()
        secret = str(requester_proxy_token or "").strip()
        selected_group = str(group_path or "").strip()
        if not requester or not secret or not selected_group:
            raise ValueError("identity-sync verification request is incomplete")
        issued_at = int(time.time())
        request_id = secrets.token_urlsafe(24)
        payload = {
            "requester_server_id": requester,
            "group_path": selected_group,
            "issued_at": issued_at,
            "request_id": request_id,
            "signature": identity_sync_disable_signature(
                secret,
                requester_server_id=requester,
                group_path=selected_group,
                issued_at=issued_at,
                request_id=request_id,
            ),
        }
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            self._peer_url(route, "/api/federation/identity-sync/check-disable"),
            data=raw,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {route.proxy_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with self.transport.open(request, timeout=min(self.timeout, 5.0)) as response:
                response_body = response.read(64 * 1024)
                status = response.status
        except HTTPError as exc:
            response_body = exc.read(64 * 1024)
            status = exc.code
        except (URLError, OSError) as exc:
            raise ConnectionError("public Manager sync verifier is unavailable") from exc
        try:
            value = json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
            raise ConnectionError("public Manager returned an invalid sync decision") from exc
        if not isinstance(value, dict):
            raise ConnectionError("public Manager returned an invalid sync decision")
        if status != 200 or value.get("success") is not True:
            raise ConnectionError(
                str(value.get("error") or f"public Manager returned HTTP {status}")
            )
        if (
            value.get("request_id") != request_id
            or value.get("requester_server_id") != requester
            or value.get("group_path") != selected_group
            or type(value.get("allowed")) is not bool
        ):
            raise ConnectionError("public Manager returned an unbound sync decision")
        return value

    def reconcile_jobs(
        self,
        route: ServiceRoute,
        *,
        requester_server_id: str,
        job_ids: list[str] | tuple[str, ...] = (),
        limit: int = 200,
    ) -> dict[str, object]:
        """Request a bounded current projection after a cursor repair."""
        if not route.remote or not route.proxy_token:
            raise ValueError("invalid federated service route")
        payload = json.dumps({
            "requester_server_id": str(requester_server_id),
            "job_ids": [str(item) for item in job_ids[:200]],
            "limit": max(1, min(int(limit), 200)),
        }, ensure_ascii=False).encode("utf-8")
        request = Request(
            self._peer_url(route, "/api/federation/sync/reconcile"),
            data=payload,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {route.proxy_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with self.transport.open(request, timeout=self.timeout) as response:
                raw = response.read(8 * 1024 * 1024)
                status = response.status
        except HTTPError as exc:
            raw = exc.read(8 * 1024 * 1024)
            status = exc.code
        except (URLError, OSError) as exc:
            raise ConnectionError("federated control reconcile is unavailable") from exc
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
            raise ConnectionError("federated control reconcile response is invalid") from exc
        if not isinstance(value, dict):
            raise ConnectionError("federated control reconcile response is invalid")
        if not 200 <= status < 300:
            raise ConnectionError(
                str(value.get("error") or f"federated control reconcile returned HTTP {status}")
            )
        return value

    def open_stream(
        self,
        route: ServiceRoute,
        *,
        path: str,
        principal: str,
        last_event_id: str = "",
    ):
        """Open a service event stream through peer control port 17998."""
        if not route.remote or not route.proxy_token:
            raise ValueError("invalid federated service route")
        payload = {
            "server_id": route.server_id,
            "port": route.port,
            "path": path,
            "principal": principal,
            "last_event_id": last_event_id,
        }
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            self._peer_url(route, "/api/federation/stream"),
            data=raw,
            headers={
                "Accept": "text/event-stream",
                "Authorization": f"Bearer {route.proxy_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            return self.transport.open(request, timeout=self.timeout)
        except HTTPError:
            raise
        except (URLError, OSError) as exc:
            raise ConnectionError("federated service is unavailable") from exc
