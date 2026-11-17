"""Manager-owned Evidence, legacy TrialPlan, Run and RunSpec object routes."""

from __future__ import annotations

import re
from copy import deepcopy
from urllib.parse import parse_qs, unquote

from server.jobs.repository import JobRepository
from server.manager.http.responses import json_response
from server.services import (
    direct_trial_plan_registry,
    research_configurations,
    research_runs,
    research_workspaces,
)
from server.services.research_evidence_catalog import (
    EvidenceApplicabilityConflict,
    EvidenceApplicabilityRevisionRequired,
    attach_tag,
    capture_job_source,
    change_evidence_status,
    create_evidence,
    create_source_fragment,
    create_tag,
    detach_tag,
    get_evidence_summary,
    list_evidence_page,
    list_evidence_relationship_page,
    list_facets,
    list_research_evidence_page,
    list_source_fragments,
    list_tags,
    propose_tag,
    put_source_capture,
    retire_tag,
    search_evidence,
    update_evidence_applicability,
    update_tag,
)
from server.services.research_evidence_registry import (
    admit_evidence,
    get_evidence,
)
from server.services.research_evidence_scope import applicability_schema


class ResearchObjectRoutesMixin:
    """Keep durable research objects independent from execution services."""

    def _research_owner(self, *, close_on_failure: bool = False) -> str | None:
        session = self._session()
        if session is None:
            json_response(
                self, {"success": False, "error": "login required"}, 401,
                headers={"Connection": "close"} if close_on_failure else None,
            )
            return None
        return str(session["username"])

    def _research_object_error(self, exc: Exception, *, missing: bool = False) -> None:
        if isinstance(exc, PermissionError):
            status = 403
        else:
            status = 404 if missing or isinstance(exc, KeyError) else 409
        json_response(self, {"success": False, "error": str(exc)}, status)

    def _research_object_body(self, maximum: int) -> dict:
        value = self._json_body(maximum)
        if not isinstance(value, dict):
            raise TypeError("request body must be an object")
        return value

    def _get_research_object_routes(self, parsed) -> bool:
        if parsed.path.startswith("/api/research-evidence/"):
            return self._get_evidence_route(parsed)
        direct = re.fullmatch(r"/api/trial-plans/direct/([^/]+)", parsed.path)
        run_spec = re.fullmatch(r"/api/run-specs/([^/]+)", parsed.path)
        run = re.fullmatch(r"/api/runs/([^/]+)", parsed.path)
        if not (direct or run_spec or run):
            return False
        owner = self._research_owner()
        if owner is None:
            return True
        try:
            if direct:
                value = direct_trial_plan_registry.load(
                    owner=owner,
                    trial_plan_hash=unquote(direct.group(1)),
                )
                if value is None:
                    raise KeyError("TrialPlan not found")
                payload = {"trial_plan": value}
            elif run_spec:
                try:
                    value = self._run_spec_value(
                        parsed, run_spec_hash=unquote(run_spec.group(1)), owner=owner,
                    )
                except ValueError as exc:
                    json_response(self, {"success": False, "error": str(exc)}, 400)
                    return True
                except PermissionError:
                    raise
                except (OSError, RuntimeError) as exc:
                    json_response(self, {"success": False, "error": str(exc)}, 503)
                    return True
                if value is None:
                    raise KeyError("RunSpec not found")
                payload = {"run_spec": value}
            else:
                run_id = unquote(run.group(1))
                value = research_runs.load_run(run_id=run_id, owner=owner)
                if value is None:
                    raise KeyError("run not found")
                jobs = JobRepository().list(owner=owner, run_id=run_id, limit=200)
                payload = {"run": value, "jobs": [job.summary() for job in jobs]}
        except (KeyError, PermissionError, TypeError, ValueError, RuntimeError) as exc:
            self._research_object_error(exc)
            return True
        json_response(self, {"success": True, **payload})
        return True

    def _run_spec_value(self, parsed, *, run_spec_hash: str, owner: str) -> dict | None:
        servers = parse_qs(parsed.query, keep_blank_values=True).get("server_id", [])
        if len(servers) > 1:
            raise ValueError("server_id must identify one Manager")
        selected = servers[0].strip() if servers else ""
        if selected in {"", "local", self.state.server_id}:
            return research_runs.load_run_spec(run_spec_hash=run_spec_hash, owner=owner)
        if self._is_local_agent_request():
            raise PermissionError("Profile Agent service requests must stay local")

        from server.modules.nautilus_workbench.execution_nodes import peer_execution_route

        digest = research_runs.normalise_run_spec_hash(run_spec_hash)
        try:
            route = peer_execution_route(self.state, selected)
        except ValueError as exc:
            raise ConnectionError(str(exc)) from exc
        response = self.state.federation_gateway.public_data(
            route, kind="execution", operation="run-spec", principal=owner,
            payload={"run_spec_hash": digest}, delegated_user_token=self._bearer_token(),
        )
        if response.get("source_server_id") != selected or "run_spec" not in response:
            raise ConnectionError("selected Manager returned an invalid RunSpec response")
        value = response["run_spec"]
        if value is not None and (
            not isinstance(value, dict) or value.get("run_spec_hash") != digest
        ):
            raise ConnectionError("selected Manager returned a different RunSpec")
        return value

    def _get_evidence_route(self, parsed) -> bool:
        owner = self._research_owner()
        if owner is None:
            return True
        query = parse_qs(parsed.query, keep_blank_values=True)
        try:
            fragment = re.fullmatch(
                r"/api/research-evidence/sources/(.+)/fragments",
                parsed.path,
            )
            detail = re.fullmatch(r"/api/research-evidence/(.+)", parsed.path)
            if fragment:
                payload = {
                    "fragments": list_source_fragments(
                        owner=owner,
                        source_ref=unquote(fragment.group(1)),
                    )
                }
            elif parsed.path == "/api/research-evidence/facets":
                payload = {"facets": list_facets(owner=owner)}
            elif parsed.path == "/api/research-evidence/tags":
                payload = {
                    "tags": list_tags(
                        owner=owner,
                        include_retired=query.get("include_retired") == ["1"],
                    )
                }
            elif parsed.path == "/api/research-evidence/catalog":
                payload = {
                    "catalog": list_evidence_page(
                        owner=owner,
                        page=int(query.get("page", ["1"])[0] or 1),
                        page_size=int(query.get("page_size", ["20"])[0] or 20),
                        text=str(query.get("text", [""])[0]),
                        include_excluded=query.get("include_excluded") == ["1"],
                    )
                }
            elif parsed.path == "/api/research-evidence/applicability/schema":
                payload = {"schema": applicability_schema()}
            elif re.fullmatch(
                r"/api/research-evidence/catalog/research/([^/]+)", parsed.path,
            ):
                target = re.fullmatch(
                    r"/api/research-evidence/catalog/research/([^/]+)",
                    parsed.path,
                )
                research_id = unquote(target.group(1))
                catalog = getattr(self.state, "research_catalog", None)
                if catalog is None:
                    raise RuntimeError("Research catalog is unavailable")
                catalog.get_research_summary(research_id, viewer=owner)
                payload = {
                    "catalog": list_research_evidence_page(
                        owner=owner,
                        research_id=research_id,
                        page=int(query.get("page", ["1"])[0] or 1),
                        page_size=int(query.get("page_size", ["20"])[0] or 20),
                        access_resolver=lambda evidence_ref: (
                            catalog.resolve_evidence_access(
                                evidence_ref=evidence_ref,
                                viewer=owner,
                            )
                        ),
                    )
                }
            elif re.fullmatch(
                r"/api/research-evidence/catalog/(.+)/summary", parsed.path,
            ):
                target = re.fullmatch(
                    r"/api/research-evidence/catalog/(.+)/summary", parsed.path,
                )
                evidence_ref = unquote(target.group(1))
                evidence_owner, access = self._evidence_read_context(
                    evidence_ref=evidence_ref,
                    viewer=owner,
                )
                payload = {
                    "evidence": get_evidence_summary(
                        owner=evidence_owner, evidence_ref=evidence_ref,
                    ),
                    "access": access,
                }
            elif re.fullmatch(
                r"/api/research-evidence/catalog/(.+)/relationships", parsed.path,
            ):
                target = re.fullmatch(
                    r"/api/research-evidence/catalog/(.+)/relationships",
                    parsed.path,
                )
                evidence_ref = unquote(target.group(1))
                evidence_owner, access = self._evidence_read_context(
                    evidence_ref=evidence_ref,
                    viewer=owner,
                )
                payload = {
                    "relationships": list_evidence_relationship_page(
                        owner=evidence_owner,
                        evidence_ref=evidence_ref,
                        page=int(query.get("page", ["1"])[0] or 1),
                        page_size=int(query.get("page_size", ["20"])[0] or 20),
                    ),
                    "access": access,
                }
            elif parsed.path == "/api/research-evidence/search":
                start = str(query.get("time_start", [""])[0])
                end = str(query.get("time_end", [""])[0])
                if bool(start) != bool(end):
                    raise ValueError(
                        "time_start and time_end must be provided together"
                    )
                payload = {
                    "result": search_evidence(
                        owner=owner,
                        product_refs=query.get("product_ref", []),
                        factor_refs=query.get("factor_ref", []),
                        sample_refs=query.get("sample_ref", []),
                        time_window={"start": start, "end": end} if start else None,
                        evidence_kinds=query.get("evidence_kind", []),
                        source_kinds=query.get("source_kind", []),
                        tag_refs=query.get("tag_ref", []),
                        text=str(query.get("text", [""])[0]),
                        limit=int(query.get("limit", ["20"])[0] or 20),
                        include_excluded=query.get("include_excluded") == ["1"],
                    )
                }
            elif detail:
                evidence_ref = unquote(detail.group(1))
                evidence_owner, access = self._evidence_read_context(
                    evidence_ref=evidence_ref,
                    viewer=owner,
                )
                payload = {"evidence": get_evidence(
                    owner=evidence_owner,
                    evidence_ref=evidence_ref,
                )}
                payload["access"] = access
            else:
                raise KeyError("research Evidence route not found")
        except (KeyError, PermissionError, TypeError, ValueError, RuntimeError) as exc:
            self._research_object_error(exc, missing=isinstance(exc, KeyError))
            return True
        json_response(self, {"success": True, **payload})
        return True

    def _evidence_read_context(
        self, *, evidence_ref: str, viewer: str,
    ) -> tuple[str, dict]:
        catalog = getattr(self.state, "research_catalog", None)
        if catalog is None:
            return viewer, {
                "can_view": True,
                "can_preview": True,
                "can_download": True,
                "can_manage": True,
                "access_basis": "owner",
            }
        access = catalog.resolve_evidence_access(
            evidence_ref=evidence_ref,
            viewer=viewer,
        )
        try:
            evidence_owner = catalog.evidence_owner_ref(evidence_ref)
        except KeyError:
            # Unlinked Evidence remains a private object of its registry owner.
            return viewer, {
                "can_view": True,
                "can_preview": True,
                "can_download": True,
                "can_manage": True,
                "access_basis": "owner",
            }
        if not access["can_view"]:
            raise PermissionError("Evidence access is not authorized")
        return evidence_owner, access

    def _post_research_object_routes(self, parsed) -> bool:
        if parsed.path == "/api/trial-plans/direct":
            return self._post_direct_trial_plan()
        clone = re.fullmatch(r"/api/runs/([^/]+)/clone-workspace", parsed.path)
        if clone:
            return self._clone_run_workspace(unquote(clone.group(1)))
        if not parsed.path.startswith("/api/research-evidence"):
            return False
        return self._post_evidence_route(parsed)

    def _post_direct_trial_plan(self) -> bool:
        owner = self._research_owner(close_on_failure=True)
        if owner is None:
            return True
        json_response(self, {
            "success": False,
            "error": (
                "TrialPlan creation is retired; declare sample_use on the Run "
                "submission instead"
            ),
        }, 410, headers={"Connection": "close"})
        return True

    def _clone_run_workspace(self, run_id: str) -> bool:
        owner = self._research_owner(close_on_failure=True)
        if owner is None:
            return True
        try:
            data = self._research_object_body(256 * 1024)
            run = research_runs.load_run(run_id=run_id, owner=owner)
            if run is None:
                raise KeyError("run not found")
            configuration = run["run_spec"].get("configuration")
            if not isinstance(configuration, dict):
                raise TypeError("run has no restorable configuration")
            if (
                int(configuration.get("schema_version") or 0)
                != research_configurations.SCHEMA_VERSION
            ):
                raise ValueError("historical RunSpec configuration is incompatible")
            title = str(data.get("title") or f"Restored run {run_id[:8]}").strip()
            workspace = research_workspaces.create_workspace(
                owner=owner,
                title=title,
                payload=deepcopy(configuration),
            )
        except (KeyError, TypeError, ValueError) as exc:
            self._research_object_error(exc, missing=isinstance(exc, KeyError))
            return True
        json_response(
            self,
            {
                "success": True,
                "workspace": workspace,
                "source_run_id": run_id,
                "source_run_spec_hash": run["run_spec_hash"],
            },
            201,
        )
        return True

    def _post_evidence_route(self, parsed) -> bool:
        owner = self._research_owner(close_on_failure=True)
        if owner is None:
            return True
        if parsed.path == "/api/research-evidence":
            json_response(
                self,
                {"success": False, "error": "source-wide Evidence writes are retired"},
                410,
                headers={"Connection": "close"},
            )
            return True
        try:
            data = self._research_object_body(4 * 1024 * 1024)
            payload, status = self._evidence_write(owner, parsed.path, data)
        except (KeyError, TypeError, ValueError) as exc:
            self._research_object_error(exc)
            return True
        json_response(self, {"success": True, **payload}, status)
        return True

    def _evidence_write(self, owner: str, path: str, data: dict):
        fragment = re.fullmatch(r"/api/research-evidence/sources/(.+)/fragments", path)
        retire = re.fullmatch(r"/api/research-evidence/tags/(.+)/retire", path)
        attach = re.fullmatch(r"/api/research-evidence/(.+)/tags", path)
        admit = re.fullmatch(r"/api/research-evidence/(.+)/admissions", path)
        lifecycle = re.fullmatch(r"/api/research-evidence/(.+)/status", path)
        if lifecycle:
            value = change_evidence_status(
                owner=owner,
                evidence_ref=unquote(lifecycle.group(1)),
                action=str(data.get("action") or ""),
                reason_zh=str(data.get("reason_zh") or ""),
                profile_ref=owner,
                operation_id=str(data.get("operation_id") or ""),
            )
            return {"lifecycle": value}, 200
        if path == "/api/research-evidence/sources":
            value = put_source_capture(
                owner=owner,
                source_kind=data.get("source_kind"),
                identity=data.get("identity"),
                content_hash=data.get("content_hash"),
                audit=data.get("audit") or {},
                captured_at=data.get("captured_at"),
            )
            return {"source": value}, 201
        if path == "/api/research-evidence/sources/job":
            return {
                "source": capture_job_source(
                    owner=owner, job_id=str(data.get("job_id") or "")
                )
            }, 201
        if fragment:
            value = create_source_fragment(
                owner=owner,
                source_ref=unquote(fragment.group(1)),
                selector=data.get("selector"),
                fragment_hash=data.get("fragment_hash"),
                title_zh=data.get("title_zh"),
                summary_zh=data.get("summary_zh"),
                preview=data.get("preview") or {},
                created_at=data.get("created_at"),
            )
            return {"fragment": value}, 201
        if path == "/api/research-evidence/compositions":
            value = create_evidence(
                owner=owner,
                evidence_kind=data.get("evidence_kind"),
                fragment_refs=data.get("fragment_refs"),
                title_zh=data.get("title_zh"),
                description_zh=data.get("description_zh"),
                claim_summary=data.get("claim_summary"),
                applicability=data.get("applicability") or {},
                identity_refs=data.get("identity_refs") or {},
                limitations=data.get("limitations") or [],
                conflicts=data.get("conflicts") or [],
            )
            return {"evidence": value}, 201
        if path == "/api/research-evidence/tags/proposals":
            value = propose_tag(
                owner=owner,
                title_zh=data.get("title_zh"),
                description_zh=data.get("description_zh"),
                created_by_profile_ref=data.get("created_by_profile_ref"),
                distinct_reason=str(data.get("distinct_reason") or ""),
            )
            return {"proposal": value}, 201
        if path == "/api/research-evidence/tags":
            return {
                "tag": create_tag(
                    owner=owner, proposal_token=str(data.get("proposal_token") or "")
                )
            }, 201
        if retire:
            return {
                "tag": retire_tag(owner=owner, tag_ref=unquote(retire.group(1)))
            }, 200
        if admit:
            value = admit_evidence(
                owner=owner,
                evidence_ref=unquote(admit.group(1)),
                environment_ref=str(data.get("environment_ref") or ""),
                subject_ref=str(data.get("subject_ref") or ""),
                qualification=str(data.get("qualification") or ""),
                note=str(data.get("note") or ""),
            )
            return {"admission": value}, 201
        if attach:
            value = attach_tag(
                owner=owner,
                evidence_ref=unquote(attach.group(1)),
                tag_ref=str(data.get("tag_ref") or ""),
            )
            return {"attachment": value}, 201
        raise KeyError("research Evidence route not found")

    def _patch_research_object_routes(self, parsed) -> bool:
        applicability = re.fullmatch(
            r"/api/research-evidence/(.+)/applicability", parsed.path,
        )
        match = re.fullmatch(r"/api/research-evidence/tags/(.+)", parsed.path)
        if not match and not applicability:
            return False
        owner = self._research_owner()
        if owner is None:
            return True
        try:
            data = self._research_object_body(256 * 1024)
            if applicability:
                evidence_ref = unquote(applicability.group(1))
                evidence_owner, access = self._evidence_read_context(
                    evidence_ref=evidence_ref, viewer=owner,
                )
                if not access.get("can_manage"):
                    raise PermissionError("Evidence applicability management is not authorized")
                value = update_evidence_applicability(
                    owner=evidence_owner,
                    evidence_ref=evidence_ref,
                    applicability=data.get("applicability") or {},
                    expected_applicability_revision=data.get("expected_applicability_revision"),
                )
            else:
                value = update_tag(
                    owner=owner,
                    tag_ref=unquote(match.group(1)),
                    title_zh=data.get("title_zh"),
                    description_zh=data.get("description_zh"),
                )
        except EvidenceApplicabilityConflict:
            json_response(self, {"success": False, "code": "evidence_applicability_conflict",
                                 "error": "Evidence applicability changed; refresh before saving"}, 409)
            return True
        except EvidenceApplicabilityRevisionRequired as exc:
            json_response(self, {"success": False, "code": "evidence_applicability_revision_required",
                                 "error": str(exc)}, 400)
            return True
        except (KeyError, PermissionError, TypeError, ValueError) as exc:
            self._research_object_error(exc)
            return True
        key = "evidence" if applicability else "tag"
        json_response(self, {"success": True, key: value})
        return True

    def _delete_research_object_routes(self, parsed) -> bool:
        match = re.fullmatch(r"/api/research-evidence/(.+)/tags/(.+)", parsed.path)
        if not match:
            return False
        owner = self._research_owner()
        if owner is None:
            return True
        try:
            value = detach_tag(
                owner=owner,
                evidence_ref=unquote(match.group(1)),
                tag_ref=unquote(match.group(2)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            self._research_object_error(exc)
            return True
        json_response(self, {"success": True, "attachment": value})
        return True


__all__ = ["ResearchObjectRoutesMixin"]
