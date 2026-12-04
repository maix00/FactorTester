# TradeResearch / Nautilus upstream assessment — 2026-12-04

The initial source audit below is followed by isolated compilation evidence.
This is not a runtime upgrade or production qualification. Official release metadata selects `v2.0.0rc10` / `09d9233f940a52eeba235063367dc3338cd15313`
as the latest published candidate (prerelease, Nov 30). The current tested fork
remains `850675772f632ceeb7f81dd7a42f645bff72e270`. The earlier quoted
`fd9b4e1ea4` is an ancestor, not the current pin.

Full comparison uses merge base `c6e6ff1a7bb0c10e9b3dc4d1996ab7610056be25`:
**18 fork-only commits, 796 candidate-only commits, 70 fork-modified files,
5847 insertions / 207 deletions**. The complete path/commit/diff-digest and
same-path function-name inventory is
[443-nautilus-rc10-fork-delta-2026-12-04.json](443-nautilus-rc10-fork-delta-2026-12-04.json).
It inventories 47 added `pub` function declarations (including restricted visibility); eight names also occur
in the candidate at the same path. Name presence does not establish public
visibility, equivalent semantics or a callable replacement. During the initial source audit no checkout, reset, merge, native compilation,
wheel download or pin change occurred. The subsequent isolated checks below do
not change the current vendor pin or installed extension.

## Every fork commit and replacement direction

| Commit | Intent | Candidate assessment / next action |
| --- | --- | --- |
| 3062db1d11 | Lot-aware accounting and settlement basis | Candidate has correction/replay events and proportional open-lot reduction; that is not evidence of selectable FIFO/close-today/official daily settlement equivalence. Retain intent until account tests prove replacement. |
| d0c6a0a7f6 | Next-Bar-open and OHLC allocation | Candidate declares bar execution/adaptive ordering. Compare intent with scheduling/order-time semantics; preserve default matching and optional policy behavior, not a second matcher. |
| f4679571b4 | Per-instrument cost basis | No same-name fork API replacement established. Carry the explicit accounting contract into candidate tests; do not infer cost-basis policy from generic position replay. |
| 31fff2f1c3 | Apple compact-unwind linker fallback | Build-only delta; retest supported Apple toolchain before dropping. No relevance to trading rules. |
| 6800ea1150 | Strategy-family trading-rule extensions | Split application policy from native account/execution necessities. Verify offsets, fee timing and transfer semantics separately; do not copy the retired Python engine. |
| b6dddd2d06 | Bounded timestamp-aligned catalog queries | Prefer upstream streaming/custom catalog hooks where sufficient. Preserve global ordering, memory bounds and Arrow ownership as measurable requirements. |
| 55012adc32 | Native configured-engine catalog replay | Candidate `BacktestNodeBuilder`/catalog factory registry is the first replacement direction; qualify its streaming path before deleting bounded hooks. |
| 01a1e56793 | Per-source counts without per-row bookkeeping | Compare upstream counters with exact source-count contract; API names alone do not prove source attribution. |
| 1c4c1b83c0 | One downstream Python module entry | Keep the Alpha/Nautilus composition boundary while checking candidate PyO3/features. Avoid duplicate native runtimes or per-Bar Python conversion. |
| fd9b4e1ea4 | Native replay and Arrow normalization hooks | Prefer candidate catalog factory/Arrow interfaces; preserve binary schema/ownership tests. Not a license to return to Python row conversion. |
| 2741f673c2 | Bar volume participation cap | **Not equivalent to upstream VolumeSensitiveFillModel**; see below. Retain intent and default isolation. |
| 5bd2da18b4 | Count results without copying positions | Candidate same-path `position_snapshots_total_count` absent. Check candidate result-count path before replacing the memory optimization. |
| 6a00739bd6 | Borrow archive frames for report batches | Candidate same-path borrowed frame accessor names absent; adapt to candidate snapshot representation with bounded report tests. |
| 5cdb2a4a05 | Archive-frame own-ID assertion | Preserve the archive identity invariant in equivalent candidate tests; an assertion need not become a permanent production patch. |
| fd730b85fc | Reserve opening/closing history slots | Allocation optimization, not account policy. Remove only after representative allocation/RSS comparison establishes no regression. |
| 105ae2fa90 | Borrow accounts/positions for portfolio analysis | Candidate same-path borrowed analyzer constructor absent. Preserve report output and peak-memory checks when adapting. |
| 313d3a03bc | Native fee-model install before instruments | Candidate same-path public engine entry absent. Check supported builder/exchange composition before retaining a fork API. |
| 850675772f | Opt-in effective-dated instrument updates | Candidate has **pub(crate)** exchange update, not the same public engine event contract. It rejects certain option variation-term changes. Verify historical multiplier/margin/tick events with open positions, ordering and opt-in behavior. |

The disposition above is an implementation direction, not a declaration that
all 70 files have undergone complete semantic review. Unproven equivalence
never authorizes patch deletion.

## Concrete semantic comparisons

Candidate `crates/execution/src/models/fill.rs` documents/implements
`VolumeSensitiveFillModel`: 25% of recent volume at best price, minimum one,
and unlimited liquidity one tick worse. This is different from the current
Bar participation model's total Bar budget; substitution would change fills.
The current `test_nautilus_bridge_volume_participation.py` is therefore a
required equivalence contract, not removable duplicate coverage.

Candidate `crates/model/src/position.rs::reduce_open_lots` proportionally
reduces remaining lots. Generic lot/correction terminology alone does not
establish the configured FIFO and exchange close-offset semantics used here.
Candidate continuous futures already offers forward/backward ratio/spread
adjustment and explicit roll transitions. Keep that engine-owned functionality;
Alpha still owns factor composition and its ratio inputs. Bundle-provided
precomputed data and clock/source identity remain TradeResearch binding
responsibilities, not a second continuous-futures engine.

Candidate `crates/backtest/src/node.rs` has a catalog factory registry and
builder. Use these extension points first in a future candidate adapter
prototype. Candidate `exchange.rs::update_instrument` is `pub(crate)`, so its
name match does not expose the public engine API needed by downstream code.

## Tested now, and what is not qualified

**177 passed** on the installed current pin: volume participation, position
offsets, historical fees/rules, catalog replay, factor replay, strategy-family
replay and native configuration contracts. No native rebuild was needed.
Existing real T/TL receipts and the separate read-only IC formula/hash receipt
remain scoped evidence; they are not a new rc10 replay.

The candidate is not yet demonstrated compatible with the downstream native
runtime. Its Position/PortfolioSnapshot and cache/query interfaces and storage
schemas changed. A complete candidate T/TL trade/IC/account/history regression
requires a resource-approved isolated build and the frozen source/metadata
coverage. Do not advertise rc10 as deployable, install it into this environment
or remove unmatched deltas based on this source audit.

Next dependency slice: upstream catalog factory prototype → typed native
binding/build compatibility → archive/account/settlement and default-matching
checks → identical frozen T/TL batch/incremental replay and IC → historical
Job/chart readback → resource comparison → fixed gitlink/artifact release.
Research remains usable on the current tested pin; this is a release dependency
qualification, not an experiment approval gate.

## Reproduction and official sources

Read-only commands: `git merge-base HEAD v2.0.0rc10`,
`git log --reverse v2.0.0rc10..HEAD`, `git diff <merge-base> HEAD`, and
`git show v2.0.0rc10:<path>`. The JSON includes per-file diff hashes. Review the
entire merge-base delta, not only the most recent eight commits.

- [Official rc10 release and breaking changes](https://github.com/nautechsystems/nautilus_trader/releases/tag/v2.0.0rc10)
- [Candidate fill models](https://github.com/nautechsystems/nautilus_trader/blob/v2.0.0rc10/crates/execution/src/models/fill.rs)
- [Candidate position accounting](https://github.com/nautechsystems/nautilus_trader/blob/v2.0.0rc10/crates/model/src/position.rs)
- [Candidate catalog node](https://github.com/nautechsystems/nautilus_trader/blob/v2.0.0rc10/crates/backtest/src/node.rs)
- [Candidate continuous futures](https://github.com/nautechsystems/nautilus_trader/blob/v2.0.0rc10/docs/concepts/continuous_futures.md)

## Isolated native qualification, subsequent stage

[Machine-readable build and compiler receipts](443-rc10-stage1-build-2026-12-04.json)
record an independent worktree at upstream rc10, now local candidate commit
`a5d8b4a89d`. With Rust 1.100.0 isolated under the owned qualification directory,
`cargo check --no-default-features --locked` passes for `nautilus-core`,
`nautilus-model` and `nautilus-common`. The last common check also uses `--offline`.
The unchanged global stable toolchain remains 1.99.1.

The original common check failed with warnings denied: `regex` was a production
dependency but its only use is the `#[cfg(test)]` matching oracle. The candidate
commit moves it to dev-dependencies; the oracle and warnings-denied check remain.
No full upstream test suite, Python bindings, wheel, ABI or full T/TL replay was
qualified. No upstream issue/PR or push was made. The installed production fork
extension and its SHA-256 remain unchanged.

Actual compiler probes against candidate metadata establish these narrow facts:

- Existing public `Position.instrument_id` and Cache order/position total-count
  APIs compile. Our count-results patch already uses the latter upstream APIs;
  no new duplicate counter is needed.
- `PositionCostBasis`, `Position.margin_reference_price()` and
  `Cache.position_snapshots_total_count()` are absent (`E0432`/`E0599`). These
  are not evidence that a different upstream API could never replace them.
- `position_snapshot_ids(instrument_id)` filters archived IDs through positions
  still present in `self.positions`. It neither counts all archive frames nor
  proves equivalence after position eviction. Preserve bounded archive counting
  and report borrowing until equivalent account/history tests pass.

The first cache probe omitted the proc-macro shared-library search directories
and failed with `E0463`; its receipt is retained separately. Repeating with all
actual metadata/library directories produces the positive and negative API
results above. This setup failure is not an upstream incompatibility.

Resource controls used one Cargo job, two Rayon threads, disabled incremental
and debug information, sampled process-tree RSS with a 3 GiB cap and 64 MiB
reserve, and bounded owned target admission. These are configured concurrency
limits, not an OS CPU quota. Peak sampled RSS was about 1.00 GiB during the first
common check. Core took 91.56s, model retry 9.82s, fixed common 5.13s; these are
single local qualification measurements, not stable performance benchmarks.
A model attempt stopped at the disk admission threshold and was resumed from
its retained dependencies; no full rebuild was performed.

Only reconstructible owned incremental/composition outputs were removed,
retaining installed extensions, source, dependencies, wheels and market data.
They reclaimed approximately 1.78 GiB. The latest host+candidate targets total
3,117,711,360 bytes (under their original 3 GiB limit). Isolated toolchain/source
and shared registry growth are also recorded separately; that pair-of-targets
limit must not be presented as the size of every native cache. No limit was
raised and no production runtime was replaced.
