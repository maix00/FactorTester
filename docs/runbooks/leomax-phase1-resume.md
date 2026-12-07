# Resume the imported LeoMax phase-1 probe

Historical procedure for script revision `4b38e7c2e`; the actual resume has now
passed. Current wrapper includes an explicit readonly market-audit mode and a
new checksum. Use [existing-market admission](leomax-existing-market-readonly.md)
for the next step; do not rerun this historical phase-1 command.

The build guard stopped at OCI export/import. The operator independently found
an imported Linux amd64 image and no remaining containers/builder. Preserve the
failed receipt and logs; successful import is not a successful native probe.

Transfer only `tests/benchmarks/resume_leomax_phase1.py` (10562 bytes), outside
the sealed bundle. SHA-256:
`51a268e190cf19db6dbe5786326519751e679b6827eb86cc9a3bdf729bfc8372`.
No wheel, original source bundle or new dependency transfer is needed.

After saving the script in the existing Acceptance directory, execute:

```powershell
$base = 'C:\Users\22805\Acceptance'
$script = Join-Path $base 'resume_leomax_phase1.py'
if ((Get-FileHash $script -Algorithm SHA256).Hash -ne '51a268e190cf19db6dbe5786326519751e679b6827eb86cc9a3bdf729bfc8372') { throw 'Resume script checksum mismatch' }
python -I -X utf8 $script --bundle-root "$base\tr443-phase1-43acf16a" --archive "$base\443-leomax-phase1-2026-12-02.tar" --failed-receipt "$base\tr443-phase1-result-f496bf77\result.json"
if ($LASTEXITCODE -ne 0) { throw 'Resume refused or failed; preserve new receipt and logs' }
```

Use the actual received archive name if it differs. Keep all original inputs and
receipts within the same Acceptance directory, whose complete file sizes are
charged conservatively. Do not remove the archive, rebase storage or run phase 2
in parallel. Never modify the sealed bundle to add this script.

The script requires the original storage-failure receipt and original archive
and manifest hashes. It verifies source/vendor/role labels, Linux amd64,
credential-free image environment and the immutable imported image ID:
`sha256:310e1081311478563faf80ee7ff5e2bc2f53c3d40bc057f3b786dc26fe65b757`.
It creates the native receipt from the unchanged sealed manifest and reuses the
sealed `probe_command`; the actual probe then verifies the loaded extension
SHA-256, source revision, required native exports and cgroup before performing
cross-process readonly descriptor transport.

The original free-space baseline is fixed at **1020757929984 bytes**, supplied
by the operator from the initial run, never replaced by current free space.
Current charge is max(0, original free minus current Docker filesystem free)
plus all Acceptance files and the resume script if stored outside it. This
includes the retained image, archive/extraction, previous receipts and current
outputs. The original local input charge was 540163880 bytes. Own monitor
startup precedes the first live df check; no probe container is created unless
the cumulative charge remains below 4 GiB minus the 256 MiB reserve. Monitoring
continues during the probe. This is sampled accounting with headroom, not a
hard filesystem quota; neither original peak nor allocation between samples
can be certified from df alone.

The old recorded peak is retained as a lower bound because the old guard raised
before appending its triggering sample. New samples include the triggering
sample on refusal. No historical evidence is rewritten or labeled passed.
Original source receipt hashes are compared again after cleanup.

There is no build, pull, tag/load, image mutation, prune or threshold increase.
Only the own 32 MiB/no-network monitor and 1 GiB/2 CPU/no-swap/no-network probe
can start. Probe flags come unchanged from the sealed helper, with actual
HostConfig checks. Docker is pinned to the admitted local named-pipe context;
existing containers, overrides, another host or permission failures stop the
run. Cleanup removes only own monitor/probe containers and keeps the image.

The printed `tr443-phase1-resume-*/result.json`, `phase1.json` and stderr are the
new evidence. A pass qualifies native loading and synthetic I/O only, allowing
phase-2 fixture preparation; it does not qualify real factor/T/TL replay.
Local verification: nine resume tests, including mocked orchestration and
cumulative-budget refusal, passed; normal affected hooks passed 103 tests.
This Mac did not execute Docker or PowerShell; actual Linux result remains
pending the operator's execution.
