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
  'resume_leomax_phase1.py' = '766940245d3a3632e6f73b583d11d39d7aa36e8bdd440f3429d2a52170ca3e7b'
  'audit_leomax_market_snapshot.py' = '948c39f958558e43df683a55c6adfa2a4a69d43cf120059157969d0b6a43cdb1'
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

## SQLite metadata snapshot repair

The actual first mount repair reached metadata PRAGMA, where plain `mode=ro`
failed on the readonly Desktop mount. The operator independently verified the
local 2433024-byte source with SHA-256
`ac70c2181f12afd70a666776a756d444a6d8a3c6194284676892da6138f2bba8`:
no WAL/SHM/journal existed, both product rows were present, lifecycle/history
tables were absent. These are operator observations, not a Linux read receipt.

The revised audit permits only `mode=ro&immutable=1`, after checking all three
sidecar names (including dangling symlinks), a SQLite header and a 16 MiB file
budget. Complete SHA-256 and file identity/size/mtime/ctime are captured before
and after the query and must match; sidecars must remain absent. Connections
close explicitly. No checkpoint, default-mode fallback, copied database or
schema creation is attempted. The same original hash/storage/mount/cgroup gates
remain in force; only the external wrapper's pinned audit hash changes.

Any missing/unreadable DB, SQLite failure, sidecar or unstable snapshot produces
`public_metadata.state=blocked`, with `snapshot_verified=false` and no unverified
metadata rows. Already completed price footer/inventory results remain in the
JSON. A stable DB with missing tables retains verified product observations,
but each missing table has `state=missing_table`, an explicit blocking reason,
and top-level `metadata_blocked=true`. No empty historical table is fabricated.
Even a successful audit remains `replay_ready=false` pending coverage/binding.

Replace both external scripts in `tr443-market-audit` using the new microbundle
and its checksums, then repeat the unchanged command above. Do not substitute a
new failed-attempt receipt for the original failure or the actual phase-1 pass.
The readonly mount targets remain `/data-io` and `/shared-cache`, checked in the
actual immutable image before binding; no rebuild, data copy or budget change.
Local focused tests passed 21 cases and normal affected hooks passed 52. The
new actual Linux metadata read remains pending operator execution.
