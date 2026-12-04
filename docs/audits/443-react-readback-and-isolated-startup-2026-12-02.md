# React historical readback and isolated startup review

Observed 2026-12-02 Asia/Taipei. Runtime observations and Compose-only
configuration checks are retained in
[the preflight record](443-react-readback-container-preflight-2026-12-02.json).

## Historical Job readback

React JobDetail reads Job metadata, artifact inventory and terminal result
independently. A missing result can therefore coexist with retained artifacts.
Artifacts with inactive states are filtered before selecting a viewer.
Historical JSON names with and without the .json suffix remain recognized.
Historical tables use the bounded artifact-query endpoint, with pagination.
Native reports require their own provenance and retained-file selection.

The new regression found that download errors reached the page-level error
state, removing all Job tabs. The fix gives download failures their own state
alongside output-read errors. A missing attachment leaves metadata, frozen
configuration, tables and other downloads accessible. Starting a new download
clears only the previous download error; unrelated output-read errors remain.
Refreshing the Job or changing its identity resets the download state.

The browser fixture runs full native results, a positions-only native Job and
an old order_detail_data.json table at desktop and narrow widths. It checks
cross-server/execution-node routing on the projection and download grant,
simulates a missing file, verifies the configuration tab remains accessible,
and completes an explicit download retry without losing the result view.
The fixture cannot establish that any missing historical production attachment
has reappeared. Missing historical attachments remain missing.

| Retired path or historical object | Replacement boundary | Verification |
| --- | --- | --- |
| Manager legacy web package and saved old page IDs | React PageSurface at /app; retired IDs show the removed-page state | Rendered retirement test checks no legacy iframe/navigation and restored settings at desktop/narrow widths |
| Old Python backtest executor | Native RunSpec execution; historical Job/result readback stays independent of execution | Retirement tests assert old imports are absent; native RunSpec/report tests cover the replacement |
| Historical frozen configuration | FrozenRunSpec and FrozenJobExecution, with hash and server identity | Browser test renders legacy execution settings and clickable refs without executing them |
| Reuse of an old configuration | Create a new workspace through verified restore, with execution re-resolution where necessary | Restore API rejects changed hashes, wrong/missing owner identity, incompatible or lossy conversion |
| Historical ledgers and curves | Artifact projection plus explicit authorized byte download | Table and equity query tests, native/historical browser cases, asset bundle checks |

Do not delete historical records to make migration counts match. Historical
readback does not re-enable the retired engine. Configuration restore creates
a new editable workspace and still needs a valid current execution selection.

## Verification

The React typecheck and 248 model tests passed. Desktop and mobile bundles
were rebuilt. The normal commit hook passed 16 frontend/browser/asset tests.
Another 43 artifact-query, configuration-restore, rendered-retirement and
old-backtest-retirement tests passed. API responses in browser cases are
fixtures; this is local compatibility acceptance, not a deployed Manager audit.
No new visual redesign is claimed by this error-state repair.

## Read-only container observations

The public endpoint observations below preceded the separately authorized
reboot. SSH and production containers subsequently recovered; see
[the recovery evidence](443-public-reboot-review-2026-12-02.md) and
[formal historical Job readback](443-public-historical-readback-2026-12-02.md).
The recovered production daemon is still outside the isolated fixture boundary.

- default uses the local /var/run/docker.sock endpoint; its daemon socket was absent.
- desktop-linux uses the Docker Desktop socket; its daemon socket was absent.
- ft-local-1 resolves to that same Docker Desktop endpoint. A different context
  name does not isolate its containers, networks or volumes.
- ft-public-1 uses its existing SSH endpoint. A read-only container listing
  timed out after eight seconds, leaving the remote container state unknown.

No container inventory, restart policy, runtime mount or network inspection
could be completed through those unavailable endpoints. No daemon or service
was started, and no context, registration, permission or production configuration
was changed. A timeout is not evidence that the remote host has no containers.

## Configuration-only preflight

Docker Compose config parsed the execution-node manifest with an empty env-file,
only synthetic fixture values and a distinct review project name. It did not
load production environment values or contact a daemon.

The worker resolves to two CPUs, one prefork child, prefetch one, a 2 GiB memory
limit and a matching 2 GiB memswap limit. Data I/O has a separate 1 GiB memory
limit, and the optional market API has 512 MiB. Worker and Data I/O expose no
ports; the market API defaults to host loopback. The latter two services have
no explicit memswap_limit in this manifest, so worker no-swap validation cannot
be generalized to them. This validates configuration syntax/defaults, not
runtime cgroup enforcement or total host capacity.

The execution-node manifest is a persistent managed-node deployment. It is not
the isolated historical acceptance fixture. It must not be started merely to
unblock acceptance because its worker heartbeat can register a node.

## Minimum operator action and next steps

Provide one reachable Linux Docker runner/context whose owner has confirmed
that starting its daemon will not auto-start production containers. An already
approved dedicated Linux runner is sufficient. LeoMax can be that runner after
WSL2/Linux-container access is enabled; native Windows is not the current
Data I/O transport. Providing another alias for the same local daemon does
not meet the isolation requirement.

Once that single environment prerequisite is met, read back the actual
containers, restart policies, networks and mount sources. Confirm no production
broker, database or state path is selected. Inspect the candidate image's
native source/build receipt, available resources and read-only data mounts.

Prepare the existing isolated Keycloak/RabbitMQ/CouchDB/Data I/O fixture under
unique disposable identities, queue, database and output roots. Keep service
listeners private and use fixture credentials. Run the bounded small test,
then both full T/TL modes and cross-mode receipt comparison. Verify Linux
cgroup peak/OOM/swap, report attachment hashes and cleanup before proposing
any persistent node startup. Original historical Job comparison additionally
needs the already specified export; no renewed attachment search is required.
