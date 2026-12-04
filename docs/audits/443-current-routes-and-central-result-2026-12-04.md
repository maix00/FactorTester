# #443 current routes, full results and #454 boundary — 2026-12-04

Task base `f1a9f44bf`, existing #443 worktree. #454 was inspected through Git
objects at `afe7ac49920cfd1d816d47095cc0994ab29908ca`; its worktree was not edited.
No production, permission policy, vendor pin, installed extension, network,
shared branch or real order changes.

## Current identity and transfer migration

- `61aaaac2e`: Manager identity/health/declared access scripts now use a verified
  synthetic Keycloak session, matching reciprocal Manager/organization binding
  and an explicitly granted live `admin_console:manage` role. Ordinary admitted
  users still receive the existing denial. Protocol discovery refuses a legacy
  Flask username-only session, accepts the current bearer/cookie flow and retains
  deterministic bounded manifest checks. Dispatch creation freezes the verified
  owner subject instead of constructing an unauthenticated Job. Normal hook132pass.
- `ad590bf9f`: release upload and local artifact7997 transfer use the same admitted
  identity flow; anonymous rejection, signed release activation and explicit
  upload-before-download checks remain. Module/selector and normal hook86pass.
- `f028a5252`: a generic1000-member result is published through the real retained
  output publisher and immutable CouchDBObjectStore with synthetic transport and
  Keycloak resource adapter. After local output removal, both canonical
  `/api/job-test-reports` and historical `/api/reports` owner reads return the
  complete JSON and matching SHA-256. Publication retry reuses the completed
  blob; unauthenticated reading remains401. Normal hook86pass. This is a local
  transport/HTTP contract test, not actual CouchDB/AMQP end-to-end evidence.
- `070ed7bcb`: the mobile trading test checks all paper account/order card titles
  for overflow, replacing a strict locator which incorrectly assumed one card.
  Existing account selection, connection, paper execution and ledger checks stay.
  Real installed Chrome: two viewport cases pass; normal hook2pass.

Production implementations did not need changes for these failures. The tests
had been supplying retired local session authority or outdated DOM assumptions.
There is no blanket rewrite of expected denial codes or deletion of valid cases.

## #454 safe integration points

#454's registered screening runner uses the existing Job artifact table:
`name=result`, `relative_path=screening/<job-hash>/attempt-<n>/result.json`,
`file_name=screening-result.json`, typeJSON, hash/size and explicit retention;
its small summary points to the full artifact. It does not need a new store.

The current central publisher binds the frozen owner issuer/subject, validates
selected output size/hash before writes, and keys logical report attachments by
**the physical path basename**. Therefore the usual central key is `result.json`;
`result` is the Job artifact ID and `screening-result.json` is a download label.
The new contract deliberately varies all three and verifies that readers follow
the document manifest. Never synthesize a central key from the UI label or embed
full members back into the summary.

The #454 snapshot is based on older feat storage: its CouchDB write helper still
permits document overwrite and lacks current frozen-hash/streaming publication
arguments. That difference is inherited baseline, not a #454 change to overwrite
in this worktree. Safe integration order:

1. Preserve #443 immutable report manifest, content verification, stream handling,
   verified Job owner propagation, existing canonical/history read routes and
   associated tests as one storage boundary.
2. Bring over #454's new screening strategy modules and their narrow current
   planner/executor/registry hooks; reconcile current RunSpec/source-owner
   interfaces individually. Do not replace a whole research Jobs file from its
   older base or copy the old storage helper.
3. Re-run full-result publication/API hash readback, then the real source-bound
   screening Job and legitimate authenticated queue/central-store acceptance.
   Existing isolated LeoMax eight-stage evidence does not establish that the
   new #454 source/runtime or public deployment is already qualified.

Historical `/api/reports` is a bounded current reader alias, not a second old
backtest/IC execution framework. Keep the alias while historical users reference
it; keep ownership/UMA policy. Retired browser IIFEs and execution implementations
must not be restored to satisfy old tests.

## Compact account settings QA

`0886ba062` migrates the account test to current `.tr-settings-content` /
`.tr-mobile-settings-body`, replacing the retired `.tr-settings-card` assumption.
The current common settings CSS explicitly defines40px rows and26px minimum
small controls. The test checks40±1px row height, at most1px variation, right
alignment and at most28px button height; it does not inflate the product layout
to satisfy the retired42px test. All original permission, user-detail return,
minimal/app URL, client download and hidden-page/navigation checks remain.

Environment: loopback-only synthetic API fixture; installed Chrome through the
existing GTHT Playwright workflow,1440×900 and390×844, zh-CN/en-US. Browser plugin
was absent from available tool metadata. No dependency installation or live login.
Normal hook passes the full four-combination case (18.02s); the two-width trading
case also passes. The screenshots were visually inspected.

| Check | Evidence |
| --- | --- |
| Page identity/nonblank | QA title plus actual shared account fields and Alice reference render |
| Framework/console | No Vite overlay; existing test asserts no pageerror |
| Settings interaction | User details open/return; mobile navigation returns; client download uses declared URL |
| Responsive layout | All rows compact/uniform, small aligned logout button; trading card titles all fit |
| Scope | Synthetic current React shell only; not public deployment or every settings page |

Screenshots/logs are retained under
`.artifacts/acceptance/443-current-route-slice-20261204/` (desktop/mobile in both
languages). Four finished diagnostic harness directories were removed only after
logs/screenshots were retained, freeing44,969,984B. Their generated bundles are
reproducible from the committed test, not authority/user data.

## Native candidate progress and exact execution limit

The independent rc10 worktree is now local commit`13b120943c`; the app's current
vendor gitlink/installed extension remain unchanged. Backtest crate check passes
(14.68s, sampled peak821,673,984B). A small native qualification binary reuses
the upstream synthetic AUD/USD EMA example and adds745-iteration/nonzero
order/position assertions and a machine-readable completion result. It is a
feature-gated bin so Cargo does not include testkit/DataFusion development-only
example dependencies. Typecheck passes; no downstream matcher was changed.

The original official-example attempt stopped on the registry growth admission.
One sampling observation reached162,648,064B growth, above the96MiB trigger;
there is no strict96MiB peak claim. The62 newly downloaded packages were absent
from the exact normal/build dependency graph. With no native process active,
only the124 source/archive paths whose birth times matched this owned attempt
were removed, reclaiming159,453,184B. Graph/download hashes and complete path
inventory remain in the cleanup receipt. Current runtime dependencies were kept.

The actual qualification-bin execution build was attempted offline and stopped
at the owned target reserve during code generation:428,802,048B candidate target,
406,863,872B sampled process-tree RSS,4.68s, engine not launched. Latest combined
host+candidate target size3,155,836,928B remains below the original3GiB budget;
64MiB candidate reserve and one Cargo job were retained. Only an unused owned
old static archive was also removed (116,518,912B), keeping the rlib, installed
extension, wheels, source and market data. No broad cache prune or dependency
worktree deletion occurred. The candidate worktree is still needed for unfinished
qualification and is clean, so it is retained.

This is **not** an rc10 trading/T/TL replay result. Linking/code generation and
then actual native execution still need a safe cache allocation within budget;
full T/TL account, FIFO/close-today/fee/participation/archive equivalence is still
required before replacing the current fork. No budget was raised. Candidate
bin compile/source formatting is scoped evidence; full upstream PR checks are
not qualified and no upstream PR/push occurred.

An initial offline example command had a mistyped monitor directory; it failed
on a missing dependency before compiling. Its receipt is retained but excluded
from resource evidence; the empty directory was removed. Subsequent checks and
execution attempt used the exact Cargo target as the monitor root.

## Complete rerun and remaining work

At code snapshot`f028a5252`, the full GTHT `scripts/test.sh` (one BLAS/OpenMP/Rayon
thread, installed native reused) finishes in679.42s: **6439pass,53fail,11skip,
zero collection errors**. All53 failing IDs are in the original141-case baseline;
no new failing ID was introduced. The updated classification JSON lists every
original case and the current failing modules. This represents88 original cases
passing in a complete run, not just success inferred from unrelated tests.

`070ed7bcb` and `0886ba062` were written after that suite collected its tests;
both frontend failures then pass in their current full modules and normal hooks.
Set subtraction leaves **51 original cases pending**, not a post-frontend full
suite result. No further broad rerun was necessary for those two test-only DOM
fixture updates. Python test sources changed; Web runtime/JS sources did not, so
the earlier251 Web unit checks are unchanged evidence, not a new rendered claim.

Priority still remains legitimate current Manager/report/history fixtures,
source-owned current APIs, direct SQLite lifecycle violations and actual React
assistance/report-update behavior. Two wrappers still reference removed IIFE
scripts; their old behavior must be compared with current React workspace and
report lifecycles before replacing coverage. Do not simply point them at unrelated
unit tests or restore an old front end to make the wrappers pass.

No task push: the accumulated branch's full-suite gate is still non-green.
No hooks were bypassed. Five task implementation/test commits and this evidence
slice are local; the independent candidate also remains local. Rollback is by
reverting individual task commits; the installed tested fork remains available.
