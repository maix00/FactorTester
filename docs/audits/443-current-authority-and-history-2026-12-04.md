# #443 current authority and history slice — 2026-12-04

Base`ef380d4b3`; same #443 task worktree. No production, policy, source data,
installed extension, shared branch or #454 worktree changes. Existing current
implementations are exercised; retired runtime paths are not restored.

## Six test migrations, normal hooks

| Commit | Preserved behavior and current replacement | Validation |
| --- | --- | --- |
|236945e1e|Verified developer identity plus live effective factor:develop; registration and maintenance resume both refuse after role revocation while the old claim remains. No forged Flask-only principal.|89 focused/hook pass|
|b4659a708|Both current CLI commands resolve to shipped bootstrap callables; obsolete FactorTester aliases stay removed. Explicit fixed_source owns the sole declared business port, including a service source separate from Manager checkout. Maintenance skill test checks CLI/host boundaries instead of requiring a discarded skill name.|9 broader focused,7 hook pass|
|d9a66bad9|Client publication/import, grant denial, interruption recovery and updates remain. Count one publication HEAD separately from immutable versions/chunks. Verify exact original authoring bytes and projection hash after the HEAD advances.|13 history focused,2 module hook pass|
|fd1ac6d43|Server Profile report source is registered under its verified creator/Profile, published through current ResearchCouchPublicationService, readable after explicit grant, refused again after revocation. Catalog source ref, stable owner, report and storage server remain bound.|4 focused,86 hook pass|
|e2f2bb4e1|Current managed-principal search/filter; stale parent labels do not provide directory access. Explicit scoped Research sharing remains paired with route retirement checks.|114 focused/hook pass|
|a665a8386|React creation/sharing uses current Profile lookup and create payload. No removed hint or old ACL form required. Current private backend access remains covered; unavailable legacy authority never silently falls back to local ACL writes. Explicit claim confirmation, scoped links/grants and reload behavior remain.|2 Chrome cases,99 combined hook pass|

All cases retain their original IDs. The first new principal test edit had an
indentation error; it was corrected before commit. An initial developer fixture
import captured the original provider before monkeypatching; the test now
resolves the installed synthetic provider normally. No failed state was committed
and no hook was bypassed. Server sharing uses canonical tree projection bytes,
not the richer read response containing routing/access fields.

React tests reuse installed Chrome/GTHT Playwright with loopback synthetic API
fixtures at desktop1440×900 and mobile390×844. Product React code did not change.
They establish functional contracts, not a redesign or public deployment QA.
Generated harnesses were removed after logs/screenshots were retained, reclaiming
13,066,240B. No live accounts or real credentials were involved.

## Complete run and exact remaining count

At snapshot`d9a66bad9`, full GTHT scripts/test.sh completed in635.64s:
**6447passed,46failed,11skipped,zero collection errors**. Every failing ID belongs
to the original141 cases; no new failing ID exists.95 original cases now pass in
a full run. The subsequent server sharing, principal picker and two React cases
pass in their full modules/normal hooks, leaving**42original cases pending by
set subtraction**. This is not a second full-suite result at the later code head.

The141-case classification JSON is updated per ID; raw output and hashes are
under `.artifacts/acceptance/443-next-slice-20261204/`. Normal task push remains
blocked by the accumulated branch's non-green full gate; no push is attempted to
bypass it. Post-collection changes are test-only and were covered by normal hooks;
no redundant full-suite retry was used to conceal unresolved failures.

## Native qualification: no retry or budget increase

Candidate remains clean at`13b120943c`; no Cargo build/run occurred in this slice.
Existing compilation/execution-stop receipts remain unchanged. No compiler is
active. Inspection found no abandoned .tmp target files that could safely make
room; necessary caches, installed native, wheels, source, data and the active
qualification worktree are retained. No global prune or unrelated cleanup.

Combined target size remains3,155,836,928B under3GiB. Remaining65,388,544B already
includes the64MiB reserve, leaving a1,720,320B reserve shortfall. That is only an
admission lower bound, **not** the amount required to finish code generation and
linking. The complete executable's further requirement is unmeasured. No budget
is raised or repeated build attempted; independent migration proceeds.

Source audit at the fixed rc10 candidate identifies ordinary result construction
and post-run logging as allocation sites: both clone all cached Positions, and
snapshot counting clones every stored frame's Position. total_positions helper
also materializes snapshots merely to take len. This is static evidence, not a
measured candidate RSS root cause or trading-semantic qualification.

An unapplied rebase patch reuses already compiler-verified upstream order/position
count APIs, retains one native global raw-frame counter, and changes all three
count sites. `git apply --check` passes against the clean candidate; no source
was changed and no compilation/execution success is claimed. It does not change
matching, fill policy, FIFO/close-today accounting or fees. Canonical full result
materialization and portfolio statistics still require separate bounded replay
and reporting tests; this count patch is not a whole-memory guarantee. Patch,
base source hashes and its exact SHA are retained in the machine evidence.

## #454 attachment agreement, read-only

During this slice #454 advanced to`0f2577652`, removing its dedicated screening
executor/wrapper in favor of the generic sink/event receiver. Its
server/jobs/dispatch/artifact_events.py exactly matches #443, SHA256
`d40c7579b1e99825650dc0447007929811f04fd93953ab666055fb6b0d4990d3`.
The runner emits one core result then a small summary. No second writer or extra
artifact abstraction is needed. This is verified source equality, not a new
queue/central-storage acceptance result.

Integrate only screening modules and narrow schema/planner/runner registrations;
keep current #443 source_task/supplemental routes, owner and dispatch checks,
immutable manifests, hash/stream validation and history readers. Do not replace
older whole executor, storage or research modules. The stable artifact ID result,
physical path basename and UI download label remain distinct; follow the actual
manifest and tested publisher boundary. Full generic Job UI/source-bound queue
acceptance after integration remains pending. #454 was not edited or merged.

## Next concrete work

Most remaining cases are in the large Manager HTTP fixture (25 originally),
public visitor/source policy and report owner/resource fixtures. Migrate legitimate
current sessions and declared visitor policies, retaining both success and denial.
The old assistance/live-report wrappers still need actual React behavior coverage,
not unrelated unit-test substitution. SQLite lifecycle guard remains a real shared
factory gap: audit readers must keep read-only URI semantics; ProductTreePages
must keep its disposable disk-backed, cross-thread connection, not be changed to
:memory:. No broad untested factory change was mixed into this slice.

Rollback is by individual test commits; current fork/runtime and candidate remain
separate. This slice does not complete or close #443.
