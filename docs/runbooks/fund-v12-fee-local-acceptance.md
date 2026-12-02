# Source-owned observed fees: local v12 compatibility acceptance

Use the GTHT environment and an explicitly trusted source checkout. The source
handoff/snapshot is read only; registry metadata, SQLite, frozen factor and output
artifacts use a fresh local state. The driver blocks socket connections. It does
not install or register a production Bundle, authenticate a user, publish to a
queue/CouchDB, or execute orders. It is separate from the running LeoMax chain.

```sh
python -B -m tests.benchmarks.verify_fund_fee_snapshot \
  --handoff /absolute/source/handoff/fc271429741eebc83ff4/job_handoff.json \
  --provider-root /absolute/trusted/fund_scraper \
  --state /absolute/fresh/local-state
```

The driver verifies source receipt/evidence/file hashes and the provider reader
files against the handoff's Git revision. Platform imports retain precedence:
adding the provider before the platform would shadow its `tools` package. This
is a caller environment issue, not a change to either repository's module API.
The driver enumerates Bundle members and numeric declarations through the existing
BundleInstallation/ResearchColumn registry and reader, with no new column enum.

Capture as-of is frozen to the handoff's actual observation instant, never a
historical fee-effective date. Same-instant UTC/Taipei readings must match;
the exact first capture boundary excludes the row; historical PIT fee rows must
remain zero. Null management/combined quotes remain null, custody remains numeric.
All source files and original snapshots remain unchanged. The combined quote is
annual_fraction and is not deducted from NAV again or treated as actual paid fees.

25 ETF and66 enhanced300 input scopes come from checksum-bound source release
files. Each input value must match its own declared cohort; no cross-category
ranking occurs. For the25 ETF, the existing Alpha `ColumnRef(...).cs_ordinal_rank`
uses descending high-fee warning order with deterministic ties, matching the
independent source output. Rank1 means higher quoted fee warning, not a preferred
investment or proved forecast. There are no future labels/IC/return claims.

The same frozen expression is executed via the existing local JobRepository,
planner and direct-dispatch research runner fixture. A fresh repository reads the
retained output hashes; its series must match direct native execution. Local
fixture owner fields explicitly say they are not Keycloak-validated. Production
authority is not inferred from this fixture. The old v2/v3 NAV acceptance reuses
the same extracted local execution helper; its input contract is unchanged.

For v12, the actual full snapshot has40473 NAV rows; the handoff also carries a
19383 factor-input marker. That marker is not used as a full-snapshot row count or
as an instruction to truncate source data. Source count, selected cohort counts,
units, availability mode and binding hashes are reported separately. No older
handoff/version is overwritten. Native computation uses the installed Alpha Rust
compiler; the benchmark's comparisons are independent acceptance oracles only.
