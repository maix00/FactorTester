# Bind existing LeoMax data: read-only admission before replay

The transferred Linux phase-1 receipts independently pass raw-byte hashes,
cross-file comparison, native identity, cgroup, IPC and original-baseline disk
arithmetic. See the [verified receipt](../audits/443-leomax-phase1-verified-2026-12-02.json).
This verifies runtime/transport, not factor execution. No additional image or
wheel is required for this admission step.

## Current code versus observed LeoMax layout

| Observed on LeoMax (operator inventory) | Current code contract | Conclusion pending actual footer run |
| --- | --- | --- |
| Windows code `0dd425eb7`, September 1 | Admitted Linux source `d91314c497b3499a5149d741079815fe19147b99` | Use the admitted image; do not load Windows source or infer plugin signatures from its age. |
| `sources/LocalCNFutures/main_mink/{T,TL}.CFE.parquet` | `CNFutures.data_dir_min`, primary series adapter | Same layout; source revision and actual price/clock columns need inspection. Filename is not adjustment proof. |
| `data_mink_product` with portable underscore names | `contract_files.catalog_minute_contract_path`, CONTRACT_MIN1 | Same layout; resolve only contracts selected by T/TL roll mapping, not all 2847 files. |
| `derived_artifacts/LocalCNFutures/roller_info.parquet` | Source-owned artifact root, `adjustment_rolls`, causal backward factor reader | Path matches; current BACKWARD_FACTOR and anchor/close-ratio fields must exist. Do not recompute in place. |
| `term_structure-listed_contracts.parquet` | Source-owned term structure and settlement input | Path matches; footer alone cannot prove historical settlement/event coverage. |
| Existing SQLite dated August 20 | Product rows, contract lifecycle, historical field schemas | Inspect only the three public metadata schemas and selected counts; never mount it as the writable runtime DB. |
| Historical `migration-manifest.json`, data archives | No runtime authority for typed Bundle/member identities | Not a reason to rename/copy/reinstall data or accept content as current. Do not extract archives. |

ADR-184 describes the source-owned plugin direction and explicitly retains an
implementation caveat. Actual `sources/registry.py` discovers JSON manifests;
Local schema v3/version 1 lists members/adapters and computes a metadata content
fingerprint. A Bundle package fingerprint is not a hash of market bytes.
ADR-049's original Swift/path examples are historical; its live rule is that
device-local data/account credentials do not become Manager-owned sources.
Do not deploy the old Windows Manager, register LeoMax, publish offers or create
server permissions to inspect these files. A manifest's `execution_location=server`
here describes execution-side activation in the isolated Linux process; it does
not grant production authority. Candidate installation/offer records are local
dry-run values, with explicit isolated identity and `registered=false`.

## Execute the small read-only audit

Transfer and extract the small audit tar into a fresh child of the existing
Acceptance directory. It contains only the new host resume wrapper and market
audit script plus checksums. Leave the original sealed bundle unchanged.
The new wrapper preserves the original fixed df baseline and all Acceptance
file charges, requires the actual successful phase-1 receipt hash, and verifies
the immutable runtime/native identity. It reuses the original 1 GiB/2 CPU,
no-network/no-swap probe configuration with two additional readonly mounts:
the inspected existing Windows data root at `/shared-cache` and the audit
script directory at `/data-io`. Both targets are explicitly created in the
sealed Dockerfile; a separate no-mount 32 MiB/no-network readonly preflight
checks the actual imported image first. The script executes explicitly via
`runpy.run_path` without adding a nested mount under the sealed tests bind.
Rootfs remains readonly and no image is modified. No service,
worker, database migration, directory rename or market copy occurs.

```powershell
$base = 'C:\Users\22805\Acceptance'
# Set this to the newly extracted audit microbundle directory.
$patch = Join-Path $base 'tr443-market-audit'
$expected = @{
  'resume_leomax_phase1.py' = 'f37ddb9c81e80e2935a8fcda53c2369e97cf691f71ae9277c6547fb104812cf7'
  'audit_leomax_market_snapshot.py' = '52d0418eba187053f766268818edb20a5f307d2658df2e807aae6512ec0d7e13'
}
foreach ($name in $expected.Keys) {
  if ((Get-FileHash (Join-Path $patch $name) -Algorithm SHA256).Hash -ne $expected[$name]) { throw "Changed script: $name" }
}
# Locate the exact independently verified receipt, not an assumed latest folder.
$passed = @(Get-ChildItem $base -Recurse -Filter result.json -File | Where-Object {
  (Get-FileHash $_.FullName -Algorithm SHA256).Hash -eq '23ed77e1ac253420b0835436f13ca4d458d3d4c3bd389fcac4650315a52969c9'
})
if ($passed.Count -ne 1) { throw 'Expected one exact successful phase1 receipt; select its actual path explicitly if duplicated' }
python -I -X utf8 (Join-Path $patch 'resume_leomax_phase1.py') --bundle-root "$base\tr443-phase1-43acf16a" --archive "$base\443-leomax-phase1-2026-12-02.tar" --failed-receipt "$base\tr443-phase1-result-f496bf77\result.json" --phase1-receipt $passed[0].FullName --market-root 'D:\Documents\GTHT-Data' --market-audit-script (Join-Path $patch 'audit_leomax_market_snapshot.py')
if ($LASTEXITCODE -ne 0) { throw 'Audit refused or failed; preserve printed receipt and logs' }
```

Original/new input filenames can be supplied at their actual locations, but the
market root must remain the reviewed `D:\Documents\GTHT-Data`. The wrapper
rejects another machine, endpoint overrides, nonlocal Docker contexts, changed
script/manifest/receipts, existing containers or insufficient original-budget
headroom. Do not bypass denied Windows/Docker mount permissions. No new script
is written into the sealed tree or image. Windows execution is pending; local
fixture tests are not an actual Windows/footer result.

The audit examines bounded Parquet footers for the two primary signals and
settlement table. It reads at most a 32 MiB roll file, at most 200000 total roll
rows/4096 selected T/TL rows, and at most 64 physical contract bindings selected
from the mapping for 2024-01-01 through 2026-05-28. The physical inventory reuses
`LocalCNFutures.execution_inventory.inventory_contract_bars` with its shared
8 MiB footer budget and 1024-row-group per-file bound. It reports candidate,
missing and needs_repair separately, never repairs units or missing data.
Full roll-file SHA-256 is recorded; other SHA-256 values cover **only footers**.
Those do not freeze the actual price bytes or prove gap-free coverage.

The market audit intentionally returns `replay_ready=false` even on successful
inspection. The next step depends on its actual results, not inferred row counts:

1. Verify actual selected contract/lifecycle coverage, current adjustment inputs,
   signal/raw clocks, term/settlement and historical-rule availability. Missing
   causal factors are a source-data gate, not permission to relabel adjusted data.
2. Freeze exact selected file hashes with a bounded read budget and capture
   unchanged sizes/revisions; no full 2847-file hashing or write-in-place rebuild.
3. Generate a small **new isolated** metadata DB containing only required public
   T/TL product/lifecycle/historical field facts, using the observed old schema.
   Do not copy the original SQLite DB, user factors, accounts, private tables,
   raw_json or credentials. No speculative schema migration runs in this step.
4. Bind the readonly source and artifact roots via the existing
   `GTHT_SOURCE_DATA_DIR_LOCALCNFUTURES` and `GTHT_ARTIFACT_DIR_LOCALCNFUTURES`
   overrides inside the isolated process; freeze one installation identity and
   exact source/member refs for both factor modes. No production registration.
5. Small real T/TL engine replay first. CouchDB/RabbitMQ/Keycloak persistence is a
   subsequent separately admitted stage; only add compatible image digests if
   measured peak fits the **same** remaining disk budget. Never redefine baseline.

Current measured disk peak is 2265347142 bytes, leaving 1761184698 bytes after
256 MiB reserve under the original 4 GiB ceiling. This audit adds only small
scripts/reports and a temporary tmpfs; it pulls no images. The later five-service
runtime remains capped at 5808 MiB total. If missing data, schema or service
space prevents the next stage, report the specific gap before any migration,
new data acquisition, budget change or permission request.
