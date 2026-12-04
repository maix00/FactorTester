# LeoMax isolated Keycloak service identity

The preceding real AMQP receipt SHA-256 must be
`2093e073b56a9265b99f5ef8539ea2e7827febbd6e4421476b6bb9d4b197a2b1`.
Its peak extra storage is 3,407,504,649 bytes. This remains synthetic research
and local Job/result persistence, not fund, Keycloak or CouchDB evidence.

Generate a fresh small packet from a clean reviewed #443 source tree:

```
python -m tests.benchmarks.package_leomax_keycloak --output <fresh-directory>
```

Transfer only the tar and verify its independently supplied SHA-256. Extract into
a new folder under the original Windows Acceptance root, retaining old packets
and receipts. Windows command (one line):

```
python <new-folder>\run_leomax_keycloak.py --bundle-root C:\Users\22805\Acceptance\tr443-phase1-43acf16a --image-admission C:\Users\22805\Acceptance\tr443-queue-images-7349d30c\result.json --queue-pass <actual-AMQP-pass-result.json> --identity-failure <first-Keycloak-failure-result.json> --expected-manifest-sha256 <independently-supplied-manifest-sha256>
```

The runner verifies original sealed inputs, exact successful receipts and
already admitted immutable Keycloak manifest/config/rootfs plus runtime image.
No image download/build, native rebuild, network creation, host port, worker,
Manager, production registration or market mount. Original Docker-free baseline
1,020,757,929,984 and original local charge 540,163,880 remain. Every original
Acceptance file is counted and previous peak is retained. Prospective 64 MiB and
original 256 MiB reserve must fit the original cumulative 4 GiB cap. If not, stop;
never reset baseline or delete prior evidence. New output cap is 16 MiB.

Keycloak is unprivileged UID1000:GID0, network=none, readonly root, all capabilities
dropped, no swap, 2,560 MiB, 1.4 CPU, 256 PIDs. The existing official image's
`/opt/keycloak/data` is mounted with readonly synthetic realm input (no invented
mountpoint inside a readonly root). Its distribution is copied **inside its own
1,024 MiB tmpfs** at /tmp (explicit exec for the admitted distribution) and started there with `start-dev --import-realm`,
loopback HTTP8080 and local cache. Automatic first-start Quarkus configuration
writes only that bounded RAM worktree; the image and host remain unchanged.
Java heap is capped512 MiB and metaspace256 MiB. This avoids an image rebuild or
persistent copy of the distribution. See [official Keycloak container guidance](https://www.keycloak.org/server/containers)
for first-start configuration and entrypoint behavior. This tmpfs approach is
locally contract-tested; its real startup/memory remains subject to LeoMax receipt.

The existing runtime shares only Keycloak's loopback namespace, readonly root,
1,024 MiB/no swap, 0.5 CPU, 128 PIDs. Monitor is32 MiB/0.1CPU: aggregate3,616 MiB,
2 CPU, below approved5,808 MiB. Service/probe actual limits, network, capabilities
and private RAM mount are inspected **before** start. Exit/OOM fails immediately;
realm discovery is bounded180s, whole probe210s. Logs are bounded and owned
containers are cleaned; original receipts/inputs remain. Resource checks measure
actual cgroups. New cleanup failure makes the result failed.

The disposable realm has only one confidential service-account client; no human
users, admin bootstrap, interactive or password grant. A declared dummy secret
is synthetic fixture code, never a real credential. Actual token issuance and
introspection run through exact reviewed platform `ServiceOIDCClient` and
`UserSessionVerifier` sources (manifest-bound import overlay), with no fake auth,
local JWT authority or native override. Require positive live introspection and
issuer/audience/subject/expiry/username checks; require wrong secret, altered
signature, wrong issuer and wrong audience rejection. Tokens/claims/secrets are
never retained in receipts. Loopback-only HTTP is confined to network=none/shared
namespace and does not change the platform's production TLS policy.

This is **service identity acceptance only**. It does not certify human/browser
PKCE/device login, use-grant authorization, Keycloak-authorized Job HTTP submission,
revocation, central CouchDB persistence or production admission. Existing AMQP
acceptance remains separately linked, not rerun or retrospectively relabelled as
Keycloak-authorized. Subsequent end-to-end identity-to-Job work must join these
boundaries explicitly.

CouchDB is deliberately not pulled here. About590 MiB remains after the original
reserve at the prior peak; a future candidate must have an exact immutable
manifest/config/layer proof plus conservatively charged acquisition, unpacking
and writable-state budget against **then-current** measured storage. Without a
qualified fit, use separately authorized controlled remote control-plane
acceptance; do not use production as a load-test lab or assume storage fits.

The CDB bond cohort297a24f64e463ee426f5 remains a separate source handoff. Its
peer-relative evidence is not actual index excess/TE; no cohort rerun is needed
for this identity stage.

Audience correction after the first real run: Keycloak started/imported the realm
and issued a token, but introspection returned inactive. The coordinating host's
service log reported that `isolated-probe` was not in the token audience. Preserve
that raw failed receipt SHA-256
`3bb2b221d0504997344872408afdaaaf1c1c42b18cd35bc128ce495ffa2063e1`
and supply it as `--identity-failure`; peak3,407,753,333 is carried forward.

The corrected synthetic client retains `tr-manager` as its resource audience and
adds `isolated-probe` as a separate explicit client-audience mapper. This follows
the platform's `identity_mappers` pattern and [Keycloak's strict introspection rule](https://www.keycloak.org/docs/26.8.1/server_admin/).
Two separate mappers are necessary: [the image-version mapper implementation](https://github.com/keycloak/keycloak/blob/26.8.1/services/src/main/java/org/keycloak/protocol/oidc/mappers/AudienceProtocolMapper.java)
uses client audience in preference to custom audience, not both from one mapper.
Both are included in access and introspection tokens. Positive verification now
requires both declared audiences. Full Scope Allowed is explicitly false; no new
role/administrative grant, wildcard audience or introspection compatibility bypass
is introduced. Platform verifier code and all negative checks remain unchanged.
Real successful retry is still required; the failed import/start boundary does
not certify positive introspection or Manager login.
