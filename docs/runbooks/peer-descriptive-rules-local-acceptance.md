# Actual descriptive peer-window rule acceptance

This advances beyond the earlier daily-rank smoke. It reproduces the two frozen
v15 FOF cohorts' actual common-window wealth curves, cumulative return, maximum
drawdown, group mean, linear q20, median drawdown, peer return difference and
retain/exclude/watch status. It uses existing public Alpha expression primitives
and ordinary FactorFamily source, planning, Job dispatch and retained outputs.
No new operator, evaluator, fund framework, registry or infrastructure is added.

## Definition and source boundary

Frozen source: handoff `367a067eab46e55fee31`, candidate `f808920ad88d3473`,
reader commit `4920300c54a5846a1f9552f410cf32d9bf14c091`. The two disjoint
four-share groups keep their own source manifest membership, not the shared
broad peer label. Both use exactly 64 common economic dates, Aug25–Nov30.
Actual publication/availability remains unknown; reading is after capture.

The selected eight source windows have no **recorded** cash/action entries after
the initial endpoint. All NAVs are positive/complete and NAV ratios reconcile
with source reported growth at its declared tolerance. Thus, in this bounded
case, normalized unit NAV equals the source's reinvestment-proxy wealth curve
within floating-point error. The verifier compares the entire curve against
hashed original source output. This does not generalize dividend/split handling,
prove that no unrecorded action exists, or certify an investable total return.
Cash source clocks outside these selected windows retain their known defect;
v16 source-owner correction remains separate.

The complete recipe uses Alpha's native scope, cross-section, rank, comparison
and conditional primitives. Window/cohort count and q are frozen explicit inputs:

- `W = NAV / first_NAV`; cumulative return `R = W - 1`.
- Running drawdown `D = W / prefix_max(W) - 1`; max drawdown is `prefix_min(D)`.
- Peer mean is the equal-weight mean of this exact four-member group.
- q20 and median drawdown use linear interpolation at `(n-1)*q`.
- Retain if `R > mean(R)` and drawdown is at least the group's median drawdown.
- Exclude weak observation if `R < q20(R)` and `R < mean(R)`; otherwise watch.

These are the source's descriptive equity-style FOF rules. Higher negative
maximum drawdown means less severe loss. Strict threshold equality stays watch.
Prefix calculation explicitly selects `min_periods=1`; no default warmup behavior
is changed. Missing any peer/day leaves the entire cohort's subsequent frozen
window outputs NaN, rather than silently resuming or shrinking the denominator.
Generic prefix tests show future observations do not alter previous results.
No public RunSpec schema is changed. Source prices/rules and factor execution
remain decoupled: only an ordinary source-qualified ResearchColumn enters Alpha.

## Execute and inspect

```sh
/opt/homebrew/Caskroom/miniconda/base/envs/GTHT/bin/python -B \
  -m tests.benchmarks.verify_peer_descriptive_rules \
  --handoff /Users/maxdeux/.hermes/workspace/fund_scraper/out/research/fund_provider/handoff/367a067eab46e55fee31/job_handoff.json \
  --provider-root /Users/maxdeux/.hermes/workspace/fund_scraper \
  --state /tmp/tr443-peer-rules-fresh
```

Use fresh owned state and reader sibling. Data/evidence are checksummed before
and after, with no fetching/source edits/native build or network service access.
The existing local fixture identity is explicit; this is not Manager/Keycloak
submission or a bypass of the paused owner guard.

Eight metrics x two cohorts run as 16 ordinary local planned/dispatched Jobs.
Every real retained curve agrees with direct native output and fresh artifact
hash readback. Their actual 64 output series pass the existing frontend model
(64 civil dates, non-Bar); browser rendering is not asserted. Metric/state
semantics are in each group's frozen configuration and comparison evidence.

Final r3 owned evidence includes complete portable FactorFamily source for all
16 definitions under `authored/{original,c800}/`, plus per-group `method.json`.
These are exported from the actual own fixture JobSpecs; no dependency on the
test recipe module is shipped in those factor sources. Installation identities
remain fixture-scoped and must not be submitted as another user's installation.
A future authorized source refresh can bind a new snapshot/window through the
same normal factor/Run/Job mechanisms; no production monitoring schedule is
created by this acceptance.

## Actual result

| Group | Retain | Exclude weak observation | Watch |
|---|---|---|---|
| Original | 006297,006880 | 011557 | 012386 |
| C800 | 010866,013539 | 010277 | 012508 |

All eight statuses match the original source exactly. Entire source wealth and
peer curves match within2e-12; final compared metric max error is1.22e-15.
R2/r3 configuration/input/JobSpec/artifact hashes match. Normal hooks112 passed;
focused11 passed. A missing-history test failure was corrected in the recipe
before the final repeat, without changing any Alpha operator or native wheel.

Final actual r3: 18.53s, peak RSS385,728,512 bytes; runtime-owned state1,373,664
bytes before exporting the authored sources. Original receipt SHA256:
`a274175966542b6c4b54a1feb1d3d2b36f2a429e183370882a47b3c9b351922e`.
See [actual per-share comparisons and Job hashes](../audits/443-peer-descriptive-rules-2026-12-03.json).
Historical qualifications, true underlying exposure, paid fees, official parent
IDs, predictive validity, managed HTTP/AMQP/CouchDB, rendered UI and production
monitoring remain unproved. Zero orders; LeoMax/authentication/production untouched.
