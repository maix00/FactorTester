# TradeResearch naming migration: read-only roadmap

Scope: a staged proposal, separate from LeoMax execution and production release.
No repository/remote/service/database/client identity was renamed in this audit.
Product-facing terminology is **TradeResearch**. Historical repository and wire
identifiers below are actual compatibility inputs, not suggested product names.

## Observed checkout

- Root README already says TradeResearch. `origin` still fetches/pushes
  `https://github.com/maix00/FactorTester.git`. The separate production Git remote
  resolves via `launch-advisor:/opt/factortester/repo.git` and has push `no_push`.
  Neither remote was contacted or modified for this inventory.
- `.gitmodules` uses independently named forks: maix00/lightweight-charts,
  maix00/nautilus_trader and maix00/py-alpha-lib. Renaming the application repo
  does not authorize renaming these forks or changing their pinned commits.
- `scripts/release/publish.py` still defaults the separate client distribution
  repository to `maix00/FactorTester-Client`, with
  `apple/FactorTester-Client.xcodeproj`/scheme references. Release manifests accept
  TradeResearch.zip, FTClient.zip and FactorTester-Client.zip. Their compatibility
  cannot be inferred from a display-name change.
- Deployment files retain `deploy/factortester-*.service`, Compose directories,
  FACTORTESTER_* environment variables, the `factortester.jobs` queue default and
  existing database/volume/state locations. The execution-node image is already
  explicit through TR_EXECUTION_IMAGE; the retained acceptance image has
  org.traderesearch runtime labels and an immutable content ID.
- No root `.github/workflows` directory exists in this checkout. Inventory actual
  hosted CI/webhooks/rules/OIDC/package integrations and client/fork CI before
  the administrative rename; absent local files do not prove absent automation.
- Artifact filenames such as `factor_tester_catalog_receipt.json`, frozen refs,
  CLI compatibility names, Keychain/application-support identifiers and historical
  Job hashes may still contain old tokens. They are not ordinary prose.

## Recommended staged route and gates

| Stage | Change | Compatibility and acceptance | Rollback |
| --- | --- | --- | --- |
| 0: inventory | Capture clean source SHAs, numeric repository IDs, actual URLs, submodule pins, release feeds, runtime/version and state-volume mappings. | Reconcile public/client/fork repositories separately; check proposed TradeResearch namespace availability. Do not move data or publish a nonexistent URL. | No external mutation. |
| 1: presentation | Use TradeResearch in current prose, new UI copy, new fund contracts and translations. Keep historical evidence literal. | Focused rendering/link tests; no changes to IDs, URLs, secrets or storage paths. AGENTS itself requires its separate rule-publication procedure. | Revert the isolated presentation commit. |
| 2: client/node compatibility | Version an explicit old/new-name mapping where a real wire/config name must change. | Old and new app-managed CLI/client/node combinations negotiate supported capabilities. Conflicting old/new env values fail explicitly; absent new value can read documented old key. No new endpoint, node grant or topology change. | Keep old readers and restore old config; no data rewrite. |
| 3: GitHub administration | Separately authorize application repo rename; separately decide client distribution repo. Then update this repo's origin, explicit gh repo arguments, source links, automation and published source metadata. | Verify numeric repository identity/history, issue/PR refs, branch protection, release assets, clone/fetch and submodule checkout. Update action consumers, CI/OIDC subjects, webhooks and package permissions deliberately. No push/deployment inferred from rename approval. | Record original settings/remotes; correct consumers back to the retained working URL. Administrative rename-back requires checking namespace/redirect state and separate authority. |
| 4: deployment/client labels | Change image display/source labels, project/app display names and service aliases in a separately approved release. | Pin image digest/content and versions; keep original authority/node/account/realm IDs, queues and storage names unless independently migrated. Verify old client update feeds, package signatures, Keychain access and capability discovery. | Restore previous pinned image/config/feed; keep the original persistent volumes and signing identity. |
| 5: identifier retirement | Remove an alias only after active clients/nodes/jobs no longer require it and the rollback window closes. | Original historical Job/ref/hash and artifact reads remain valid. Any database/key migration requires its own mapping, dry run, backup and approval. This is not a global text replacement. | Retain old decoder/mapping or restore exact mapped objects; never regenerate frozen refs silently. |

GitHub documents redirects for renamed repository access, but project-site URLs
and calls to actions hosted by a renamed repository require separate handling.
Do not recreate another repository at the old name and rely on its redirects.
Use the [official rename guidance](https://docs.github.com/en/repositories/creating-and-managing-repositories/renaming-a-repository)
and verify current hosted integrations immediately before the administrative step.

## Stop conditions

Changing a Compose project/directory name can select new default volume/network
names and make an existing database appear empty. Before any such release,
freeze the actual named-volume map and exercise isolated restore/rollback; never
start an empty replacement authority or delete old storage as rename cleanup.
Similarly, do not rename CouchDB/PostgreSQL databases, RabbitMQ queues, Keycloak
realms/clients, WireGuard peers, source installations or owner principals merely
for branding. Those require explicit migration semantics, not string aliases.

Repository URLs, package names and source file paths can participate in signed
manifests/cache identities. Preserve immutable historical bytes and hashes;
new versions can publish new source metadata while retaining old-object readback.
Do not rebuild/redeploy the current LeoMax acceptance image for naming changes.
The current next action remains the bounded real-data factor probe.
