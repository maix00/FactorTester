# TradeResearch fund integration: short read-only interface check

Draft for coordination with fund_scraper; no API/schema publication or separate
fund repository changes. #443 LeoMax execution remains the immediate task.

Existing reusable TradeResearch interfaces, verified in this source tree:

- `traderesearch_data/bundles.py`: engine-neutral BundleManifest, member columns,
  labels, product bindings, semantic adjustment metadata and manifest fingerprint.
  `sources/registry.py` discovers JSON without importing connectors. Bundle is
  数据源丛; installed package identity is distinct from a data snapshot revision.
- `traderesearch_data/execution.py`: BundleInstallation binds authority, node,
  installation, owner and package version/fingerprint. Existing BarOffer is
  specifically a bar delivery contract; NAV must not be disguised as a futures
  Bar or registered through the Local futures member.
- `tools/products/Product.py`: generic product/data view boundary. No dedicated
  Fund product class or installed fund Bundle was found in current source scan.
- Alpha vendor `factor/operators/cross_sectional.py`: cs_rank, cs_ordinal_rank,
  cs_group_rank; generic factor expressions/composition and Rust operators are
  reused. Nautilus family strategy sizing/order rules are not fund screening.
- `server/jobs/factor_analysis`, `server/jobs/ic_analysis`,
  `tools/analytics/factor_analysis`: existing factor evaluation and cross-sectional
  IC/forward-label machinery. Fund support needs explicit input/return-label and
  availability contracts; existing default close/return assumptions are not
  automatically NAV-safe. No second factor/IC implementation is proposed.
- Existing Run/Job planning, execution targets, evidence/reports and React product
  selectors can host a fund-specific adapter/view. Fund worker capability must
  use generic factor inputs; it must not require Nautilus venue/contracts/fees.

Minimal proposed cross-repository contract (version 1, not implemented here):

1. The selectable product identity is a **fund share class** with canonical
   registry-qualified code/ISIN and currency. A/C classes are distinct products,
   linked to an economic portfolio entity by an explicit registry relation.
   Similar names do not establish equivalence. Economic-entity aggregation and
   share-class deduplication are explicit research choices, never silent removal.
2. Fund type and benchmark are effective-dated classifications/relations, not
   permanent identity fields. Preserve effective, announced, available and
   revision times; changes must not rewrite prior research snapshots.
3. Source-owned members declare typed columns: unit NAV, accumulated NAV,
   distributions/reinvestment total-return series and policy, money-market income
   per unit and quoted yield basis, fees, assets/shares. Declare units, currency,
   economic period, publication/availability clock, missing/suspended state and
   correction/version semantics. Quoted annualized money yield is not a price
   return column. Total-return/fee policy is an explicit FactorParam/column ref.
4. Stable share identity is independent of provider. Each selected column keeps
   Bundle/member/installation/node, package semantic version/fingerprint, data
   revision/content hash and actual coverage. Semantic compatibility does not
   imply identical bytes; two sources for one product are explicit alternatives.
   Freeze these refs for a Run, not arbitrary local filesystem locations.
5. fund_scraper first delivers a versioned **universe/list contract** plus a light
   view: schema_version, snapshot_id/revision, as_of and available_at, canonical
   share ref, economic entity ref, classifications/benchmark refs with effective
   times, source-member/installation refs, typed column capabilities, coverage,
   provenance and unavailable reasons. No credentials or original document paths.
   Parser/storage ownership remains in that repository; platform owns generic
   catalog, node, factor, Run/Job and evidence adapters.
6. Initial platform integration is source discovery + share selector + frozen
   daily/as-of column inputs. Existing Alpha computes cross-sectional ranking and
   grouping; fund domain owns universe, tie/missing policy and entity aggregation.
   Then reuse IC with explicit realized total-return labels and label maturity,
   including dividends, survivorship and availability-time tests. A dedicated
   lightweight fund screen view uses shared React layout/components/navigation.

Gaps requiring an implementation Issue before cross-module changes: fund product
identity adapter; versioned external universe schema and translation labels;
NAV/as-of typed column reader and engine-neutral non-bar offer/binding capability;
publication/revision-aware timeline; explicit fund forward-label adapter; fund
screen runner/view integration. ADR-184/188 provide architectural direction, not
proof these fund-specific contracts already exist. No duplicate broker, database,
node registration protocol, factor engine or research report store is needed.


## Classification and research infrastructure clarification

The current eight-class taxonomy is only a versioned default paradigm. Fund
share/economic identities are independent of classification. A membership must
bind taxonomy_id/version, stable category ID, rule version, source, effective
interval, announced/available time and data revision. Multiple paradigms,
multiple labels and user-defined groups can coexist. Benchmarks and comparison
universes are separate configurable references. Each screen/factor Run freezes
the chosen taxonomy version and scope; new classification cannot rewrite old
snapshots. No eight-value enum belongs in Product identity, Bundle core, Alpha
operators or permanent UI schema.

Parameter variants, optional experiment organization, Run/Job execution,
comparison, evidence and reports belong to TradeResearch's generic research
infrastructure. ADR-156/157 and CONTEXT already remove TrialPlan as a prerequisite
for ordinary Run/Job/Evidence creation. Do not introduce a new mandatory fund
plan or approval workflow. A practical first loop is: select a versioned share
universe and explicit as-of columns -> run an exploratory rank/parameter variant
-> inspect/compare actual outputs -> freeze a chosen configuration for validation
and report the evidence. Optional plans organize work; they do not authorize it.

Existing RunSpec freezing, actual source/permission checks, availability-time
and label-maturity checks, bounded resource/data-integrity guards, and production
or release authorization remain necessary. Formal validation/holdout claims
need their actual configuration and evidence; exploratory runs need not claim
that status. The remaining integration work is the source/label/view adapter and
any demonstrated generic comparison gap, not another parameter-plan/task/evidence
system. This clarification is a proposal audit; no new gate or fund code was added.
