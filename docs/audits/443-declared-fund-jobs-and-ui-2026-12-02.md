# Declared non-Bar factor Jobs: actual source and UI evidence

Implementation starts at `849032319`, first Job wiring commit `dd64f5815`.
All changes stay in #443. No production changes, trades, source-repository edits,
private market transfer, new wheels or native builds. The build guard reused the
already-built pinned native extension. Public recovery and LeoMax image admission
are separate, previously observed stages.

## Implemented and checked

The existing `/api/runs` can submit `factor_evaluation` with
`execution.settings.input_kind=research_columns`, the normal frozen factor graph
and explicit ResearchColumn leaves. Existing quota, identity, immutable Run/Job,
planning, worker, artifacts and result read paths remain in use. TrialPlan is not
required. There is no fund-specific Job kind, database, queue or factor language.
DataColumnParam persists these source leaves through its expression manifest;
Alpha owns all actual rank computation.

Trusted local installers resolve identities to a snapshot/reader through
`research-installation.json` beside the existing Bundle manifest. The HTTP
metadata endpoint `/api/test-authoring/research-column-sources` lists only the
verified owner's metadata; it imports no source plugin and exposes no host path
or import target. This is local-node resolution, not a claim that a desktop is
registered as a production execution node or remote non-Bar federation is done.

Planning freezes declared source field semantics as part of its resolved hash.
A unit change after planning invalidates execution. Units come from the source's
explicit `field_semantics` integration; they are not inferred from field names.
Cash is `CNY_per_share`, never divided by ten; income remains per10,000 shares;
provider daily growth remains percentage points, not certified total return.
Source declarations that disallow numeric research fail rather than being used.
Series downloads retain source binding/receipts/units and the actual clock mode.

Two unwanted eager dependencies were found by a fresh empty-database probe:
`factor_inputs/resolver.py` imported the interactive factor library and product
tree, and the dispatch runner imported the Bar evaluation session before choosing
its input branch. These imports are now delayed until actually used. A new
subprocess regression refuses any futures product-tree import. A non-Bar worker
does not require a dummy futures catalog table.

## Actual source results

- Snapshot `1245faf04d8e6d35f1e3`: six fields match handed-off counts and hashes;
  25 selected ETF shares, explicit Aug26–Dec1 economic-date interval;
  **64×25=1,600 finite native ordinal ranks**, zero missing observations.
- Snapshot `027141eb54c270afef02`: same entry point and operator, six fields match;
  66 selected enhanced-index shares; **64×66=4,224 finite ranks**, zero missing.
  Full source catalog contains195 objects/98 share-parent edges. Every parent
  edge remains `current_name_proxy_not_official`; no proxy is promoted to proven
  economic ownership. Versioned source taxonomies remain independent of identity.
- Normal direct planning/dispatch handlers produced persisted JSON series and
  receipts, then terminal results were reopened through a new JobRepository.
  This is **direct-dispatch local acceptance**, not AMQP or Keycloak acceptance.
  Owner issuer/subject is an explicitly synthetic isolated fixture.
- No historical PIT availability is claimed. The selected mode is observation
  after actual capture/materialization. Current provider labels/classifications
  are not backfilled as historical contracts. No per-contract excess, IC or
  future labels were computed.

The source H00300 column includes `2026-09-12`. All selected ETF and enhanced
shares lack that economic date. The Aug26–Dec1 source benchmark has65 records,
versus64 fund date endpoints. This difference is retained in coverage receipts;
no source dates were deleted or filled. Benchmark-quality comparison is **not
qualified**. The explicit factor-only Job can still run on its own declared fund
observations. `--require-benchmark-calendar` separately enforces exact comparison
coverage. Fixing the source-owned calendar/provenance is required before claiming
matched benchmark or contract-excess validation.

Structured receipts are separate from the earlier successful60-date diagnostic:
`443-fund-etf-job-2026-12-02.json`, `443-fund-enhanced-job-2026-12-02.json`.
The raw isolated SQLite/artifact directories remain under ignored acceptance
storage; they contain no copied market datasets.

## Rendered result boundary

Frontend-testing-debugging skill applied. Browser plugin not available; existing
Playwright/Chrome used. The actual retained66-product artifact is rendered through
the production FactorResults/workbench components, with shared CSS and controls,
on desktop1440×900 and mobile390×844 in America/New_York.

The non-Bar result no longer requests an inferred OHLC overlay. Civil economic
dates stay calendar labels even west of UTC. Source share names/compact display
labels are shown while full refs remain selection values and titles. The selector
uses its existing virtualization, and its label map is built once per model rather
than doing a lookup scan for each product option. Product switching is checked;
no console/page errors or price requests are accepted. Screenshots live outside
Git at `/tmp/tr443-fund-job-ui/`.

This is an isolated real-artifact **component** interaction check plus a separate
verified-principal HTTP lifecycle test. It is not a live browser login against the
public Manager, a complete desktop/mobile installer flow, or production acceptance.

## Next actual queue stage

The successful LeoMax image-admission receipt SHA is
`addfa899cf5d4efd9371bee25aa41076cffcfa9ebeed6cfd7d182fa1a4c5129d`.
The small source-only resume probe is described in
`docs/runbooks/leomax-queue-job-probe.md`. It reuses admitted images, keeps the
original cumulative4GiB cap/reserve, and starts only a loopback-isolated RabbitMQ
plus one constrained native runtime. It proves AMQP credentials, real planning /
outbox execution, separate prefork worker, durable local Job/result read-back
and duplicate redelivery. Keycloak, CouchDB and full T/TL trading replay remain
separate pending stages. No Linux queue result is claimed before its raw receipt.

## Validation and handoff checkpoint

Normal hooks passed339 tests for `dd64f5815` and231 for `0c90652d9`.
Additional focused boundary/selector checks passed86; the factor-result Node
suite passed6; TypeScript passed. The real66-product desktop/mobile component
interaction rerun passed in3.90s, with no market requests or browser errors.
This is not a browser/server p95 performance claim.

One missing selector mapping briefly launched a full suite, which was interrupted
and then corrected before the successful normal scoped hook. At interruption it
reported641 passes and6 failures: five calc-workbook cases and one optional factor
workspace case. The latter passed when rerun alone. Those full-suite failures are
not fully triaged here, so no full-suite pass or proven baseline cause is claimed.

Queue source-only package generated from clean `0c90652d9`:
163,840 bytes; tar SHA-256
`e4f66ffcfbc1a8a87d547c14703eb56f90feb890e4621be3681c8ce3ce7f5079`;
manifest SHA-256
`09e20ced181a5414d54a08c6cd312b37da16233e6a36787c30b569a2e99387eb`.
Only ignored acceptance storage contains the tar/extracted files; the programs,
package manifest recipe, tests and runbook are committed. A raw LeoMax receipt
is still required before calling the actual AMQP stage passed.
