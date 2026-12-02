# T/TL native replay and hook verification

Observed 2026-12-02 Asia/Taipei in the existing #443 worktree.
The replay checkout was `8892732cb3d1b152ffd09dc15b8cbc60c1133325`, clean
for tracked files. Its machine, package versions, extension SHA-256, source
coverage and result digests are in [the retained receipt](nautilus-tt-native-parity-2026-12-02.json).

## Reproduction

Run from the #443 checkout with the configured LocalCNFutures source and GTHT
environment. The source files must match the hashes in the receipt.

```bash
POLARS_MAX_THREADS=2 RAYON_NUM_THREADS=2 conda run --no-capture-output -n GTHT \
  python -m tests.benchmarks.bench_nautilus_real_t_tl_policy_matrix \
  --case-offset 60 --limit-cases 1 --isolate-staging \
  --input-transport data-io --full-report \
  --receipt docs/audits/nautilus-tt-native-parity-2026-12-02.json
```

The window is 2024-01-01 through 2026-05-28 UTC. One threshold-quantile
case runs incremental and precomputed modes sequentially in one replay process.
Catalog staging exits in a separate process; Data I/O runs in another process.
OS page cache is uncontrolled. These are single observations, not latency
percentile estimates. The diagnostic uses its own factor, account and fee
settings; the original historical Job's frozen configuration still requires
separate reproduction.

Both modes process 24 streams, comprising two continuous signals and 22
physical contracts, with 1,151,700 combined Bars. Each produces 148,278 orders,
148,170 fills and 147,390 strategy publications. Factor traces, order and fill
semantics and portfolio-equity hashes match across modes. Each full report
has 80,580 position rows, 313,531 account rows and 878 priced equity snapshots.
The native report verifier checks artifact lengths and SHA-256 before cleanup.

| Observation | Value |
| --- | ---: |
| Incremental replay and report | 92.624 s |
| Precomputed replay and report | 87.572 s |
| Replay process cumulative peak RSS | 1,950,121,984 bytes |
| Separate staging process peak RSS | 1,071,661,056 bytes |
| Separate Data I/O process peak RSS | 129,122,304 bytes |
| Temporary artifact peak | 188,392,305 bytes |

Temporary catalogs, reports and traces were removed. The 20 KiB JSON receipt
is retained. The replay peak includes both modes' process lifetime; it cannot
establish independent per-mode peaks or a Linux cgroup limit. This run covers
the direct bridge and local report readback. Celery, Keycloak, CouchDB, public
deployment and original historical Job equivalence remain separate acceptance.

## Previously bypassed hooks

Commits `3e2afc786` and `1b3330f7a` had explicitly bypassed hooks.
No technical failure had been recorded as the reason. Re-evaluating their
actual paths through `scripts.select_affected_tests.select` selected
`test_data_io_socket.py`, `test_nautilus_bridge_shared_inputs.py` and
`test_public_container_deployment.py`. Running these through `scripts/test.sh`
passed all 63 tests. Another 30 retirement/report/cgroup-verifier tests passed.
Receipt-tool changes passed seven tests through the normal commit hook.

The standard test entrypoint detected a stale native build signature. Its first
incremental rebuild stopped at the 3 GiB Cargo-cache guard. Only the composition
crate's owned rebuildable outputs were cleaned with Cargo, releasing 285.5 MiB.
Dependencies and the installed extension were preserved. The successful retry
peaked at 2,939 MiB target allocation and 1,245 MiB sampled process-tree RSS;
one Cargo job was used. The cache occupied about 2.8 GiB after deduplication.

## Integration boundary

The shared feat base is `12524360c27089166ecf8e83be72a830ec5eccdb`.
Read-only `git apply --check` accepts the small transport-message correction
`3e2afc786` on that checkout. The Windows admission documentation patch also
applies textually, but its prefork instructions depend on worker-lifecycle
changes such as `8e03d7934` and `276e23466`. The shared feat lacks the native
policy benchmark files, so the receipt-tool patch is dependent on the broader
#443 migration. No shared branch merge, push, node registration or deployment
was performed in this audit.
