# Approved local Run identity propagation retry

Fix commit `84812d86f25013e2f6608f29aba982efe0067eb7` adds the existing
`delegated_user_token` argument at two same-host Run call sites: capability
preview and submission. The approved loopback gateway passes the original Bearer;
the business backend independently runs its existing Keycloak/session/admission
checks and JobRepository persists verified issuer/subject under the unchanged
owner guard. Remote calls receive no local Bearer. No realm, permission,
identity assertion, owner field manufacture or authentication bypass is added.
This supersedes the pause described in the earlier owner-control audit only
within the user's explicitly approved ordinary flow repair/isolated test scope.

Local normal hooks passed216 tests in48.16s; four focused positives also passed.
The provider fixture proves normal gateway/header/backend/owner persistence,
not live Keycloak/Linux E2E. No native build, pull, data migration or production.

## Transfer

New archive, separate from its extracted sibling directory:
`.artifacts/acceptance/443-leomax-local-run-identity-fix-20261203.tar.gz`
(51,504 bytes, expanded218,639 bytes).

- Archive SHA256: `dc41eee48d7402291d2bcfefa9306970aa50bb09fcd2610f938a7002cc95b3f1`
- Manifest SHA256: `5994ae9c53bf8cfe7773d1aa9913c84cbdd7d488fa15be0cbbf3507035a5a70d`
- Runner SHA256: `08566c6888d7f3eeef389ed0b786ff9dab1d61028e18b3ddcd9563c0b231cc4e`

Keep archive and extraction as counted siblings under
`C:\Users\22805\Acceptance`. Do not put them in the sealed v2 directory. Verify
these independent hashes, enter the new extraction directory, and use its
`RUN.md` PowerShell commands. They discover the exact previous result by SHA
`50c873723919b72761d19ddcd3ae4dfc35f90c53a931d44dd5ec078d34388669`,
then run `python -B ... --preflight-only` and one controlled actual attempt.
Preflight must pass first; do not run concurrently with a coordinator attempt.
All earlier evidence and archives remain in cumulative accounting.

Original v2 manifest/archive and all1750 payload files were reverified unchanged.
The existing three source-file readonly overlays retain prior Run-source fixes;
only the two argument lines changed in this repair. All target files already
exist in original v2. Exact overlay hashes are in the new manifest. The same
immutable runtime and admitted Keycloak/RabbitMQ/CouchDB images are reused.

## Original limits and required actual proof

Cumulative peak3897714181 bytes is inherited, never reset. Original4GiB cap,
256MiB reserve and5808MiB total memory remain. Before the new270143-byte
archive+expanded packet, headroom after reserve is128817659 bytes. Actual counted
root sampling plus existing64MiB prospective guard still decides admission.
All readonly, no-swap, no external network/ports, no production registration and
zero-order checks remain. Insufficient measured headroom must stop the attempt.

The actual retry must show normal authenticated Run202, real queued Rust Job,
central immutable artifacts, owned CouchDB restart and independent authenticated
hash readback, or preserve the next exact failed phase and cleanup evidence.
This Mac cannot execute LeoMax Docker; no live Linux pass is claimed by this
package verification. No new credential approval request or production access
is introduced. See [local integrity evidence](../audits/443-local-run-token-propagation-2026-12-03.json).


## Online resume verification (2026-12-03)

The newly relayed `tr443-managed-job-35cbb0319f` failure is byte-identical to the
previous receipt above, not a new failure of the identity repair. It used
`5fb6b09022ae`, whereas the existing repair is `84812d86f`. The safe original
trace records the intentional verified-owner guard before SQLite is opened;
no chmod, owner-guard edit or new authentication implementation is appropriate.

On checkout `49f011516`, all9 manifest payload hashes, all10 archive member
hashes, the independently pinned archive/manifest/runner hashes, exact prior
failure receipt and all3 source overlays were reverified; overlay files still
match the current checkout. Focused positive identity/managed-chain tests:
21 passed in0.57s. No new archive, source patch or native build was made. See
[resume evidence](../audits/443-leomax-identity-resume-2026-12-03.json).

Coordinator: first look for this exact existing archive/extraction on LeoMax.
Reuse if already present and independently hash-matching; otherwise transfer
only the51,504-byte archive, keeping it and extraction separate. Use the existing
`RUN.md` commands above, with `python -B`, input preflight first, then one actual
attempt. Do not substitute the current unrelated source-task tree into sealed
v2. The protected target remains a real synthetic non-Bar Alpha/Rust Job through
normal `/api/runs`, not the later offline source-task acceptance fixture.

Because all previous owned containers were removed, normal service readiness,
fresh authentication and owner admission must occur again before submission;
these are required prerequisites, not repeat image downloads/builds or separate
qualification experiments. No independent phase1/factor/AMQP/Keycloak acceptance
suite needs rerunning. Keep the existing strict checks in the runner.

Use the inherited peak3,897,714,181B, original4GiB cap/256MiB reserve/5808MiB
memory. If the packet is not already included, archive+extraction add at most
270,143B; before new runtime state that leaves128,547,516B after reserve at that
historical peak. Do not double-charge an already counted packet or reset the
baseline. Actual full-root and free-space admission plus the original64MiB
prospective guard remain decisive; stop if insufficient. No additional images,
market data, wheels or sources are needed. Preserve the next raw result and
safe stage/trace diagnostics whether the actual attempt passes or fails.
