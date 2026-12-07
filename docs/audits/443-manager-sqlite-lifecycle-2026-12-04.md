# #443 Manager policy and SQLite lifecycle — 2026-12-04

Base `c3f550005`, same #443 task worktree. No production, shared-branch,
native dependency, #454 workspace or source-data changes. This slice preserves
the existing authorization policy and migrates fixtures to its current interfaces.

## Committed changes

| Commit | Change | Normal hook evidence |
| --- | --- | --- |
| `551e20432` | Visitor catalog requests use the real visitor policy provider with a synthetic Keycloak client, including role revocation. Internal sources remain forbidden; public product records are filtered by authorized source IDs. Manual federation sync uses verified administrative identity instead of a local session injection. | 99 passed |
| `e46a347ba` | Close context-managed SQLite audit/snapshot connections and route six remaining consumers through the shared factory, preserving readonly mode, original five-second consumer timeouts, transactions and product-cache ownership. | 236 passed |
| `67403b263` | Profile agent catalog reads exercise the three canonical Manager routes. Retired publication settings return the explicit 410 contract and never fall through to the agent gateway. | 8 passed |
| `60ddf9786` | Correct the client catalog's factory import to its already packaged client-safe implementation; add standalone wheel coverage to the selector. | 238 passed |
| `d414c89bb` | Restore the pytest host's logging state after direct calls to the Tiger JSON-process entrypoint. Runtime SDK-log suppression remains unchanged. | 12 passed; exact predecessor replay 703 passed |

## Actual SQLite defect and compatibility

Before the fix, two focused regressions captured the actual connections used by
dispatch audit operations and the legacy authorization snapshot. Both connections
remained usable after their operations ended: Python's ordinary connection context
manager commits or rolls back, but does not close the connection. The same run had
14 product-page tests passing (2 failed, 14 passed, 0.34 seconds). This is local
functional evidence of a handle lifecycle defect, not a production memory profile.

The common factory already owns a closing connection subclass. Consumers now use
it rather than creating ordinary connections. Readonly URI construction escapes
literal `#`, `?` and Unicode filenames, requires the original file to exist and
refuses writes. Snapshot hashes retain tuple-based serialization. No authorization
tables are migrated, rewritten or deleted.

Product pages retain a single explicitly owned temporary **disk** database and
their existing cross-thread lock. The factory's explicit `None` target maps to
SQLite's unnamed temporary database, not `:memory:` or a new persistent filename.
Page-count/disk limits and the 2 MiB SQLite page cache remain unchanged; cache
eviction explicitly closes the owner connection. The local report catalog retains
its explicit close and file-mode policy. No cache/source data was discarded to
make tests pass.

New regressions verify actual post-operation closure, readonly mutation refusal,
exact URI filenames and explicit temporary/cross-thread ownership. Existing tests
retain commit/rollback, lightweight imports, missing readonly files, bounded product
pagination and source identity. The affected-test selector **unions** these
contracts with previous mappings; it does not replace existing publication,
history or identity coverage. The complete pre-push gate is unchanged.

## Remaining migration boundaries

The draft for `test_manager_account_jobs_use_one_shared_service_projection` is
not committed and is not counted as fixed. Current account Job reads go through
`aggregate_cross_server_jobs`, whereas the old fixture stubs only `service_json`.
Installing a legitimate identity alone still returns zero rows. The proper next
fixture must exercise the current source/target projection and retain exact Job
IDs, ordering, pagination and owner scope. No runtime authorization change is
justified by this fixture failure.

Two wrappers still invoke removed IIFE test scripts. Reading their pre-retirement
versions confirms meaningful coverage: inactive-tab document staging, cold restore,
revision/closed-tab refusal, changed-index refresh, no eager chapter reads, retry
after failed reconciliation, disposal and owner routing. Existing React workspace
tests cover issuance, context ordering, expiry and close, but these alone are not
equivalent to the entire old behavior. Replacing the wrappers with unrelated
passing models would conceal gaps; both IDs remain pending.

The own uncommitted Manager fixture draft was preserved under the acceptance
directory and reversed exactly. It neither changes the full-suite snapshot nor
weakens the module's normal commit gate.

## Resources and release boundary

The installed pinned native extension is reused. The rc10 candidate is not built
or executed again; the previously measured disk-reserve stop remains a blocker.
Necessary caches, fixed dependencies, receipts, user data and other worktrees
remain intact. No global prune, image pull, container or deployment is involved.
No task push is allowed around a non-green accumulated full-suite gate.

## Complete run and follow-up corrections

At `67403b263`, the same full GTHT suite completed in 604.86 seconds:
**6465 passed, 36 failed, 11 skipped, zero collection errors**. Of the original
141 failing IDs, 34 remain. Two new failures were standalone-client wheel
regressions introduced in this slice: the client catalog imported the server-side
SQLite factory, a module deliberately absent from the client wheel. The correction
uses the existing client-safe closing factory, without packaging server data code.
The exact wheel contents and execution outside the repository both pass again;
the wheel contract is now included in the affected-test mapping. The first manual
follow-up command used a nonexistent test path and collected nothing; its log is
retained separately and is not treated as passing evidence. The corrected command
passed 92 tests in 7.78 seconds.

The remaining optional-workspace warning assertion is an order dependency, not a
failed source save. Full collection followed by running only this case passes;
the data module alone passes 311 tests with 8 existing skips. Running the exact
119-file prefix reproduces 1 failure and 702 passes in 22.32 seconds. A temporary,
read-only diagnostic plugin observes `logging.root.manager.disable == 50` before
the failing case, while its logger is enabled, propagating, and effectively at
WARNING. Tiger adapter `main()` intentionally disables logging in its JSON process;
its tests invoke it in the host pytest process and did not restore that state.

The Tiger test fixture now saves and restores the previous logging-disable level
around each in-process invocation. The runtime's SDK-log protection, sanitized
errors and output assertions are unchanged; no production logging policy changes.
The same 119-file prefix now passes all **703 tests in 28.34 seconds**, including
the unchanged warning assertion. Thus 33 original IDs remain after this focused
correction. This is not a second complete run or a green pre-push claim.

The full failure set, two newly discovered regressions, subsequent focused proof
and raw receipt hashes are retained separately in the classification/receipt JSON.
