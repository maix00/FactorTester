# LeoMax central Job/artifact next acceptance

Actual successful prerequisites, kept separately:

- AMQP synthetic Job: raw receipt2093e073b56a9265b99f5ef8539ea2e7827febbd6e4421476b6bb9d4b197a2b1.
- Keycloak service identity: raw receipt7e4567a325b6eaea2ebfc2eff3ed4c6f8141c0f137862431a24fd47a5fc47a38.
  Service memory peak1,134,424,064 bytes, probe46,915,584, no OOM/swap;
  cumulative extra disk3,408,028,257 bytes. These do not prove a Keycloak-authorized
  Manager Job HTTP request, human login/revocation or central CouchDB publication.

## Smallest safe next operation: exact CouchDB image admission

A bounded read-only check of the existing owned public deployment returned
CouchDB config971687e2c73177902ee7f561c7990ba494e83827d103969ae8bde842890f5946,
classic daemon unpacked size299,553,108 bytes and repository index
4e8e0a366208a87d5059b0f4fcbefff13c32401a655d4629c19be6288ea77675.
TLS registry **metadata only** resolved its unique linux/amd64 manifest:

```
couchdb@sha256:c0aacf2750f51cb7749472aa3be8acab3430b040494691fc81a786563d99921a
```

Its compressed layer descriptors total150,822,233 bytes. Conservative transfer +
full unpacked image +64MiB buffer =517,484,205 bytes. Against the original4GiB cap
and256MiB reserve, the latest measured peak leaves618,503,583 bytes, only
101,019,378 bytes beyond this prospective admission. This is a qualification
estimate, not measured LeoMax post-pull usage. Re-measure before downloading;
never count Docker29's content-blob Size as unpacked size, rely on deduplication,
reset the original baseline or delete old evidence/images to make it fit.

Generate a fresh source-only packet:

```
python -m tests.benchmarks.package_leomax_couchdb --output <fresh-directory>
```

Transfer/extract under the original Windows Acceptance root after independently
verifying archive SHA. Use the exact actual Keycloak pass result path. Dry-run:

```
python <new-folder>\admit_leomax_couchdb.py --bundle-root C:\Users\22805\Acceptance\tr443-phase1-43acf16a --keycloak-pass <actual-Keycloak-pass-result.json> --expected-manifest-sha256 <independently-supplied-manifest-sha256>
```

Add `--pull` for the conditionally admitted acquisition. Existing permission
allows necessary dependencies only within the original cumulative budget. The
runner verifies sealed source, exact previous receipt and baseline, local daemon,
empty container inventory, pinned existing runtime monitor, TLS registry
manifest/config/layers and then prospective current/historical storage. It
refuses if no fit. It never starts CouchDB or another service, creates a network,
publishes a port, registers a node or contacts production. Only its32MiB/no-swap/
0.1CPU readonly network-none monitor runs. Pulling is bounded600s, monitored with
an extra64MiB prospective buffer on top of the original256MiB reserve, outputs
capped16MiB. No repeat pull if immutable image already exists and verifies.

A successful `image-verified` receipt is needed before making the isolated central
publication packet. Preserve raw acquisition logs/result, earlier failed/pass
receipts and original accounting. If actual storage cannot admit the image, stop
that operation and use the separately authorized existing remote control plane
for controlled synthetic acceptance after checking deployed-version compatibility.
Do not use production as a load lab, weaken permission checks or register LeoMax.

## Immutability correction before real central publication

Static code exposed a real semantic defect: `put_report` handled409 by fetching a
revision and overwriting the same report:Job:attempt; publication first wrote an
empty manifest and later replaced it. Fixed source now declares the entire
logical/content-hash manifest before upload. Same document retries are idempotent;
changed owner, metadata or manifest fails and needs a new attempt. No mutable
revision PUT is used for canonical metadata. Existing Keycloak resource creation
and owner boundary stay active. This is a source fix, not a public rollout.

Files are hashed from open handles retained until upload (normal execution-node
publication already limits selection to32 files); bodies remain streamed with a
fixed Content-Length. Adapter verifies SHA before transfer, permits only declared
content names, skips an existing blob, handles a same-blob409 race without an
overwrite, and checks SHA after reading a content-addressed attachment. Duplicate
logical names for the same content upload one blob. This introduces an additional
native streaming hash pass for validation, with no whole-file materialization;
no production throughput or peak-RSS claim is made. Legacy attachment names may
still be read; existing mismatched immutable report content is rejected rather
than rewritten/migrated automatically. Interrupted uploads can resume the exact
manifest; a different attempt must not reuse the frozen reference.

Local coverage includes1.65MB streaming HTTP, idempotent/changed content, corrupt
read/write, undeclared blob, same-blob race and native manifest/hash contracts.
This is not actual CouchDB or end-to-end managed-path acceptance.

## Join the actual managed path without a permission fixture

The public Manager's actual app working directory was confirmed
`/opt/factortester/app`, server package present, but the new
`server/jobs/factor_analysis/research_columns.py` is absent. Actual container
imagecc4018245dfd563e969e569b068e86132793e5c4997f263e80b8df753a13f31a;
source-revision environment values queried were empty. Do not infer a Git SHA or
submit this new typed non-Bar payload to an unqualified old deployment. No
production modifications or service writes were made during this read-only check.

Production execution/report routes require a scoped Keycloak execution token,
node claim and a registered bound JobAttempt. They cannot be used as a shortcut
from the intentionally unregistered LeoMax node. Formal `/api/runs` also requires
server admission and a frozen research configuration; existing local tests use
an isolated provider fixture and must not be reported as actual authentication.

After image admission, the next actual chain should use an isolated Manager
bound only to loopback, the **real** Keycloak admission/use policy and ordinary
`/api/runs` route, synthetic source installation owned by the verified subject,
existing AMQP planning/prefork worker, then ordinary immutable report publication
and an independently authenticated read/hash check from central CouchDB. The
Keycloak resource owner/UMA grant and all Manager organization/node bindings must
be real isolated realm state, never `g` injection, a fake verifier or production
registration. Recheck actual aggregate memory before joining services: e.g.
Keycloak2560 + Rabbit512 + Couch512 + runtime2048 + monitor32 =5664MiB under5808;
CPU shares must sum<=2, no swap, private data roots and no host ports. Couch's
actual UID, writable paths and nofile65536 must be measured before startup.
Use retained small synthetic outputs; no private markets, fund cohorts or trades.
A service-identity pass and an AMQP pass alone cannot certify this joined chain.

Latest fund handoff40a07050a778ed43129b is noted without rerun or independent
coverage claim. Preserve its QDII/FOF scope distinctions and civil dates; research
Asia/Taipei clock is separate from device-local web display, not an instruction
to convert economic dates or infer unavailable historical publication clocks.
