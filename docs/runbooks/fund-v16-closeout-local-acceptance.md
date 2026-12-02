# V16 source-clock and offline closeout Job acceptance

Code `ead0c9532` consumes source snapshot `94074a9fb8e330bd0c46`, reader
`25cb7645526b0369fe959582ff4c2b334b93550a`, and closeout command/contract
`104de0fd37f4c6c1561c6fb6188bc5376ccf69ca`. No fetching, source edit,
authentication change, LeoMax execution, native build, production or schedule.

```sh
/opt/homebrew/Caskroom/miniconda/base/envs/GTHT/bin/python -B \
  -m tests.benchmarks.verify_v16_closeout \
  --handoff /Users/maxdeux/.hermes/workspace/fund_scraper/out/research/fund_provider/handoff/94074a9fb8e330bd0c46/job_handoff.json \
  --provider-root /Users/maxdeux/.hermes/workspace/fund_scraper \
  --state /tmp/tr443-v16-closeout-fresh
```

Use fresh state and reader sibling. Source modules are matched to declared Git
bytes; immutable candidates, summary, manifest, prospective protocol and monitor
contract are hash-bound into the actual Job spec. The source-owned closeout
entrypoint runs under its existing `.venv`, with bytecode disabled, timeout60s
and an audit hook denying network. Its outputs go only to owned fixture state.
No full source snapshot is copied; the original source data remains read-only.

## Source-clock correction

Actual 006827 cash economic date2026-12-03 is selected once by each representation
of the exact instant `2026-12-02T17:17:29.267667Z` /
`2026-12-03T01:17:29.267667+08:00`. Row sets/hashes match (1/1). This closes the
previous source offset defect under the new declared Asia/Shanghai civil cutoff;
old v13–v15 are not rewritten. Strict capture equality is separately verified
using a real mature cash row, then inclusion one microsecond later. Published/
available null still yields zero historical PIT rows. No capture proof becomes
historical publication and no economic date is converted to UTC.

## Real minimal persistence and presentation

The existing generic planner and ProcessRunnerExecutor run the pinned offline
source command through an **explicit local fixture mapping**. Two ordinary Job
records and their source-frozen specs/plans persist in the existing repository:

- Current Dec3 projection: 3897 stored candidate rows, 290 current comparable;
  retain96, weak descriptive exclude56, watch138, eight separate category scopes.
- Explicit Dec10 clock simulation: zero current comparable; original candidates
  and statuses remain unchanged. It requests data, not poor-performance labels,
  new NAV, collection, actual future signal or prediction proof.

Job sinks persist the core JSON result, two CSV outputs and source receipt;
new repository reads verify all artifact hashes. Source output's host filesystem
path is omitted from the client projection while the untouched original source
result remains in owned evidence. The current projection exactly matches the
accepted source output (other than that host-only field). Same-day identical
source command reuses its immutable output. All original input hashes remain.

Actual stored result is structurally server-rendered by the existing
ResultView/TRDataTable used in generic JobDetail: eight categories and290
candidates, with pagination. No new fund frontend/framework is added. This is
SSR structure, not rendered browser/interaction, performance p95 or live Manager
artifact-grant acceptance. Pure dates remain source strings; research date,
source calendar and visitor display timezone stay independent.

Normal hooks91 passed, focused14 passed. Final r4:1.36s, peak RSS188465152B,
owned state2178720B. Raw receipt SHA256:
`ea9911f47fc0b3bb3128fc0b79cb11a670f9748769e403a6170c6ec2b1473a70`.
See [actual receipt and remaining gaps](../audits/443-v16-closeout-local-2026-12-03.json).

## Formal integration still required

The default executor/normal Run analysis registry does not yet contain this
source-projection mapping; do not describe the fixture as a registered production
Job type. Next integration must bind a trusted source-owned task/installation,
accepted immutable inputs and actual source worker to existing Manager/Job
mechanisms. Another device cannot consume these absolute local paths implicitly.
Then verify authenticated HTTP/AMQP/central artifact persistence/grants/readback,
reuse existing schedule/event/attempt/notification/resource policies, and test
actual JobDetail paging in a browser before version-compatible release.
No new scheduler, approval chain or TrialPlan prerequisite is introduced here.
LeoMax identity package remains sealed and reserved for the coordinator's run.
