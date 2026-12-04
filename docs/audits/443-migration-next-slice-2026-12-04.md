# #443 migration failure triage and next slice — 2026-12-04

Scope base `7f2ce1baa`, same #443 worktree/branch. No other worktree, production,
identity policy, node registration, network, vendor pin or order was changed.

## Reproduction, with honest counts

The earlier complete suite collected before migration had **6332 passed,
138 failures, 3 errors, 11 skips**. All 141 failing/error node IDs were replayed
under `/opt/homebrew/Caskroom/miniconda/base/envs/GTHT/bin/python`, single
BLAS/OpenMP/Rayon threads, using the existing native extension:

1. First failure-set replay: **37 passed / 104 failed**, 74.56s.
2. After further API-fixture migrations: **54 passed / 87 failed**, 77.50s.
3. Three of those remaining failures were subsequently fixed in the complete
   Compose test modules: **10 passed**, including four daemon-free Compose
   render/settings checks. Set subtraction leaves **84 original cases pending**;
   this is not a third complete replay result or a green full-suite claim.

Every original case has category, baseline exception class, replay status and
priority in [the 141-case classification](443-migration-failure-classification-2026-12-04.json).
The two raw GTHT logs and hashes are retained under
`.artifacts/acceptance/443-migration-reproduction-20261204/`. An accidental
base-Python collection attempt was immediately rerun with GTHT; its separate
`wrong-runtime-pytest.log` is not regression evidence. No dependencies were
installed into base Python.

One unchanged case (`test_factor_workspace::test_source_save_survives_unavailable_optional_workspace`)
passes in isolation despite failing in the complete baseline. Its cause is
unresolved; do not count it as a code fix or assert the whole module is stable.
All observed failures predate this slice. Focused checks of changed code pass;
absence of new full-suite regressions has not been demonstrated.

## Implemented replacements, without deleting cases

| Slice | Actual replacement | Evidence |
| --- | --- | --- |
| Five Excel checks | Temporary cached MAIN with 1380 deterministic rows, declared 345-Bar synthetic trading day, and two distinct product price streams. Input/output paths belong to pytest. No WPS/Excel cache or personal A.xlsx required. | Full calc group **17 passed**, including absent-source subprocess/import regression. |
| Shift and rolling audit computation | Four roots share one prepared Alpha native batch. Remove direct HostRollingOp/context execution and redundant signal pre-evaluation. Native failure propagates instead of producing empty BACKEND columns. | Independent pandas formulas for 10min/5Bar/1day/1d30min, both operations; two failure-propagation tests. |
| Rolling policy | Explicit half-window min_periods in this historical audit, matching its Excel formulas. Alpha's full-window/NaN default remains unchanged. | Same numeric/formula and initial-NaN checks; no global operator change. |
| Real source loading | Manual audit product factory imports LocalCNFutures only on explicit invocation. Synthetic fixtures never import a real price installation. | Whole calc group passes with `GTHT_SOURCE_DATA_DIR_LOCALCNFUTURES` pointing to a missing directory. |
| Eight retired IIFE report harnesses | Current React ReportBranchReader: disclosure for expensive leaves, 20-row pagination over 2000 rows, one retained chapter, stale response rejection, local/Manager source seam, rich references and recorded federated Job routing. | **8 passed** with real Chrome/Playwright and TS model contracts. Desktop1280/mobile390 table bounds; page errors checked. No UI production code changed. |
| Removed local account-store injection | Tests consume current Keycloak directory read projections. Existing own/direct-child/peer assertions remain; production permission code unchanged. | Factor-detail/catalog offline modules **17 passed**; combined selector/report hook **104 passed**. |
| Remaining Profile/FactorParam mock ownership | Patch actual directory/library owner services instead of removed re-exports. Synthetic request identity only inside unit tests, no real login or permission changes. | Profile/resolver/current call-signature modules **63 passed** (includes Agent route positive and negative permission cases). |
| Optional market service | Inspect explicit `compose.market.yaml`, assert base execution has no market service, retain node-local settings/cache/entrypoint contracts. | Two complete contract modules6 + offline render/settings4 = **10 passed**. No container startup. |

Existing real read-only T/TL IC formula/full-hash evidence remains separate in
`443-ic-batch-retirement-real-2026-12-04.json`. Synthetic worksheet checks are
not original historical Job/trading replay equivalence. Existing absent
attachments stay absent. No test case was removed or skipped to obtain passes.

## Remaining work, ordered by actual dependency

**P0 — normal identity/resource fixtures, then current Manager HTTP contracts.**
The pending Manager, artifact-transfer, publication and collaboration tests
include retired password/device login expectations, missing verified Job owner
setup, disabled synthetic Keycloak Research creation and ordinary401/403/410
responses. These are not evidence that authorization should be weakened.
Migrate fixtures to a legitimate synthetic Keycloak creator/reader, real owner
subject+issuer/resource registration and normal public API admission; then
repeat positive submission, artifact/hash and independent owner readback.
Retired routes should have retirement checks plus an equivalent current route
case, not revived password paths or arbitrary session mocks. Keep denial,
revocation, remote-token and owner boundaries intact.

**P1 — remaining UI/test-call migrations and observable behavior gaps.**
Two workspace wrappers still reference removed JS harnesses; reuse the current
AssistantWorkspaceSession/React report-sync contracts, not reconstructed IIFE
modules. Research-sharing browser cases currently fail text/UI assertions;
compare rendered current actions and actual request behavior before changing
copy or reducing assertions. Catalog refresh handler tests omit a new required
route mixin. Remaining Agent/analysis signature mismatches fixed in this slice
illustrate the needed caller-owned fixture migration, not permissive runtime
fallbacks.

**P1 — resource/integrity contracts requiring source review.**
The SQLite factory guard reports six production modules outside the shared
connection factory, including identity/research-related storage. Reproduce and
inspect their close/transaction behavior; the static failure is not itself a
measured leak. Fix through the existing factory if incompatible, then run
resource lifecycle and affected storage tests. Dispatch, source/server access,
protocol and release metadata assertions also need current-contract comparison.
These unreviewed baseline cases are not classified as harmless or deleted.

**P2 — unrelated document/release wording assumptions.**
For example, the infrastructure-skill test pins a literal CLI-skill name that
current instructions no longer require. Update the actual semantic boundary
check separately; do not rewrite permissions to satisfy old wording. The JSON
lists all remaining modules and exact reproducible node IDs.

## Upstream and publication status

The complete18-commit/70-file fork assessment and source-level comparison are
[recorded separately](443-nautilus-rc10-assessment-2026-12-04.md).
Current native semantic tests: **177 passed**. Candidate rc10 is not built or
qualified, and its volume-sensitive fill model is not equivalent to a hard
Bar participation budget. ADR162 now requires full merge-base delta and public
visibility checks at retirement/dependency/release checkpoints; it does not
pin future updates to this candidate.

Five normal local implementation commits completed in this slice, with normal
hooks; no bypass. New remote #443 branch preflight selects FULL for the
1270-plus-commit accumulated branch. The full gate is demonstrably non-green,
so no remote push, merge or deployment is claimed or attempted. Publishing only
this turn's few changes would misrepresent its dependencies; retain the exact
worktree and fix the recorded prerequisites. Rollback uses normal reverts of
this slice's owned commits; no source data or schema rollback is required.

## Verified creator/artifact/export slice and complete rerun

Four normal-hook commits following scope base `828d8454a`:

- `9920db02a`: current Research creator, resource creation, real scoped grant
  manager and revocation transport fixture; owner/editor/reader collaboration
  keeps all original functional checks. Catalog route handler uses the actual
  Manager mixins instead of a partial handler missing current dispatch methods.
- `8f4d26c6f`: artifact Job creation uses verified creators and live Manager
  admission metadata. Explicit public artifact access and protected/no-session
  refusal remain separate. No cached local session table restores authority.
- `22d1420b6`: retired publish/settings writes return 410 without reading a body;
  sync keeps role/profile checks. Current scoped report routes and positive
  creator/grant/download coverage are selected with the retirement assertions.
- `89035f5b1`: export uses `ResearchCatalog.can_read_publication`, matching runtime
  configuration. Original Markdown/provenance and PDF 501 checks remain; a new
  reader case proves read without use cannot download, read/use can download,
  and revoking use immediately refuses. Module 11 passed; normal hook 93 passed.
  The first commit attempt correctly stopped on an outdated selector expectation;
  that expectation was updated to include the new export dependency, then the
  unmodified hook passed. No hook was bypassed.

At `22d1420b6`, the complete `scripts/test.sh` rerun with existing native extension
and one BLAS/OpenMP/Rayon thread completed in 626.71s: **6425 passed, 62 failed,
11 skipped, zero collection errors**. All 62 failures belong to the original
141-case baseline; there are no additional failing node IDs. Thus 79 original
cases now pass in the complete suite. The two export failures subsequently pass
in their complete module/hook; subtraction leaves 60 original cases pending,
but **there is no second post-export full-suite result**.

The complete JS suite also passes all 14 script groups; `web/app` typecheck and
all 251 Web unit tests pass. These are not browser visual acceptance. Raw logs
and their hashes are retained under
`.artifacts/acceptance/443-owner-fixture-full-20261204/`; the updated 141-case JSON
records exact failing IDs, pending modules and the full-suite log SHA-256.

Remaining work, in order:

1. Migrate current Manager identity/admission fixtures and report/history readers
   to legitimate creator/resources and current routes. Most remaining failures
   are in Manager route fixtures, but each requires semantic review, not a blanket
   expectation rewrite. Preserve denial and owner scope checks.
2. Resolve the real SQLite connection-lifecycle guard: direct connections remain
   in current identity migration readers, product tree cache, dispatch audit and
   local research catalog. Review read-only URI/closing behavior individually.
3. Reproduce real mobile account layout and remaining research/account page
   browser failures; use shared UI and current API behavior. Do not treat the
   green Web unit suite as rendered-layout proof.
4. Fix/reproduce the optional-workspace warning case: it passes isolated but
   fails in full execution. Preserve source-save durability and determine the
   ordering/logging cause before counting it as fixed.
5. Continue the isolated upstream qualification above while keeping the tested
   fork until matching, accounting, archive and bounded replay are equivalent.

Normal push remains blocked by the non-green complete accumulated branch. No
push, shared-branch integration, production deployment, identity policy change,
node registration, real order or #454 edit occurred in this slice. Rollback of
these task commits is independent of vendor/runtime artifacts; candidate local
commit can be dropped independently without changing the app gitlink.
