# #443 / #454 recovered release checkpoint — 2026-12-07

Source checkpoint: `bc720627264450fa7b34dea9a7cee00aabe5a5b7`, clean before this
evidence-only change. Its normal commit gate completed **6567 passed,11 skipped,
0 failed** in796.31s, followed by the complete JS/Playwright gate. No hook was
bypassed. The resume reused these completed receipts instead of rerunning them.
The screening integration and retired-client cleanup commits are2f52a1364 and
cbda62fb1. The last change adds the optional, validated build-only Python snapshot
filesystem; default behavior and all resource/authorization gates remain intact.

Local feat remains651277e65; remote feat68a9b1420, remote main2adc3bad3, remote
#443 branch45edc6692. The final cache fix has not yet been integrated into feat
or pushed. This checkpoint is not a production release.

The local feat native compilation finished within the3GiB cache/RSS limits.
A final import check initially selected the older editable #443 package path;
using the intended worktree paths and the completed Cargo outputs fixed it.
The final normal check exited0, with Cargo taking0.28s. Compilation high-water
was2955MiB cache/2232MiB process-tree RSS. Earlier reserve-triggered failure,
locked old-cache cleanup and verified output deduplication receipts are retained.
No Linux wheel was rebuilt for this release preparation.

## Fresh public preflight

At 2026-12-07T02:22:33.279174+00:00 the existing application image a69d6bbaa, CouchDB and
control PostgreSQL were running/healthy with no recorded OOM kill. Existing worker
and Data I/O were running on823a4a67c. The worker has no configured Docker Health
field: an initial formatting failure was corrected and is not treated as a missing
worker. Container state is not proof of authenticated Job/queue/business readiness.
This resume changed no public service, permission, node registration or trade.

Root free: 15717306368B; data filesystem free: 22640295936B.
Default colocated admission still requires17GiB. With the implemented optional
snapshot location on the separate filesystem, root still needs15GiB and is short
**370.81MiB**, before source/wheel staging. The safety reserve was not lowered.
Publication needs qualified cleanup and measured post-stage admission, current
active-Job/worker checks through normal authorized interfaces, then backup,
rollback preparation, normal shared-branch push gates and actual business readback.
No new authenticated business acceptance or deployment is claimed here.

## Evidence and bounded cleanup

Raw receipts and hashes are retained in the ignored acceptance directory
`.artifacts/acceptance/443-release-resume-20261207/`; the adjacent JSON records the
exact hashes, source/ref state and preflight. The original failed/preliminary
receipts are retained alongside the successful corrections.

Two expired files in the previous private endpoint/public-CA staging directory
were removed (1569B). It contained no session files; shared credentials and the
normal App target configuration were not cleared or changed. Fixed dependencies,
current compiled caches, private data, audit evidence and other worktrees remain.
The WorkBuddy candidate integration is deferred to the next stable release stage;
no fund repository, new engine or12/31 freeze protocol was changed.
