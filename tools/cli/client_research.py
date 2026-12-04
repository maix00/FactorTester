"""Research catalog, profile, trial, and external-factor client methods."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from .client_base import ClientMixinBase


class ResearchClientMixin(ClientMixinBase):
    @staticmethod
    def _research_url(research_id: str, suffix: str = "") -> str:
        target = quote(str(research_id or "").strip(), safe="")
        return f"/api/research/{target}{suffix}"

    def list_researches(
        self, *, include_archived: bool = False, scope: str = "all",
    ) -> dict[str, Any]:
        """List the durable Research objects visible to the current user."""
        query = {"scope": str(scope or "all").strip() or "all"}
        if include_archived:
            query["include_archived"] = "1"
        return self._expect_success(self.session.get(
            "/api/research",
            query=query,
        ))

    def create_research(
        self,
        *,
        title: str,
        description: str = "",
        profile_ref: str = "",
    ) -> dict[str, Any]:
        return self._expect_success(self.session.post(
            "/api/research/keycloak-create",
            {
                "title": title,
                "description": description,
                "profile_ref": profile_ref,
            },
        ))

    def research_grants(self, research_id: str, *, report_id: str = "") -> dict[str, Any]:
        return self._expect_success(self.session.get(
            self._research_url(research_id, "/keycloak-grants"),
            query={"target_kind": "report" if report_id else "research", "report_id": report_id},
        ))

    def set_research_grant(self, research_id: str, *, principal_ref: str,
                           scopes: list[str], report_id: str = "") -> dict[str, Any]:
        return self._expect_success(self.session.post(
            self._research_url(research_id, "/keycloak-grants"),
            {"principal_ref": principal_ref, "scopes": scopes,
             "target_kind": "report" if report_id else "research", "report_id": report_id},
        ))

    def get_research(self, research_id: str) -> dict[str, Any]:
        return self._expect_success(self.session.get(self._research_url(research_id)))

    def update_research(
        self, research_id: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        return self._expect_success(self.session.patch(
            self._research_url(research_id), payload,
        ))

    def remove_research(self, research_id: str) -> dict[str, Any]:
        data = self._expect_success(self.session.delete(
            self._research_url(research_id),
        ))
        return dict(data.get("research") or {})

    def add_research_member(
        self, research_id: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        data = self._expect_success(self.session.post(
            self._research_url(research_id, "/members"), payload,
        ))
        return dict(data.get("member") or {})

    def create_research_workspace(
        self, research_id: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        data = self._expect_success(self.session.post(
            self._research_url(research_id, "/workspaces"), payload,
        ))
        return dict(data.get("workspace") or {})

    def register_research_report(
        self, research_id: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        data = self._expect_success(self.session.post(
            self._research_url(research_id, "/reports"), payload,
        ))
        return dict(data.get("report") or {})

    def create_research_report(
        self, research_id: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        data = self._expect_success(self.session.post(
            self._research_url(research_id, "/reports"), payload,
        ))
        return dict(data.get("report") or {})

    def remove_research_report(
        self, research_id: str, report_id: str,
    ) -> dict[str, Any]:
        target = quote(str(report_id or "").strip(), safe="")
        data = self._expect_success(self.session.delete(
            self._research_url(research_id, f"/reports/{target}"),
        ))
        return dict(data.get("report") or {})

    def remove_research_member(
        self, research_id: str, profile_ref: str, *, principal_ref: str | None = None,
    ) -> dict[str, Any]:
        target = quote(str(profile_ref or "").strip(), safe="")
        data = self._expect_success(self.session.delete(
            self._research_url(research_id, f"/members/{target}"),
            **({"query": {"principal_ref": principal_ref}} if principal_ref else {}),
        ))
        return dict(data.get("member") or {})

    def update_research_report(
        self, research_id: str, report_id: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        target = quote(str(report_id or "").strip(), safe="")
        data = self._expect_success(self.session.patch(
            self._research_url(research_id, f"/reports/{target}"), payload,
        ))
        return dict(data.get("report") or {})

    def link_research_evidence(
        self, research_id: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        data = self._expect_success(self.session.post(
            self._research_url(research_id, "/evidence"), payload,
        ))
        return dict(data.get("evidence_link") or {})

    def list_research_reports(
        self, *, scope: str = "all", include_archived: bool = False,
    ) -> dict[str, Any]:
        """Read Research > Reports from the canonical Research catalog."""
        selected = str(scope or "all").strip() or "all"
        if selected not in {"all", "mine", "shared", "subordinates"}:
            raise ValueError("research report scope is invalid")
        query = {"scope": selected}
        if include_archived:
            query["include_archived"] = "1"
        return self._expect_success(self.session.get(
            "/api/research/reports", query=query,
        ))

    def research_manifest(self, research_id: str) -> dict[str, Any]:
        data = self._expect_success(self.session.get(
            self._research_url(research_id, "/manifest"),
        ))
        return dict(data.get("manifest") or {})

    def collaboration_branches(self, research_id: str) -> dict[str, Any]:
        """List every branch authored by the report's creator group (group A).

        Any reader (group B) may list them.  Returns the catalog
        ``/collaboration-branches`` payload.
        """
        return dict(self._expect_success(self.session.get(
            self._research_url(research_id, "/collaboration-branches"),
        )) or {})

    @staticmethod
    def _report_branches_url(report_id: str) -> str:
        return '/api/research/reports/' + quote(report_id, safe='') + '/branches'

    def report_branch_status(self, report_id: str) -> dict[str, Any]:
        return self._expect_success(self.session.get(self._report_branches_url(report_id)))

    def reserve_report_branch(self, report_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._expect_success(self.session.post(self._report_branches_url(report_id), payload))

    def publish_report_branch(self, report_id: str, branch_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        path = self._report_branches_url(report_id) + '/' + quote(branch_id, safe='') + '/publish'
        return self._expect_success(self.session.post(path, payload))

    def read_publication_branch(
        self, publication_id: str, *, chapter_id: str = "", research_id: str = '', report_id: str = '',
        generation: int | None = None, projection_hash: str = '', server_id: str = '',
    ) -> dict[str, Any]:
        """Read an authorized branch through the existing federated adapter.

        The publication may originate on a client or any server. Do not infer
        a local Profile path from its identity or collapse offline into absent.
        """
        import re
        if chapter_id and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,256}", chapter_id):
            raise ValueError("chapter_id is invalid")
        if re.fullmatch(r'p-[0-9a-f]{64}', publication_id):
            from .release.research_reporting.couchdb_branch_publication import read_registered_branch
            return read_registered_branch(self, publication_id, research_id=research_id, report_id=report_id,
                generation=generation, projection_hash=projection_hash, server_id=server_id, chapter_id=chapter_id)
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", publication_id):
            raise ValueError("publication_id is invalid")
        suffix = f"chapters/{chapter_id}" if chapter_id else "index"
        return dict(self._expect_success(self.session.get(
            f"/api/public-research/{publication_id}/{suffix}",
        )) or {})

    def read_server_branch(
        self,
        *,
        target_ref: str,
        profile_id: str,
        report_workspace_id: str,
        branch_id: str,
    ) -> dict[str, Any]:
        """Read one creator branch resolved against the creator's workspace."""
        query = {
            "target_ref": target_ref,
            "profile_id": profile_id,
            "report_workspace_id": report_workspace_id,
            "branch_id": branch_id,
        }
        return dict(self._expect_success(self.session.get(
            "/api/server-research/branch", query=query,
        )) or {})

    def research_report_catalog(self, *, scope: str) -> dict[str, Any]:
        """Backward-compatible method name using the canonical API."""
        return self.list_research_reports(scope=scope)

    def profile_directory(
        self,
        *,
        scope: str = "mine",
        query: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """Read the bounded Research > Profiles directory projection."""
        return self._expect_success(self.session.get(
            "/api/client/profile-directory",
            query={
                "scope": scope,
                "query": query,
                "page": page,
                "page_size": page_size,
            },
        ))

    def get_direct_trial_plan(self, trial_plan_ref: str) -> dict[str, Any]:
        digest = str(trial_plan_ref).removeprefix("trial-plan:sha256:")
        data = self._expect_success(
            self.session.get(f"/api/trial-plans/direct/{digest}")
        )
        return dict(data.get("trial_plan") or {})

    def validate_external_factor_artifact(
        self,
        manifest_path: str,
    ) -> dict[str, Any]:
        data = self._expect_success(self.session.post(
            "/api/external-factor-artifacts/validate",
            {"manifest_path": manifest_path},
        ))
        return dict(data.get("artifact") or {})
