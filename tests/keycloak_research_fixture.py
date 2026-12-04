"""Synthetic Keycloak transport for current Research/Report integration tests.

Uses production authorization, verified request identity and GrantManager.
Only the external resource/policy transport is replaced. No historical ACL
oracle, permissive authorizer, real credential or live realm is involved.
"""
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

from server.identity.keycloak_authorization import (
    keycloak_resource_name, keycloak_resource_uri,
)
from server.identity.keycloak_research import (
    KeycloakResearchAuthorization, KeycloakResearchGrantManager,
)
from server.identity.request_context import bind_verified_identity, identity_request
from server.manager.services.research_catalog import ResearchCatalog


class ResearchIdentityFixture:
    issuer = "https://identity.example/realms/isolated-research"

    def __init__(self, usernames):
        self.users = {name: {"id": f"subject-{index}", "username": name, "enabled": True,
                            "attributes": {"tr_identity_id": [f"stable-{index}"]}}
                      for index, name in enumerate(usernames)}
        self.sessions = {f"synthetic-token-{index}": {
            "username": name, "keycloak_subject": user["id"],
            "keycloak_issuer": self.issuer, "tr_identity_id": user["attributes"]["tr_identity_id"][0],
        } for index, (name, user) in enumerate(self.users.items())}
        self.resources, self.policies = {}, {}
        self.authorization = KeycloakResearchAuthorization(authorize_many=self.decisions)
        self.manager = KeycloakResearchGrantManager(
            may_share=self.permitted,
            settings_provider=lambda: {"issuer": self.issuer},
            token_provider=lambda settings: "synthetic-pat", request=self.request,
            user_provider=lambda subject: next(user for user in self.users.values() if user["id"] == subject),
            user_by_identity=lambda stable: next(user for user in self.users.values() if user["attributes"]["tr_identity_id"] == [stable]),
            ensure_resource=self.ensure_resource, delete_resource=self.delete_resource,
            clear_cache=lambda: None,
        )

    @contextmanager
    def as_user(self, name):
        token, session = next((token, session) for token, session in self.sessions.items() if session["username"] == name)
        with identity_request():
            bind_verified_identity(token, session)
            yield

    def catalog(self, path):
        return ResearchCatalog(path, research_authorizer=self.authorization,
                               profile_authorizer=self.authorization,
                               profile_grant_manager=self.manager,
                               profile_identity_resolver=self.resolve_user)

    def resolve_user(self, username):
        user = self.users[username]
        return {"identity_id": user["attributes"]["tr_identity_id"][0], "subject": user["id"]}

    def ensure_resource(self, *, resource_type, resource_ref, owner_subject,
                        owner_scopes=None, creation_intent=None, **options):
        key = (resource_type, resource_ref)
        if key in self.resources:
            resource = self.resources[key]
            assert resource["attributes"]["traderesearch_owner_subject"] == [owner_subject]
            return resource["_id"]
        assert any(user["id"] == owner_subject for user in self.users.values())
        resource = {"_id": f"resource-{len(self.resources)}", "name": keycloak_resource_name(*key),
                    "uris": [keycloak_resource_uri(*key)],
                    "attributes": {"traderesearch_owner_subject": [owner_subject]},
                    "owner_scopes": tuple(owner_scopes) if owner_scopes is not None else ("read", "write", "manage", "publish", "delete", "share", "use")}
        self.resources[key] = resource
        return resource["_id"]

    def delete_resource(self, *, resource_type, resource_ref, owner_subject):
        resource = self.resources[(resource_type, resource_ref)]
        assert resource["attributes"]["traderesearch_owner_subject"] == [owner_subject]
        del self.resources[(resource_type, resource_ref)]

    def request(self, settings, token, method, path, payload=None):
        assert settings["issuer"] == self.issuer and token == "synthetic-pat"
        parsed = urlsplit(path)
        if method == "GET" and parsed.path == "resource_set":
            name = parse_qs(parsed.query)["name"][0]
            return 200, [row for row in self.resources.values() if row["name"] == name], ""
        if method == "GET" and parsed.path == "uma-policy":
            query = parse_qs(parsed.query)
            rows = [row for row in self.policies.values() if row["resource"] == query["resource"][0]]
            start, size = int(query["first"][0]), int(query["max"][0])
            return 200, rows[start:start + size], ""
        if parsed.path.startswith("uma-policy/"):
            key = parsed.path.split("/", 1)[1]
            if method == "POST":
                policy_id = f"policy-{len(self.policies)}"
                self.policies[policy_id] = {**payload, "id": policy_id, "resource": key}
                return 201, {}, ""
            if method == "PUT":
                resource = self.policies[key]["resource"]
                self.policies[key] = {**payload, "id": key, "resource": resource}
                return 204, {}, ""
            if method == "DELETE":
                del self.policies[key]
                return 204, {}, ""
        raise AssertionError(f"unexpected synthetic Keycloak transport: {method} {path}")

    def permitted(self, token, *, resource_type, resource_ref, scope):
        resource = self.resources.get((resource_type, resource_ref))
        return bool(resource and self._allows(token, resource, scope))

    def _allows(self, token, resource, scope):
        session = self.sessions.get(token)
        if not session:
            return False
        subject = session["keycloak_subject"]
        if resource["attributes"]["traderesearch_owner_subject"] == [subject] and scope in resource["owner_scopes"]:
            return True
        return any(row["resource"] == resource["_id"] and subject in row.get("users", [])
                   and scope in row.get("scopes", []) for row in self.policies.values())

    def decisions(self, token, *, permissions, **options):
        return {(uri, scope): any(uri in resource["uris"] and self._allows(token, resource, scope)
                                  for resource in self.resources.values())
                for uri, name, scope in permissions}

    def grant(self, *, actor, kind, ref, target, scopes):
        with self.as_user(actor):
            self.manager.set_user_grant(actor=actor, resource_type=kind, resource_ref=ref,
                                        source="explicit", scopes=scopes, **self.resolve_user(target))
