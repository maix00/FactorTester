# Actual T/TL factor execution without trading

Actual market receipts were independently verified: 22 physical contract footer
candidates, all current roll columns, stable immutable SQLite, and zero swap/OOM.
Missing lifecycle/history tables and missing SETTLEMENT_PRICE in the existing
term table prevent a claim of complete trading conditions. The source-owned
Local manifest fingerprint matches the admitted Linux image.

Mac public metadata provides exactly two lifecycle records (T2403/TL2403) and
20 existing T/TL rule rows effective no later than 2024-01-02. The 15045-byte
supplement preserves source function/query date, official source URL, notice ID,
effective date and later collection date. It excludes raw_json, raw_note,
accounts, source code and all price data. Some historical contract-table facts
are retrospective assertions; the supplement is recorded provenance, not new
independent source verification or certification of complete trading rules.
The original SQLite files are not copied or modified. No new historical table
is created. The supplement is not used to place any orders.

The next executable step is an explicitly **non-trading** factor probe on the
actual existing LeoMax T/TL data for 2024-01-02 09:31–10:00 Asia/Shanghai. The
existing old Parquet files have 147390-row groups; current source code rejected
these before reading. The payload includes the reviewed source-owned reader
patch, iterating Arrow in 2048-row batches without materializing a full row
group. It preserves source ordinals, exact clocks, duplicate checks and existing
source adjustment semantics. It is imported from the separately readonly-mounted
payload directory, not installed into or written over the image or sealed tree.

The executable performs:

1. Actual Linux/native identity and 1 GiB/no-swap cgroup checks; auxiliary code,
   public metadata and expected source inventory SHA checks.
2. Full before/after SHA-256 and stable file signatures for exactly five existing
   files: two primary minute signals, T2403/TL2403 physical minute files and the
   roll map. Combined bytes must be <=64 MiB. It also checks sizes/footers against
   the actual prior LeoMax receipt and the known full roll hash, rejecting drift.
   Market files never leave the readonly existing root.
3. Exactly 30 consecutive minute clocks for each product, exact physical contract
   identities and OHLC agreement with the source's causal multiplier.
4. Alpha Rust `roll_ratio_factors` recomputes the causal **prefix** from its original
   anchor. Stored backward factors must match. Perturbing the current segment's
   future ending close must not change that prefix. No future roll rows enter the
   prefix. This is source causal-column validation, not a realtime roll test.
5. Canonical bridge `precompute_factor_series` and the native incremental Actor
   compute a three-bar rolling mean, with identical factor traces. Both retain
   the first two NaN rows. Each replays 60 actual Bars/30 two-product slices.
   A native observer consumer's trading start is outside the whole window;
   generated order count must remain exactly zero. The tiny dummy CASH venue is
   an internal observer scaffold, not a futures trading/accounting model.

The data-source-provided causal column is reused in this **non-trading** input
probe; realtime adjustment operators, actual rollover, orders/fills, historical
accounting and CouchDB/RabbitMQ/Keycloak publication remain unqualified. This
fixture is not a simulation/live trading configuration. The original trading
requirements and production configuration are not relaxed.

## Run on LeoMax

Extract the new microbundle into `C:\Users\22805\Acceptance\tr443-real-factor`.
Check the transfer archive SHA-256 and manifest file hashes before running.
It contains three scripts, one public metadata JSON and one expected-inventory
JSON; no wheel, image or market data. No new dependency is needed.

```powershell
$base = 'C:\Users\22805\Acceptance'
$patch = Join-Path $base 'tr443-real-factor'
$manifest = Get-Content -Raw (Join-Path $patch 'manifest.json') | ConvertFrom-Json
foreach ($item in $manifest.files.PSObject.Properties) {
  if ((Get-FileHash (Join-Path $patch $item.Name) -Algorithm SHA256).Hash -ne $item.Value) { throw "Changed input: $($item.Name)" }
}
$passed = @(Get-ChildItem $base -Recurse -Filter result.json -File | Where-Object {
  (Get-FileHash $_.FullName -Algorithm SHA256).Hash -eq '23ed77e1ac253420b0835436f13ca4d458d3d4c3bd389fcac4650315a52969c9'
})
if ($passed.Count -ne 1) { throw 'Select the exact original successful phase1 receipt explicitly if duplicated' }
python -I -X utf8 (Join-Path $patch 'resume_leomax_phase1.py') --bundle-root "$base\tr443-phase1-43acf16a" --archive "$base\443-leomax-phase1-2026-12-02.tar" --failed-receipt "$base\tr443-phase1-result-f496bf77\result.json" --phase1-receipt $passed[0].FullName --market-root 'D:\Documents\GTHT-Data' --market-audit-script (Join-Path $patch 'verify_leomax_factor_inputs.py')
if ($LASTEXITCODE -ne 0) { throw 'Factor probe failed; preserve new receipt and stderr' }
```

Keep all previous receipts unchanged. Native ID stays
`sha256:310e1081311478563faf80ee7ff5e2bc2f53c3d40bc057f3b786dc26fe65b757`.
Mount preflight, readonly rootfs, 1 GiB/2 CPU/no network/no swap, 64 MiB tmpfs,
120-second probe timeout and the original cumulative 4 GiB baseline/256 MiB
reserve remain unchanged. Total future five-service cap remains 5808 MiB.
No build/pull, formal node/source registration, production connection or external
trade occurs. Windows/permission failures stop without endpoint fallback.

Preserve the printed new result.json, phase1.json and stderr. A pass must contain
`operation=non-trading-real-factor-probe`, payload code/metadata hashes,
`traces_equal=true`, 60 Bars and 30 slices for each mode, orders=0, default initial
NaNs and unchanged full file snapshots. Source bytes may differ between Mac and
LeoMax; each machine must validate its own exact snapshot. Do not compare a Mac
hash as a substitute for LeoMax's actual receipts.

Mac real-source native validation passed with no Rust rebuild. Canonical bridge
catalog/precompute helpers match the sealed image source. Focused source tests
and normal hooks are retained separately; the final Linux run remains pending.

## Legacy physical identity compatibility

The first actual Linux factor attempt reached the physical T2403 input and
failed because the old physical file lacks `contract_uid`. The prior 22-file
footer receipt retained required-field/clock summaries, not full column names;
Mac schema cannot be presumed identical to LeoMax. Source-owned preprocessing
already documents `unique_instrument_id` as the historical UID column.

Apply the small physical-schema patch to the external `tr443-real-factor`
directory (including its new manifest), then repeat the same command. The
source-owned `minute_compat.py` checks the actual header/rows and exact portable
filename against the frozen UID. It accepts canonical UID, verified legacy full
unique UID, or a verified row exchange+full contract-symbol pair. Contradiction,
null identity, missing independent identity, wrong file or clock fails. It never
infers identity from the filename alone. Compatibility is normalization in
bounded Arrow/MarketBar memory; no source file or canonical bridge reader is
changed. Canonical reader's missing-contract_uid rejection remains tested.

The new result records each selected physical schema and identity profile plus
the compatibility module SHA. Extra identity columns must agree even when a
canonical UID exists. Factor calculation, complete source hashes, causal-prefix
validation, strict zero-order mode, image/auxiliary hashes, readonly mounts and
the original resource/disk budgets remain unchanged. No actual legacy file rows
have been claimed verified until the next Linux receipt. Normal hooks passed
115 tests; focused adapter/factor/resume tests passed 21.

## Readonly-root cache admission

The next actual Linux attempt passed identity normalization but reached the
host input cache's default `/.cache`, which cannot be created on the readonly
root. In this fixture `/shared-cache` is the **readonly original data mount**;
it must not be made writable or treated as cache storage. Direct physical
Parquet reading alone would not resolve canonical replay's batch-admission
cache initialization, so the fix configures the existing shared-cache facility.

Apply the cache-root microbundle to the external factor directory, including
its complete updated manifest, then repeat the original command. No image,
source data, old evidence or production configuration changes. No HOME override.
The existing 64 MiB `/tmp` tmpfs contains a fresh private cache directory, capped
at 8 MiB Arrow bytes, 1 MiB per entry, one consumer and an explicit isolated
server/authority/owner/device scope. The actual cache policy/root/key is checked,
a write/delete probe tests permission, and all scratch is removed on exit.

Before any market read, the host inspects readonly rootfs and exact 64 MiB
scratch config; Linux mountinfo must independently confirm root/source readonly
and `/tmp` writable tmpfs. The receipt retains actual cache location/scope,
limits, used bytes, cleanup result and mount evidence. The original 1 GiB cgroup
includes tmpfs pages; original CPU/no-swap/network/disk baseline limits remain.
Local tests cover rejected mounts/changed scratch size and real Mac replay
under the bounded cache; actual Linux readonly-root proof remains pending retry.
