# LeoMax owned report read: reviewed correction and fresh-run proposal

Code `94bd40c12`; [original review](../audits/443-leomax-report-read-review-2026-12-03.md),
[exact packet/hashes/budget](../audits/443-leomax-report-read-fix-2026-12-03.json).
No Linux run has been launched for this correction.

## Correction and positive regression

Only the allowlisted **local** report GET call now supplies the existing caller
Bearer to the existing local gateway. It covers document, attachment listing,
attachment bytes and the report alias. Remote calls get no local token. No
Keycloak verifier, UMA resource/policy/read check, owner guard or report route
was changed. The backend still verifies the real token and performs an uncached
UMA decision; it does not authorize from the username header.

Before correction, six owned positive report requests in the local provider
fixture returned403; after correction, each passes200 and verifies that the
existing UMA decision actually runs for its exact token/resource/read scope.
The normal remote route fixture confirms no local token argument.28 focused
checks passed; normal commit hooks118 passed in2.36s. These are provider/policy
fixtures, not live Keycloak proof. The original seven actual passed stages and
all old packets remain untouched.

## Snapshot and existing-proof inspection

Existing **Mac-transferred** acceptance artifacts contain realm import templates
and separate identity receipts, but no original H2/MV database snapshot or
managed independent reader success.15 existing result receipts were inspected
for the completed central-reader stage; none had it. This was not a Windows
disk search. The actual runner's Keycloak runtime database was in its removed
tmpfs, and its implementation has no realm database export. The readonly import
template is not a runtime realm snapshot.

If the coordinator has an independently retained original realm database export,
verify that provenance before considering recovery. Otherwise a new realm must
not be presented as the old owner: no copied subject IDs, fabricated grants,
old-report owner changes or authorization recreation on read.

## Sealed candidate — prepare only

Archive:
`.artifacts/acceptance/443-leomax-report-read-fix-20261203.tar.gz`

- 51,777 bytes; SHA256 `b79cb739726767de79e53879c21c072ba27bc162529d4e78862c2fc239b79091`.
- Manifest SHA256 `05799b741c9a36c813880d38f7e9c6b1a14992af6f7cd126fd1866069fb79796`.
- Runner SHA256 `9d6f22143b28712383a2d1053993a5f9feabb1b6a0462b85e8fc90f7bf5c66c6`.
- Expanded219,409 bytes; all9 manifest payload files verified through the normal
  packet validator. The previous identity archive's hash remains unchanged.

Transfer only this small archive if preparing LeoMax. Keep archive and extraction
as separate counted siblings outside sealed v2; use `python -B`. New `RUN.md`
locates the original542b1dae8d receipt by exact SHA256
`01efb2d088b45780cc8a9bad277bd6899c177cc8a630df2d026e1b253f72fb0c` and inherits
its actual peak. First only run the printed `--preflight-only` command. It does
not start services or authorize execution. The full-run line is deliberately
commented, because this round authorizes correction/package preparation, not
self-starting a rerun.

## Proposed fresh isolated end-to-end run

Without the original runtime realm, the existing driver can create a **new**
private realm identity and same six-row synthetic source in fresh owned state,
then a new ordinary authorized `/api/runs` Job. Publication creates that new
owner's own resource and read policy through existing supported registration.
The original report, old grants and completed-stage evidence are not altered.
Keep the same new realm alive while the worker finishes; stop the worker/planner,
move only new owned local output aside, restart only its private CouchDB using
the same new volume, and read through the Manager with a fresh real token for
that same legitimately authorized new subject. Require the immutable manifest
and every attachment hash; zero orders, no production registration.

This necessarily revisits service readiness and normal submission for the NEW
Job. It is not a continuation of the old report and must not silently evade the
prior instruction not to rerun seven stages. Coordinator must explicitly arrange
this next complete attempt. No new Keycloak role, grant bypass, production access,
network exposure, image pull/build, native compile or resource increase is needed.
If Max's existing resumed-run authorization covers this fresh same-scope synthetic
attempt, no additional privilege/budget authorization is required; if it is
limited to old-state reader-only recovery, obtain Max's scope extension first.
No new execution was assumed or launched by this preparation task.

## Resource admission

Latest inherited cumulative peak3,899,401,913B. Original4GiB cap,
256MiB reserve,5808MiB memory and original free-space/local-input baselines stay
unchanged. New archive+extraction271,186B leave126,858,741B after reserve at that
peak, and59,749,877B after the original64MiB prospective guard. This is a
conservative estimate, not current LeoMax free space. Actual entire Acceptance
root accounting and Windows/Docker free-space samples decide startup; stop on
insufficient space. Preserve old failed receipts, manifests and archives.

Reuse the same admitted immutable images and existing limits:
Keycloak2560/RabbitMQ512/CouchDB512/runtime2048/monitor32MiB =5664MiB,2CPU,
no swap, readonly roots and no external network/ports. Container state/log
budgets and120s service/Job timeouts remain. Do not duplicate the13MiB source
snapshot or wheels; only3 existing application files are overlaid read-only.
No independent phase1/image/factor qualification suite needs repeating.

If approved, use the new packet's existing actual-run command once after
preflight. Preserve the new raw result and safe stage diagnostics on any
failure. Require the actual final `independent_owner_read_after_couch_restart_without_local_outputs`
stage before reporting whole-chain success. Revert by not applying this sibling
overlay; the original packets, source and seven-stage proof remain intact.

## Subsequent actual outcome

The new isolated synthetic run passed all8 stages, including independent owned
central read after CouchDB restart and removal of local output fallback. See
[verified evidence](../audits/443-leomax-full-chain-pass-2026-12-03.json) and
[execution-only next plan](leomax-execution-only-next.md). Earlier failures and
this packet's original preparation boundary remain historical records.
