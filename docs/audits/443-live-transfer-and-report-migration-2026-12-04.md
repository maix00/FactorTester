# #443 live object-transfer and report contracts — 2026-12-04

Base `64490302a`, existing #443 task branch/worktree. No production, native
dependency, shared branch or #454 workspace changes.

## Implemented and checked

`4cdeccd73` migrates the three remaining object-transfer failures. A synthetic
Keycloak directory now creates the report through the actual ResearchCatalog,
registers the owner's Profile and supplies its production read-policy adapter.
The Manager uses normal verified sessions rather than an injected local session.
Both hash-bound object-store reads and staged upload promotion keep their original
byte/size/hash assertions. A distinct ungranted reader is denied.

The real loopback HTTP control and 7997 data-plane test now passes a stable identity
from the verified session to the production source transfer authorizer. The source
maps that stable identity back to the synthetic directory and evaluates its current
registered policies. It does not forward a browser token to the byte source.
The existing assertion that a client-supplied identity cannot override the verified
one remains. Additional positive/revocation coverage checks:

1. An authenticated but ungranted reader cannot obtain download access.
2. An explicit report `read`/`use` grant permits a byte-for-byte HTTP read.
3. Revoking that grant makes the previously issued data capability fail with 403.

No always-allow authorizer, legacy ACL oracle, authentication bypass or external
service is used. All 15 module tests pass; the normal hook repeats all 15.
The first fixture attempt used the Manager test helper's token alias, while the
synthetic policy transport knew only its canonical token. This correctly denied
the request. The test now uses that directory's actual canonical token; no runtime
policy was changed to accept unknown tokens. Failed diagnostic receipts remain.

`12ec78c5b` fixes two further original test failures. Dispatch probe creation first
proves rejection without a verified owner, then creates under an explicitly bound
synthetic identity and asserts the persisted issuer/subject as well as the sole
deployment/port outbox target. This is a local repository/outbox test, not a worker
or authenticated standalone CLI acceptance. Report publication retains idempotence
and one resource registration while distinguishing two branch HEADs, two immutable
versions and content bytes. Both modules pass all 22 tests in the normal hook.

## Current runtime versus remaining migration work

A bounded source search found no imports of `tools.testers.backtest` or
`tools.testers.single_factor` in current server/tools/web production files. That
negative search is not proof of complete feature equivalence or removal of every
historical reader. The old publication writer is still a **real remaining call**:

`collaboration.publish_local_branch` → `PublicResearchClient.publish` →
`sync_pending` → `_sync_operation` → POST `/api/research-publications/publish`.

Manager explicitly returns `legacy_research_publication_retired`/410 for that
write. Current supported publication is the Research-owned CouchDB endpoint,
`/api/research/{research_id}/reports/{report_id}/couchdb-publication`; local reports
have the distinct local publication authority. Existing native local publication
code already sends immutable authoring bundles and checks receipts. Branch
publication verification already understands formal CouchDB references.

The collaboration migration must bind the actual Research/report/branch, reuse
current publication authority, preserve authoring bundle integrity, frozen source
revision, grant/revocation and source routing, then exercise fork/edit/republication
over normal HTTP. Merely changing the old test to expect 410 would conceal this
missing function. No legacy writer or ACL fallback was restored in this slice.

The 25-case Manager module still combines retired password/local-session/DOM
fixtures with active content and routing assertions. These should be migrated
together with positive current OIDC, current registered report policy and current
React behavior, not reduced to blanket rejection tests. The account Job fixture
also has a concrete stale call signature: its `service_json` lambda does not accept
the current `delegated_user_token` keyword; `aggregate_account_jobs` catches that
TypeError and falls back to an empty projection. Its next fixture must retain the
exact requested token, owner scope, Job refs, ordering and one service read through
the current cross-server aggregation. No source authorization relaxation follows
from a test double's rejected keyword argument.

The two removed-IIFE wrappers retain real behavioral obligations documented in
the preceding Manager/SQLite audit. Current React workspace issuance and manual
report refresh are not automatically equivalent to background/cold application
and live index reconciliation. They remain unresolved until actual replacements
and corresponding lifecycle tests exist.

## Resource and release scope

The fixed installed native extension is reused. No rc10 build, retry, image pull,
production load, registration, trading order or budget increase occurs. The same full
GTHT suite is run at the two implementation commits before reporting the remaining
set. A non-green accumulated branch cannot be pushed around its normal gate.
Temporary test data is isolated by the repository's existing session bootstrap;
original receipts and fixed dependencies remain available for reproduction.

## Complete result and cleanup

At `12ec78c5b`, the unchanged full GTHT gate completed in **676.17 seconds**:
**6473 passed, 28 failed, 11 existing skipped, zero collection errors**. Every
failure belongs to the original 141-case set; no new failing ID exists. All five
original cases fixed above pass in this complete run. Unlike the preceding slice's
post-full set subtraction, 28 is now a complete-run result at the code snapshot.

Remaining modules: 25 cases in `test_worktree_flask_manager.py`, two removed-IIFE
wrappers in `test_workspace_assistance_behavior.py`, and one current collaboration
gap in `test_report_collaboration_http.py`. The exact IDs and retained raw-output
hashes are recorded in the classification and this slice's receipt JSON. No valid
coverage was removed, no skip added, no local hook bypassed and no push attempted
around the still-failing pre-push gate. No shared integration/deployment is claimed.

After the full process exited, 65 generated JS/CSS browser bundles from that run's
own pytest directory were removed, reclaiming **150,525,684 bytes** (logical size).
Every deleted bundle had its same-directory generated TSX source retained; hashes
and relative paths were saved first. Screenshots, test data, original receipts,
native dependencies, other worktrees and active files were untouched. No global
prune or failed rc10 rebuild was attempted.
