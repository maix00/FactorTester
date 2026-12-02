# Historical T/TL evidence and #443 integration review

Observed 2026-12-02 Asia/Taipei at task checkout
`7cb94a1a3b1be4d9e86f0f8c97143854e88ab92a`.
Shared feat remains `12524360c27089166ecf8e83be72a830ec5eccdb`.
The worktree was clean for tracked files before the diagnostic.

## Available historical evidence

[The evidence inventory](443-historical-evidence-inventory-2026-12-02.json)
records exact Job IDs, current source hashes and missing evidence.
The read-only local SQLite query found none of the four corrected-report Jobs
listed in `paper-duration-reference-2026-11-03.json`, or the two earlier
DayScope Jobs listed in `paper-duration-reproduction-2026-11-01.md`.
Neither of the inspected local Job-result roots contained directories for
these six IDs. The #443 artifact search found the newly re-frozen diagnostic
input, with no retained original historical Job packet.

The committed reference provides dates, factor identities/parameters,
margin targets/caps and aggregate metrics. It does not contain the complete
RunSpec, original orders/fills or the 2,702-point historical equity projection.
Current local `TsHistCmp` and `TsDurDev` source hashes match its source snapshots.
`SgChgPct` and `SgChgDurDay` hashes differ. Exact hash lookup in the source
version table returned none of those four snapshot hashes. The selected current
sources are custom user sources; their bodies remain in the ignored diagnostic
input directory. Only hashes enter this audit.

Both recorded corrected-Job Git revisions are available. Their historical
`tools/factors/expr/signal_align.py` bytes have the same SHA-256, recorded in the
inventory, and declare `end_session_skip=False`. This establishes source
availability at those revisions. The full runtime packet and its actual node
settings still need verification.

The current T/TL continuous input files match the two market-data hashes in the
November evidence. The source coverage in the retained
[native replay receipt](nautilus-tt-native-parity-2026-12-02.json) records
147,390 observations per product. This does not pin the original Jobs' complete
physical-contract tapes or their historical trading rules.

## Offline duration diagnostic

The [retained diagnostic receipt](nautilus-duration-native-diagnostic-2026-12-02.json)
uses four locally re-frozen sources, `TsDurDev(N=1d)`, a 20d outer comparison,
250d threshold history and 30m factor frequency. It does not substitute the
DayScope variant. Its input hash identifies
`.artifacts/acceptance/443-historical-2026-12-02/refrozen.json`.
To reconstruct that input with matching source hashes:

```bash
conda run -n GTHT python -m tests.benchmarks.freeze_paper_duration \
  --database /path/to/source-snapshot.sqlite --window 20d \
  --deviation-family TsDurDev --output /path/to/refrozen.json
POLARS_MAX_THREADS=2 RAYON_NUM_THREADS=2 conda run --no-capture-output -n GTHT \
  python -m tests.benchmarks.bench_historical_duration_native \
  --factors /path/to/refrozen.json --data-start 2024-01-01T00:00:00Z \
  --compare-from 2025-02-03T01:00:00Z --end 2026-05-27T07:00:00Z \
  --historical-fee-db /path/to/source-snapshot.sqlite --margin-target-ratio 0.02 \
  --receipt /path/to/duration-receipt.json
```

Raw continuous signals and 22 listed contracts are staged with an explicit
diagnostic Manager/node/Bundle installation. Daily ratio inputs carry the same
source and node identities. This repairs the diagnostic's missing input binding;
it makes no registration or permission change. Each product uses ten native rolls.
The existing FieldHistory adapter freezes 22 announced fee rules.

Each mode replays 1,151,610 Bars and verifies 97 orders and 97 fills within
the declared formal clock window. Commission totals match at 2,781.00 CNY.
The 81,075 formal trace rows contain 318 finite daily publications per product;
remaining rows preserve the diagnostic's missing-value representation.
Trace, order, fill and commission summaries match between modes.
Incremental and precomputed execution took 7.493 and 13.653 seconds.
The replay process cumulative RSS high-water was 404,881,408 bytes, staging
1,015,889,920 bytes and separate Data I/O 158,089,216 bytes. Temporary artifact
peak was 125,708,400 bytes. Modes ran sequentially, once each, with uncontrolled
OS page cache. These results do not establish independent per-mode memory peaks.

The diagnostic uses a common 2% target for both products, current announced
fees and a diagnostic account. It does not implement the original T/TL pair's
different target/cap combinations or produce the original equity time grid.
Its local source hashes differ from two historical source snapshots.
Consequently this is cross-mode native consistency, not historical P&L equivalence.

## Exact comparison contract

Before comparing original and migrated Jobs, retain each original Job packet,
RunSpec hash, source revision, per-layer source bytes/parameters and artifact
receipts. Record the reviewed mapping to the new factor refs and native RunSpec;
do not overwrite historical refs or infer settings from aggregate metrics.

Compare factor values at their actual availability clocks and distinguish
warmup NaNs from formal missing values. Resolve the historical partial-window,
sampling-phase and adjustment defaults explicitly. Compare orders and fills
using contract identity, strategy/account, direction, quantity, price, currency,
commission and event time; generated engine IDs may differ. Record discrepancies
before explaining them through documented matching/rule changes.

For equity, retain complete unsampled pages with Job/artifact/storage identity,
explicit currency and timestamp units. The verifier now rejects two missing
currencies instead of treating unknown units as equal. All original points must
be present exactly once. The existing 2,702-point historical grid and 878-point
native diagnostic grid require an explicit observation-policy reconciliation;
interpolation cannot establish exact equivalence. Compare annual return,
Sharpe and drawdown only after account, fees, margin settings and sampling units
are known.

## Integration inventory and recommended slices

[The complete path inventory](443-integration-path-inventory-2026-12-02.json)
contains 1,130 commits, 1,123 first-parent commits and 2,017 changed paths at
the stated checkout. It records both vendor pins and every commit's parents,
subject and touched paths. These are ancestry/path facts. They do not prove
semantic independence of arbitrary cherry-picks.

| Order | Functional slice | Required boundary and verification |
| --- | --- | --- |
| 1 | Bounded source inventory and transport diagnostic | Candidate `0e8df0aa1` remains unchanged in its four implementation/test files. Its tests plus runtime-identity checks pass, 14 total. Both it and `3e2afc786` pass read-only patch-application checks against feat. Repeat their tests on the approved integration checkout before merging. |
| 2 | Alpha/Nautilus runtime, source binding and factor computation | Vendor pins, composition crate, host adapters, data-column/ref and RunSpec compilation form one reviewed dependency closure. Validate adjusted/raw inputs, native batch/incremental parity, warmup and physical-contract routing before activating consumers. |
| 3 | Native strategy execution and registered outputs | Include strategy schema/revisions, per-strategy policy, margin/fee routing and Job report registration together with matching configuration UI. Validate representative policy matrix, selected outputs and report hashes through normal Job entrypoints. |
| 4 | React replacement and old-path retirement | Include new pages, API/data models, generated desktop/mobile assets and replacement tests before deleting old routes, backtest modules and operator imports. Preserve historical Job readback and explicit source-load migration. |
| 5 | Managed-node deployment and resource lifecycle | Apply compatible Data I/O stream protocol/client/service together, then ready-time heartbeat, prefork recycling, queue/identity configuration and memory/swap settings. Verify isolated leases, authorization, restart/cancellation, source identity and result persistence. LeoMax still needs its reviewed Linux runtime and network prerequisites. |

The source-inventory candidate is a review tool and does not activate offers.
The transport correction is a diagnostic-message change. They are the smallest
textually independent candidates found in this review. Worker-lifecycle
`8e03d7934` and its documentation `276e23466` fail direct patch checks against
feat in selector/document context. The new replay tools are absent from feat.
Their dependency closure must be ported and reviewed before calling those
slices ready. A merge of all pending commits has not been authorized here.

## Verification limits

Normal commit hooks passed 93 tests for the currency/receipt/selector change
and 80 for explicit diagnostic source binding. The first full-suite failure
was also reproduced with `scripts/test.sh -x`: 61 passed, followed by
`tests/calc/test_3a_next_return.py::test_return_formula_workbook_for_a_product`
failing because configured `data/test/test_3a/A.xlsx` was absent. This file and
the workbook code were untouched by this tranche. Redundant full-suite hook
processes were stopped; targeted benchmark mappings now select their real
contract tests. No full-suite pass is claimed.

No production service, broker, database, firewall, node registration, resource
grant, shared branch or remote repository was modified. Current Docker/Manager
availability still blocks the separate Linux/CouchDB chain acceptance. Original
historical Job packets and artifacts block exact historical comparison.
