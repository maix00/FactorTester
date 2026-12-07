# Fund v14 independent FIP groups and source clock handoff

Code `678dcc327` consumes source-owned handoff `6c3fb21b57ecb0b77b20`,
source commit `0a74a33c20cd53e6d0de6b6d93048967a99554ac` without modifying
fund_scraper. The local fixture uses its existing explicit synthetic identity;
it does not exercise or alter production authentication. LeoMax stays paused.

```sh
/opt/homebrew/Caskroom/miniconda/base/envs/GTHT/bin/python -B \
  -m tests.benchmarks.verify_fund_fip_groups \
  --handoff /Users/maxdeux/.hermes/workspace/fund_scraper/out/research/fund_provider/handoff/6c3fb21b57ecb0b77b20/job_handoff.json \
  --provider-root /Users/maxdeux/.hermes/workspace/fund_scraper \
  --state /tmp/tr443-fund-v14-fresh
```

Fresh state and its pinned-reader sibling are required. Six source modules are
exported from the declared Git commit; source snapshots, evidence and the dirty
source repository are read-only. No native build, full source data copy or socket
connection is used by the Python verifier.

354 share identities and all nine numeric column bindings match their checksums.
Two frozen groups remain separate:

| Group | Reported stock range | Members | Actual economic window | Output |
|---|---|---|---|---|
| fixed-income-plus-observed.v1 | (5,15]% | 5 | 2026-08-26–2026-12-01 | 320 finite ranks |
| fixed-income-plus-reported-stock15-25.v1 | (15,25]% | 5 | 2026-08-27–2026-12-02 | 320 finite ranks |

The reported allocation denominator and historical publication remain unverified;
the allocation is not promoted to a numeric factor column or equivalent-risk
certification. Bond-index references remain quarantined. These Jobs rank the
source daily-return column within each group/day, not the source screener's
cumulative NAV returns, investment recommendations or retention decisions. The
source's immutable 64-date calendars are checked exactly, with all five members
at every endpoint. Two ordinary local planned/dispatched Jobs use Alpha Rust;
freshly hash-read retained traces match direct native ranks and an independent
input-rank oracle. Their real artifacts pass the existing frontend factor model
(two groups, ten series, 64 civil dates); browser appearance is not tested.

Normal hooks: 89 passed. Focused tests: 12 passed. r1/r2 JobSpec, rank and artifact
hashes match. Final r2: 11.65 seconds, RSS454,377,472 bytes, owned state715,896 bytes.
Receipt SHA256 `22cadc0f4eb02beae7a7e208298814dd915488eabd3fc6faf236e84208bf7804`.
The result remains `passed_with_source_clock_limitation`: UTC/+08 returns
1507/1508 cash rows. No managed auth, AMQP, central CouchDB, orders, production
registration or predictive effect is certified.

## Exact source-owner regression handoff

Owner: **fund_scraper / fund-selection source chat**, not platform identity,
Job storage or frontend display formatting. No source change was made here.
Use the unchanged v13 source commit `1004ca830fa255b03453d153c54ecb5a3dd17a61`
and snapshot `72956c49d9a20e66e1ad` for this stable minimal reproducer:

```sh
/opt/homebrew/Caskroom/miniconda/base/envs/GTHT/bin/python -B \
  -m tests.benchmarks.verify_fund_cash_clock \
  --handoff /Users/maxdeux/.hermes/workspace/fund_scraper/out/research/fund_provider/handoff/72956c49d9a20e66e1ad/job_handoff.json \
  --provider-root /Users/maxdeux/.hermes/workspace/fund_scraper \
  --state /tmp/tr443-cash-clock-fresh
```

The output contains only one real cash row in `one-row/cash.jsonl`, its hash-bound
minimal receipt, exact pinned source adapter and detailed `receipt.json`. Original
snapshot files are verified unchanged. Its relevant normal input is:

```json
{
  "product_ref": "cn_public_fund_share:006827",
  "economic_date": "2026-12-03",
  "captured_at": "2026-12-02T22:04:36.877947+08:00",
  "published_at": null,
  "available_at": null,
  "cash_per_share": 0.02
}
```

Compare `reader.read('cash', mode='observed_after_capture', as_of=...)` for:

- `2026-12-02T17:17:29.267667+00:00`: **0 rows**;
- `2026-12-03T01:17:29.267667+08:00`: **1 row**.

These timestamps are exactly the same instant and strictly after actual capture.
The existing adapter applies `decision.date()` to non-fee members, making source
membership depend on timestamp representation. Expected invariant: equal instants
produce the same row set. Under the already used +08 source civil-calendar
interpretation, this input should be included for both (1/1). The source owner
must declare the economic-date cutoff calendar explicitly; do not derive it from
visitor timezone or silently convert a civil label to a UTC date. Capture equality
still excludes the row, and null publication/availability still gives zero PIT
qualification. Add same-instant, strict-boundary and Paris/New York DST offset
regressions to a **new source reader revision**. Preserve old v13/v14 bytes and
never fill clocks or use display timezone as a data qualification rule.

See [v14 evidence](../audits/443-fund-v14-fip-consumption-2026-12-03.json) and
[one-row source-owner evidence](../audits/443-fund-cash-clock-source-handoff-2026-12-03.json).
