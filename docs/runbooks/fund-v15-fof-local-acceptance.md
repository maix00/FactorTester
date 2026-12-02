# V15 independent FOF local consumption

Source handoff `367a067eab46e55fee31`, code
`4920300c54a5846a1f9552f410cf32d9bf14c091`, consumed by verifier `4601feba2`.
The fixture exports six reader modules from that exact commit, leaves the source
repository/data unchanged, and uses the existing typed Bundle registry, Alpha,
local planned/dispatched Job fixture and frontend factor-result model. The
explicit synthetic fixture identity is not a managed authentication test.

```sh
/opt/homebrew/Caskroom/miniconda/base/envs/GTHT/bin/python -B \
  -m tests.benchmarks.verify_fund_fof_groups \
  --handoff /Users/maxdeux/.hermes/workspace/fund_scraper/out/research/fund_provider/handoff/367a067eab46e55fee31/job_handoff.json \
  --provider-root /Users/maxdeux/.hermes/workspace/fund_scraper \
  --state /tmp/tr443-fund-v15-fresh
```

Fresh state and its reader sibling are required. This entry only runs v15; it
does not rerun v14. All 358 share identities and nine numeric declarations match
source counts and hashes. The two four-share scopes remain distinct:

| Frozen group | Share codes | Quoted reference |
|---|---|---|
| cross-border-economic-peer.v1 / fof | 006297,006880,011557,012386 | H30020% + bond full-price80% |
| fof-c800-totalwealth20-80.v1 | 010277,010866,012508,013539 | C80020% + bond total-wealth80% |

These are current source quotations, not historical qualification, actual
lookthrough, equal risk, official parent identity or verified paid costs. The
broad `economic_peer_group` string is shared across eight entries. The original
four come from the frozen original group's explicit member map; the new four
come from the separate source group manifest/handoff. No eight-share rank or
cross-reference peer return is computed. Bond reference series are not imported
or qualified as a new numeric column.

Each group keeps its source-frozen 64 economic dates, 2026-08-25–2026-11-30,
with all four shares at every endpoint. Ordinary Alpha Rust daily source-return
ordinal ranks produce 256 finite values per Job. Independent input-rank checks,
direct native traces and freshly hash-read persisted artifacts agree. Repeated
r1/r2 JobSpec/rank/artifact hashes match. The existing frontend model consumes
real retained output: two groups/eight series/64 civil dates, non-Bar, no market
price inference. This is not browser rendering or interaction acceptance.

These daily ranks **do not reproduce the source screener's cumulative wealth,
drawdown, peer return, retain/exclude choices or predictive validation**. Such
derived-metric migration is outside this consumption receipt. NAV is not charged
fees again. Historical availability, actual lookthrough and actual paid costs
remain unproved; no production authentication, AMQP, CouchDB or trading test.

Normal hooks: 88 passed; focused tests: 11 passed. Final actual r2: 14.25 seconds,
peak RSS432,553,984 bytes; owned state705,429 bytes. Raw receipt SHA256:
`dad80f58a909c986e64905210471e458d44c161e99b7c99414bf76e97ebfd5d2`.
The result is `passed_with_source_clock_limitation`: v15's declared source still
returns cash1507UTC/1508+08 at one instant. This is retained without source edits;
follow the existing source-owner clock handoff under a new source revision.
LeoMax/identity work stays paused; no production calls, registration or orders.
See [actual evidence](../audits/443-fund-v15-fof-consumption-2026-12-03.json).
