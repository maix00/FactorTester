# LeoMax central-report read: defensive review, 2026-12-03

Scope: existing receipt, source and stubbed local call inspection only. No new
network requests, permission changes, runtime patch or container attempt.

## Actual evidence

Receipt `.artifacts/acceptance/443-leomax-identity-retry-542b1dae8d.json`, SHA256
`01efb2d088b45780cc8a9bad277bd6899c177cc8a630df2d026e1b253f72fb0c`:
normal Run submission and actual AMQP/Rust/central publication completed, along
with the previous five prerequisites. The independent reader then received JSON
HTTP403 at GET `/api/reports/<report-ref>`. Cleanup succeeded, orders0,
production registration false, runtime peak893,227,008B, OOM/swap0. New historical
cumulative disk peak3,899,401,913B; original4GiB cap minus256MiB reserve leaves
127,129,927B before any new material. Never reset this baseline.

The previous identity transport repair is now **actually validated** through
submission/execution/publication. This is not a complete readback pass.

## Intended reader and policy

`managed_job_probe.reader()` obtains and verifies a fresh token and explicitly
compares its subject with `producer-complete.json` before any report request.
The failure was HTTP403, not that subject comparison. It therefore reached the
request with the same verified subject (producer and reader are distinct
processes). The producer's successful central writer registers its new report
resource through `ensure_keycloak_resource`, and `_ensure_owner_policy` confirms
the stable subject and scope policy. Default report owner scopes include `read`.
The intended private fixture reader is its own original owner, not an unrelated
principal needing a new grant.

Nevertheless, ownership strings alone are **not** an authorization decision.
The report routes deliberately require `keycloak_request_identity()` and an
uncached Keycloak `read` decision for the stored resource ID. A missing identity,
missing resource or negative decision returns403; Keycloak unavailable returns503.
Do not change these checks, restore/recreate revoked policy on read, add an owner
bypass or infer a live grant solely from the returned status. The receipt lacks
the actual UMA decision/header diagnostics, so no new live permission decision
is claimed by this review.

## Confirmed transport defect; proposed minimum correction

The allowlisted report document/attachment GET goes through
`JobProxyRoutesMixin._proxy_product_data_service`. Its local `route_request`
currently supplies the username but **not** `delegated_user_token`. The existing
local gateway accepts the original Bearer for independent backend verification;
the local Run path already uses that contract. A loopback principal is not a
verified Keycloak request identity.

A no-network stub invocation of the actual mixin method with an authenticated
fixture session, available original caller token and local report route captured
`token_forwarded=False`. No real authorization requests were sent. This proves
the missing argument; its contribution to the live403 remains to be verified.

Proposed change, **not applied in this review**: at that call only, supply the
existing `delegated_user_token=self._bearer_token()` keyword when method is GET,
the already allowlisted path starts with `/api/reports/` or
`/api/job-test-reports/`, and `not route.remote`. Keep all other operations and
remote transport unchanged. Continue existing independent token validation,
resource lookup and uncached UMA decision. No new roles or permissions required
for this transport correction; if a live negative grant is subsequently shown,
stop and obtain/use normal authorized access instead.

Proposed positive regression (before applying a runtime delta):

1. Use the existing ordinary positive session-provider and loopback gateway
   fixture; expose the actual report read authorization helper with one private
   stored resource. Its policy fixture approves only that verified owner's exact
   token/resource/read scope, representing an existing grant.
2. Exercise the actual Manager report GET mixin through the existing gateway to
   the Flask backend. Parameterize document, attachment list and selected blob,
   including the existing report alias. Assert original token reaches the normal
   backend verifier, the policy call still occurs, and the owned result is200.
3. With current code this positive owner read should fail from absent verified
   identity. With the proposed local argument it must pass without modifying
   the report authorization helper or substituting a local owner comparison.
4. Reuse existing remote-token transport contract tests; do not send real remote
   requests, add permission probes or create unrelated-user fixtures.

Existing focused local policy/transport contracts were rerun:3 passed in0.33s
(resource registration reuse, owner-scope preservation, positive existing local
Run token delivery). These do **not** test the unimplemented report correction
or establish a live UMA grant. No production/test source was edited this round.

## Why a reader-only retry is not currently reproducible

`managed_job_containers.keycloak_command` copies Keycloak into executable
`/tmp/keycloak` on a1GiB tmpfs and starts the imported dev realm there. The
original mounted realm directory is readonly import configuration, not a
persistent database. The runner records logs and removes owned containers;
there is no implemented Keycloak database export/backup. All owned containers
were removed in this receipt. The private CouchDB state is bind-mounted and
retained, but its matching live Keycloak resource/owner grants were ephemeral.

Without an independently verified retained realm database/snapshot from that
run, reimporting the same realm template does not restore its runtime resources,
grants or stable generated subjects. Do not set IDs from a report document,
recreate grants, rewrite the old report owner, or treat that as read-only resume.
No original Keycloak snapshot is proven present by the supplied receipt/code.

## Next minimum permitted decision

Preserve the seven actual passed stages; do not rerun them under this review.
First have the coordinator confirm whether the exact original runtime realm
snapshot exists among already owned evidence (no credential dump or scanning).
If it does, verify provenance and source versions, restore only that private
identity authority through its normal recovery procedure, and run one existing
fresh-token reader against the retained CouchDB after the reviewed local
transport correction. No worker/RabbitMQ/Rust recomputation is needed.

If it does not, an old-report reader-only continuation is unavailable. Options
require an explicit next-stage choice: a fresh authorized owner/report read test
with synthetic bytes through ordinary publication (separate proof, **not** the
original joined chain), or a new complete normal joined run that keeps identity
state alive through final read. The latter necessarily revisits service setup
and submission and conflicts with this round's instruction not to redo seven
stages; do not launch it implicitly. Neither option changes the old grant.

Any reader-only service graph would reuse existing Keycloak2560MiB,
CouchDB512MiB, runtime2048MiB and monitor32MiB =5152MiB, below5808MiB; omit the
RabbitMQ/worker when no Job is submitted. Reuse qualified images, readonly roots,
no external network/ports, original source overlays and bounds. Additional tiny
source delta must fit actual remaining127,129,927B after reserve and the existing
64MiB prospective guard; old receipts count. No image/native build or new market
copy. This review creates only this small Markdown file, not an execution pack.
