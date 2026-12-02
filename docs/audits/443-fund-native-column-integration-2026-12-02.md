# TradeResearch non-Bar research input implementation and real source check

Observed 2026-12-02; implementation base `8662276fc`, source snapshot
`3dad5334b6fff4ee3063`. No production registration, source updates, trades,
market copies, new images or native builds. The fund repository was read only.

## Implemented boundary

`traderesearch_data/research` separates product identities, parent relationship
evidence and versioned taxonomy memberships. Catalog projection preserves unknown
or name-proxy parent status, provenance and source clocks rather than promoting
proxies into proven legal economic entities. A/C shares remain separate.
Installation identity accompanies the catalog, including authority/node and Bundle
metadata fingerprint. This function projects a trusted installed reader's snapshot;
it does not register it in a Manager or add an HTTP route.

ResearchColumn freezes installation, member, declared column, products, snapshot,
content revision, availability mode and actual decision timestamp when applicable.
read_column validates Bundle/package fingerprint, member/product binding, declared
field, receipt/count/checksum and the selected rows' clocks. Strict historical mode
rejects returned rows missing either publication or availability proof. Capture
mode requires a real capture/snapshot proof strictly earlier than the decision.
Economic dates remain calendar labels, never inferred publication times. No missing
rows are filled or historical clocks synthesized. Row admission is bounded; a plugin
must separately bound its own I/O, because a list-returning reader can allocate
before returning. Current source snapshots are small; this is not a large-source
streaming benchmark.

`server/jobs/factor_analysis/research_columns.py` loads audited columns once into
Alpha's existing column-input protocol and invokes its Rust panel compiler. It
adds no operators or trading semantics and does not coerce NAV to futures OHLC.
The input is an internal audited object, not an accepted client-supplied JSON
assertion. Caller authorization and installation resolution remain required.
Missing numeric observations stay NaN. Source-qualified columns from distinct
nodes/installations retain distinct expression identities. Panel cells are bounded.

Focused tests exercise source/schema/revision changes, unknown/future/naive clocks,
checksums, duplicate product/day revisions, parent cycles, parallel taxonomies,
actual native ordinal ranking with deterministic ties and missing values, and
prefix causality. Python column fallback is forbidden by the native adapter test.
The Python rank in the acceptance script is an independent test oracle only.

## Actual source result

Raw structured result: `443-fund-catalog-native-rank-2026-12-02.json`.
The trusted fund reader verified its immutable snapshot file hashes.

- Catalog: 19 objects (10 shares and 9 unproven name/company portfolio proxies),
  10 parent edges retaining `current_name_proxy_not_official`, 10 classifications
  under the provider's versioned `eastmoney.observed_fund_type` taxonomy.
  The platform has no permanent eight-category enum.
- 538 rows from the handed-off nine NAV share inputs; normalized SHA-256
  `9e0d402ad17734028e7c8ae295e220c914529487f7ef33d8bfdefffeade30762`.
  The handed-off CSV SHA also matches. Money income is not treated as NAV.
- Strict historical as-of read: 0 rows, 538 excluded for unknown availability.
  Observation-after-capture read: 538 rows at the actual recorded UTC observation.
- Real Alpha Rust cross-sectional ordinal rank: 60 economic dates × 9 products,
  equal to the independent rank oracle, including missing observations and ties.
  This ranks the explicitly named provider daily-return field; it does not certify
  total-return/reinvestment semantics or forecast ability.
- Local elapsed time approximately 0.29 s, one warm local sample including source
  loading and native computation. No peak-RSS or browser/network p95 was measured.
  No full backtest, IC labels, platform Job or production persistence is claimed.

## Exact remaining connection work

The actual source Bundle remains schema v1. It has member/product bindings but no
`data_columns`. Formal ResearchColumn binding correctly reports
`source must declare this typed column`. The diagnostic native calculation reads
the source's explicit handoff fields directly, so it is not evidence that the new
platform-bound input already works with that old manifest.

The source owner should publish a new immutable schema-v2/v3 manifest revision
with declarations for its supported numeric NAV/return/income/benchmark fields,
including source_column, value_type, factor-name token and actual adjustment
semantics. Existing schema rules support non-Bar market_data with frequency=null.
Do not invent native CA/CLOSE aliases or claim provider growth is certified
reinvested total return. Changes must produce new package/metadata fingerprints.

After that revision, platform work still needs installation-backed catalog/column
offer discovery and an ordinary factor-evaluation planning/dispatch input branch,
using the existing frozen factor resolver, Job state/artifacts and source visibility.
The native adapter is reusable there; a separate fund Job database, queue, factor
engine or mandatory TrialPlan approval would duplicate existing infrastructure.
No HTTP execution path was added that could import an arbitrary source module or
read client-provided filesystem paths.

Web timestamp utility now preserves civil dates and defaults to the device zone;
market chart selection now defaults to system rather than product time zone, with
explicit product/UTC overrides retained. Tests cover Taipei, Paris and New York
DST. Other chart-local formatters and retained date-only plot metadata still require
a full audit; this slice does not claim all pages or chart interactions are done.
Exchange sessions, source clocks, research paradigm timezone and UTC audit timestamps
are unchanged. LeoMax continuation is owned by the coordinating chat; no retries
or image work were performed here.
