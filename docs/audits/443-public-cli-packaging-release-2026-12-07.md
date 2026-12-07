# #443 public CLI packaging and release checkpoint — 2026-12-07

The qualified main `3ca0ead454067d096e9b3a96cfb4bdaeadeb2e7b` passed
6,567 Python tests (11 skipped) and the normal JavaScript/browser gate. The first
prepare-only public image build then found a real packaging defect: the canonical
CLI imports `tools.strategy_contract`, but both server Dockerfiles copied only
`tools/cli` into the source-free CLI runtime. No application cutover occurred.

Task commit `5dbfeb635` copies the existing shared contract into both images.
The regression constructs the runtime from the actual Dockerfile COPY declarations,
checks the canonical CLI package inventory, removes source and executes the
source-free CLI help and strategy-template commands. Both images failed before the
fix and passed afterward. Normal affected-test hooks passed 247 tests on the task,
feat integration and main push. Main `6be6a9b99dcc417c129a4e182bb11e5028ccfb81`
contains the packaging fix; no numerical, native, identity or business semantics
changed after the qualified full run.

The failed build left a private dependency layer and descendant CLI/source layers.
Their creation window, exact cache IDs, parent relationships, reclaimability and
absence of shared references were checked. Its failed Buildx history/logs were
preserved, its stale build session released by restarting only the idle dedicated
1.5 GiB builder, and the exact owned cache IDs removed children before parents.
This reclaimed 1,584,836,608 bytes. All older cache IDs and the running container
name/image set were preserved; no database, source snapshot, native wheel,
application/rollback image or user file was deleted. Root free space before the
retry was 16,869,642,240 bytes, above the original 15 GiB admission plus 512 MiB
staging allowance. During the build, free space decreases as the admitted image
and temporary export are materialized; this is not a new pre-build admission.

The retry uses the verified native artifact build `96d4197085f5…` and unchanged
Python dependency identity `98d928a7e66f…` from the separately approved data-disk
cache. It does not rebuild Rust wheels or reinstall Python requirements. The
actual Linux source-free CLI startup now passes; candidate export and activation
are separate stages. See the adjacent JSON and hash-indexed raw receipts. At this
checkpoint production still runs `a69d6bbaa7bfc4893da8199578ce0772b06da23d`;
no successful deployment or post-release business acceptance is claimed.
