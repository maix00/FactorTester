# #443 — CouchDB collaboration and current React behavior

Base `01793d513`; task branch `fix/issue-443-nautilus-bridge`. Fresh fetch confirms
`origin/feat=68a9b142085ac96c65203084b1dcd5583fc27c62` is still an ancestor;
no shared branch, production deployment or #454 worktree was changed.

## Result and scope

The normal complete pre-commit gate at **db964a9cd** passed **6506 Python cases,
11 existing skips, zero failures/errors**, in 875.70 s, followed by the normal
JavaScript gate. All original **141** failure IDs remain in the classification;
the last 28 now pass. No effective coverage was removed and no test gate was
bypassed. All 78 original Manager HTTP test functions remain (88 parametrized
cases). The two retired frontend wrapper IDs remain and exercise actual React
replacements, rather than deleted IIFE files or unrelated smoke tests.

The final normal pre-push gate at **7a1e9f58a**, including both subsequent defensive
fixes, passed **6509 cases / 11 existing skips / zero failures/errors**, in695.87s;
JavaScript passed and `origin/fix/issue-443-nautilus-bridge` was published normally.
This is the repository's local full gate, not a GitHub Actions run (no workflow is
configured). It is not yet a combined #454 or production acceptance.

## Functionality migrated

- Registered report branch upload, fork and independent republication now use
  the current Research CouchDB publish/read API, with explicit source routing,
  a frozen generation/projection hash and committed-version ancestry. Candidate
  but uncommitted versions cannot satisfy a read. HEAD advances do not silently
  retarget a fork. Metadata walks and individual byte reads have explicit budgets.
- Typed `couchdb_publish` operations reuse the existing publication outbox. A
  lost successful reply resumes the frozen operation, persists the receipt and
  completes the existing branch CAS before acknowledging. Older clients reject
  an unknown operation kind rather than sending it to the retired writer.
- General publication still requires write/share. A collaborator publishes only
  through its actually registered branch and current Profile-write/report-write
  policy. No collaborator share-administration grant or legacy ACL fallback was
  added. Normal read denial, grant revocation and registered-owner checks remain.
- Manager HTTP fixtures now use normal PKCE/OIDC session paths, current UMA report
  resources, the actual visitor policy and React shell. Only external identity
  transport is synthetic. Real loopback HTTP, current catalog and owner policy
  are exercised. Actual Couch transport here is a fixture, not a new live-server
  proof. Stable verified reader identity now reaches the existing authorized
  byte-access adapter; browser bearer tokens are not forwarded to arbitrary sources.
- React report reading checks only the directory every five seconds, deduplicates
  concurrent reads, avoids unchanged-revision chapter reloads, pauses parked/hidden
  pages, resumes on focus, retries failed revisions and removes listeners/timers
  on disposal. It retains only the selected chapter and bounded resources.
- Current plan authoring uses a schema/export/validate/import adapter and the
  existing issued-workspace applications/acknowledgment protocol. Background
  applications stage until activation/import; no save or Run is started. Closed,
  stale, invalid-JSON or changed-schema targets cannot be silently overwritten.
  Derived execution resolution cannot be edited and is invalidated after a valid
  draft edit. Lost acknowledgments are idempotent only in the same live principal/
  workspace and with the identical result.

## Defensive follow-up and evidence limits

The first 204-case Manager commit attempt observed a revoked capability returning
422 rather than 403; a single-case replay and the same joint 204-case replay
passed. The original log is retained. A separate deterministic real-SQLite
interleaving then proved a masking path: another completed read can win between
lifecycle inspection and recording FAILED/RETRY_WAIT. Its ValueError replaced the
original PermissionError. **5c3a307a4** respects the winning terminal state while
retaining nonterminal transition errors. Both attempt/request interleavings failed
before the fix and pass afterward; 32 focused cases and its normal 118-case gate
pass. This proves the path, not the unrecorded scheduling of the first failure.

**cbc047060** additionally revalidates a background draft against the current
adapter before import. A schema change produces a failed application and keeps
the original editable draft; it does not crash the page. Its new regression failed
before the fix and passes afterward; normal frontend gate: 13 cases.

The pinned Nautilus extension was reused (4.201 s receipt); no Rust/wheel rebuild,
rc10 retry, production mutation, real order or node registration occurred. Sampled
pytest RSS reached about 929 MiB; this is sparse process observation, not a measured
peak or whole-system/browser performance budget proof.

## Rendered QA

Browser plugin/skill is not available in this session; used the repository's
GTHT Playwright and installed Chrome. Target flow: current React reader loads a
bound report, parks/resumes, retries the same generation and disposes; current plan
adapter receives a staged draft, imports on focus and rejects stale/invalid input.
Only synthetic local inputs and temporary loopback HTTP were used.

| Check | Observed result |
| --- | --- |
| Page identity / meaningful render | Temporary 127.0.0.1 URL and TradeResearch title; selected chapter / plan controls rendered |
| Runtime and console | No page errors or console warnings/errors in the two new browser regressions |
| Interaction | Inactive reader made no focus read; selected c2 survived updates; same-generation recovery worked; unmounted reader stopped |
| Draft application | Background DOM stayed unchanged until activation; acknowledgment stayed queued; stale/schema-invalid values did not overwrite |
| Responsive / screenshot | Reader 1440×900 and 390×900, no horizontal overflow; plan adapter 1280×800 |

Retained screenshots: ignored acceptance directory
`.artifacts/acceptance/443-couch-react-slice-20261204/screenshots/`.
The plan screenshot is an adapter harness, not a whole settings-page visual audit.
No authenticated production UI or real-network latency/p95 claim is made.

## Fixed dependency source retrieval

Normal `git fetch --no-tags origin <pinned SHA>` succeeded from both configured
GitHub forks: Alpha `1e88eda062556fbb415c253bf5ecc0d863088569` and Nautilus
`850675772f632ceeb7f81dd7a42f645bff72e270`. FETCH_HEAD independently matches each
pin. Remote task branch tips do not currently name these commits, but that alone
was not proof that the objects were missing. No dependency branch was pushed,
rewritten or moved by that verification. Under the later explicit dependency
publication authorization, Alpha was fast-forwarded from78008d8 to1e88eda on
`codex/issue-443-factor-api`; Nautilus8506757 is now anchored by the new own-fork
`codex/issue-443-trading-rules-latest` branch. No upstream or stable ref changed.

## Still open

The generic `publication publish` CLI retains a retired legacy write call; this
slice migrates registered branch collaboration, not every publication command.
Current Couch authoring admission remains 8 MiB, whereas the old bundle path
accepted up to 64 MiB. The remaining larger-bundle transfer must reuse the existing
chunk/object channel without truncating content or restoring a second authority.
Authorized opaque historical readers remain intentionally available.

Current React panels are always mounted. The shared document container tests
park/restore without retaining DOM, but no automatic cold-eviction or cross-refresh
unsaved-draft persistence is claimed; explicit save/beforeunload remain in use.
rc10 execution is still constrained by its prior disk budget. None of these gaps
is hidden by the all-green regression result.

## Storage and rollback

After completed tests, six proven generated JS/CSS bundles from this slice's own
pytest 2908–2909 directories were removed: **12,080,294 bytes** logical size.
TSX sources, screenshots, fixtures, raw logs, data and native caches remain. An
older 19-file inventory had already disappeared through normal pytest retention
and is not counted as manual reclamation. No global prune or other-worktree
cleanup occurred. Paths and hashes are in the ignored cleanup receipt.

Rollback consists of reverting the named source commits together with their
compiled desktop/mobile bundles. No database schema or production state changed.
Typed outbox records are preserved; old clients must not replay the new operation
kind through a retired write route. Hashes, exact test IDs and raw log references
are in the companion JSON and the retained original failure classification.

## Authorized integration/deployment preparation

#454 is Done-by and clean at325ab3f6c. A read-only virtual merge found14 conflicts,
including its changes to an execution-node module retired by#443. Resolution drafts
are outside the worktree; no combined result is claimed yet. Authorized public
host preflight found application image a69d6bbaa7bfc4893da8199578ce0772b06da23d,
PostgreSQL and CouchDB running, root free9542860800B and data free22709305344B.
Root space is below the existing10GiB release admission. The apparent `current`
symlink field was not verified and is not a rollback target. No production source,
container, permission, network, volume or cache was modified by these checks.
