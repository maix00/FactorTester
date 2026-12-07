# Source offer admission and LeoMax preflight

This review follows the [target visibility review](443-target-visibility-and-historical-mapping-2026-12-02.md).
It used existing authorized host reads, local source inspection and isolated
tests. No production registration, permission, restart or configuration changed.
Hashes and bounds are retained in the
[evidence record](443-source-offer-admission-2026-12-02.json).

## Why the public node advertises no sources

The actual read-only-mounted node descriptor contains offers=[] and
runtime_adapters={}, with no market_endpoint. The data/settings mounts are
read-only; the cache mount is writable. Mounted paths do not automatically
become offers. The worker's remote.py and node_service.py hashes match its
declared image revision 823a4a67c exactly.

RemoteJobRepository.register forwards the descriptor's explicit target,
service_port, offers, runtime_adapters and optional market endpoint. It does
not activate Bundle code or enumerate products. The Manager validates node,
Manager and installation identities, adapter metadata and duplicate offers,
then replaces the existing heartbeat capabilities under the same node route.
It does not combine an empty registration with stale prior offers or infer
an installation from its own source catalog.

Therefore the observed empty inventory is the expected result of this actual
descriptor. It is not evidence that the Manager discarded a nonempty inventory.
It does not, by itself, explain an empty authorized target list: the preceding
review and regressions establish that an authorized node can remain visible
with no offers. That separate authorization/directory limit remains unchanged.

The public image contains Local Bundle schema-1 metadata with five members,
but no execution_inventory integration. Both the generic operator command and
Local contract inventory implementation introduced by #443 commit 0e8df0aa1
are absent. This is a concrete migration-version difference. Deploying that
tooling alone would still leave the descriptor empty: candidate production
and applying reviewed node configuration are distinct operations.

## Offer formation and its limits

The #443 flow is explicit:

1. Read installed Bundle metadata and an exact installation identity including
   Manager authority, node, installation ID, Bundle version/fingerprint and owner.
2. Review 1..64 explicit product/member/provider-product bindings; reject a
   stale installation before activating its source integration.
3. Invoke that member's declared execution_inventory integration only through
   the explicit operator command. Generic discovery and heartbeat do not call it.
4. The Local contract member reads bounded Parquet footers, with an aggregate
   8 MiB footer and 1,024 row-group-per-file budget. It emits per-object missing,
   needs_repair or candidate records and typed offers/adapters.
5. Review the result before a separately authorized descriptor/configuration
   update. The dry run neither edits the descriptor nor registers the node.

Other providers supply their own format-specific integration; the generic
command has no Parquet or LocalCNFutures assumption. Physical-contract and
continuous-signal members remain separate. The current Local admission helper
covers physical MIN1 contracts; it is not proof that the full historical T/TL
configuration, signal member and required pricing/rule inputs are admitted.
Footer extrema do not prove gap-free coverage, correct prices, immutable data
revision, exchange-rule availability or complete replay readiness.

The new real localhost HTTP regression registers an empty descriptor after a
populated one and confirms the old offers/adapters disappear, discovery is not
called, and binding the old source fails. A source-owned inventory regression
reviews only the selected contract while another valid contract is present;
it forbids directory scans and checks that files and the empty descriptor remain
unchanged. The 47-test focused suite passed. The normal hook exposed delayed
cleanup of expected HTTP-error responses in existing transport tests; those
responses now close deterministically. A 34-test run promoting that cleanup
warning to an error passed. No native rebuild was needed.

## LeoMax: one required read-only self-check

The current task authorizes a non-installing read-only check. This session has
no remote host-execution tool for LeoMax and no named LeoMax SSH alias. No
guessed address, remote credential or network scan was used. The reported
hardware and WSL restriction have not been independently rechecked.

Run the following in an ordinary PowerShell window **on LeoMax** and return
the output. It queries local capability and storage metadata, installed WSL
status/distribution state, and Docker context names. It does not launch a
distribution, start a daemon, install anything, change a context or enroll a node.

~~~powershell
Get-CimInstance Win32_OperatingSystem | Select-Object Version,BuildNumber,OSArchitecture
Get-CimInstance Win32_ComputerSystem | Select-Object SystemType,NumberOfLogicalProcessors,TotalPhysicalMemory
Get-PSDrive -PSProvider FileSystem | Select-Object Name,Used,Free
$trWsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
if ($trWsl) { & $trWsl.Source --status; & $trWsl.Source --list --verbose }
$trDocker = Get-Command docker.exe -ErrorAction SilentlyContinue
if ($trDocker) { & $trDocker.Source context ls --format '{{.Name}} {{.Current}}' }
~~~

If a command reports access denied, retain that result; do not elevate or change
policy to force it through. Microsoft documents
[WSL status and distribution listing](https://learn.microsoft.com/en-us/windows/wsl/basic-commands);
Docker documents [context listing](https://docs.docker.com/reference/cli/docker/context/ls/).
These command references do not establish LeoMax's actual current state.

If WSL2/a distribution/container engine is absent or inaccessible, the machine
owner must arrange it before acceptance. That installation or startup is a
separate operation, with disk usage and possible host restart reviewed first.
Do not change global WSL settings or reuse a production daemon. If a dedicated
runner already exists, provide its established authorized execution channel
instead; no new cloud host is required.

After access exists, first inspect existing containers/restart policies,
resources, storage and image receipts without starting services. Then prepare
the dedicated private fixture described in the
[worker runbook](../runbooks/nautilus-celery-worker.md): isolated identities,
queues/databases/output roots, a matching Linux amd64 image, read-only reviewed
data and separate service memory budgets. Run the small fixture before the
full incremental/precomputed pair, checking cgroup peak/OOM/swap, complete
output and CouchDB attachment hashes, then cleanup. No public Manager, broker
or user permission is needed merely to run the isolated fixture.

No further public inventory probes can fill in the missing LeoMax access or
justify manufacturing an offer. The historical mappings remain explicitly
unresolved where source identity or original Job hash provenance is missing.
