# #443 legacy retirement checkpoint — 2026-12-04

Base: `55232c47be7cbedf0b3da326c161bf9ef95157a1`. Implementation remains in
`fix/issue-443-nautilus-bridge`; no production operation or shared-branch merge.

## Actual execution and retirement order

| Domain | Current path | Retirement status / next condition |
| --- | --- | --- |
| Frontend | Manager `web_assets.py` allowlist → React `/app` → registry / surface / page components | `server/manager/web`, root templates, static/js and executable Flask page modules already absent. Do not delete artifact viewers or historical frozen configuration readers as if they were old pages. Existing retirement tests cover these boundaries; rendered UI is unchanged in this slice. |
| Backtest | registered RunSpec → research runner → Nautilus replay/catalog and Rust strategies | `tools/testers/backtest`, old backtest_runs service, tester_calc and Python policy engines already absent. Current historical fees/rules/catalog tests must remain. Old Job engine labels are stored historical data, not an alternate engine. |
| IC | dispatch/research_runners → jobs/ic_analysis/execution._compute_ic_groups → Alpha prepared/evaluate/release batch → collect/result projection | Current typed IC core/configuration/analysis graph is active functionality, not a retired framework. Its configuration migration readers and explicit diagnostic aliases remain for historical interpretation. |
| IC residual single-root entry | `analytics/factor_analysis/ic.run_ic_for_factor` | No production callers; only two Excel audit scripts and one lifecycle test. Migrate these callers first, verify native math and cleanup, then remove the entry. Completed in this slice. |

The executable call search is scoped to tracked Python under server/tools/tests.
No source caller remains for `run_ic_for_factor`. No operator implementation was
added: expression families still compose Alpha operators. Excel-only panel
capture now lives in `tests/calc/ic_audit.py`, using the same prepared native
batch primitives as Jobs; it is not a second production scheduler. The two
Excel scripts also stop pre-evaluating the signal individually: that redundant
call failed on adjusted data before the batch could resolve the adjustment.

## Equivalent checks and real input

Before deleting the entry, commit `e9c85f1ea` migrates the tests. Native tests
compare FE, forward returns and rank IC at delays 0/1 against independent
formulas; they also execute the real Job scheduler. Existing failure cleanup,
batch release, horizon/warmup and scratch-result tests remain.

The real read-only local T/TL check uses Jan 2 2024 09:31–10:00 Shanghai, 30
signal rows, 27 within-window two-minute open-to-open comparisons per product
and 30 rank-IC comparisons (including expected NaNs for constant cross-sections).
Input full hashes before/after agree. Receipt:
`443-ic-batch-retirement-real-2026-12-04.json`. This is a small IC semantic check,
not a complete trading replay, historical original-Job equivalence or a
performance percentile benchmark. No orders, source writes, copied market files
or native rebuilds.

## Validation limits

The initial full suite was launched before edits with GTHT, one BLAS/OpenMP/Rayon
thread and pinned installed native extensions reused. It already showed failures
before this slice. Its final result is recorded separately when available.

The first commit hook selected the entire manual calc directory for the newly
added helper. Three unrelated workbook generators failed because prerequisite
`test_2a/A.xlsx` was absent. The helper now has an explicit affected-test mapping
with a selector regression: native IC equivalence, production scheduler and
lifecycle. No test is disabled, and the complete-suite failures are not erased.
Corrected hook: **97 passed**. Post-removal targeted retirement checks initially
**39 passed**, before the final extra no-entry assertion.

Historical Job attachments that were already missing remain missing. These
checks do not invent original order/fill files or declare old/new trading
results equivalent without them. Reverting this slice's commits restores the
old test-only entry; no data rollback is required.

## Final checkpoint

Full baseline completed: **6332 passed, 138 failed, 11 skipped, 3 errors** in
684.60s. Safe per-module counts and raw log checksum are in
`443-migration-validation-2026-12-04.json`; original raw log is retained locally
under `.artifacts/acceptance/443-migration-baseline-20261204/pytest.log`.
This is the pre-edit collected suite, not a post-change full-green claim.

Post-change explicit IC Excel/native/lifecycle/retirement suite: **42 passed**,
including both real-data Excel tests that failed in the original baseline on
the redundant adjusted signal pre-evaluation. Historical configuration,
artifact reads, current IC graph tracer, Nautilus rules/fees/catalog: **94
passed**. All **14 frontend script groups** completed with exit 0.

One additional test migration fixes nine cache/recursion checks: patch the
actual `factor_library_service` owner of the locally imported overview builder,
rather than its retired resolver-module re-export. The three collection-time
fixture errors and six related failures are covered by **9 passed**. Runtime
ownership, access rules and resolver behavior remain unchanged.

Remaining full-suite failures include Manager/catalog/artifact-transfer,
profile/collaboration, publication/report rendering and manual Excel input
prerequisites. They have not been repaired by this slice. Do not infer the
absence of regressions across the entire 1270-commit unintegrated branch.
The new remote #443 branch does not exist; normal push preflight selects FULL.
Because that gate is non-green, no push or shared integration was attempted;
no hooks were bypassed. Resume with the recorded failing modules rather than
re-running or deleting already-retired engines.
