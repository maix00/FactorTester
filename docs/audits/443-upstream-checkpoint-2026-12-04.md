# Upstream compatibility checkpoint — 2026-12-04

Read-only review; no dependency update, image pull or native rebuild.

| Component | Actual #443 pin | Available upstream / implications |
| --- | --- | --- |
| NautilusTrader | `850675772f632ceeb7f81dd7a42f645bff72e270` | Official release API reports `v2.0.0rc10`, Nov 30 2026, `09d9233f940a52eeba235063367dc3338cd15313`. Prerelease, not qualified for this application yet. |
| Alpha | `1e88eda062556fbb415c253bf5ecc0d863088569` | Fork `maix00/py-alpha-lib`, upstream remote `msd-rs/py-alpha-lib`. Official upstream main API reports `f102e5ee93477a1349618aed4481b1983cda6248`, Dec 2 2026, version bump 0.5.5. Local cached upstream ref has no merge base with this fork pin; no claim of compatible replacement or complete feature parity. |
| Lightweight Charts | vendored JS license header `5.2.1` | Official latest redirect is `v5.3.0`. Validate strict BusinessDay date formatting, timezone display, event markers and line appearance before replacement. |

`fd9b4e1ea467e3e344ff06416bc1ca12505424f7` is an ancestor of the actual
Nautilus pin, not its current value. Eight subsequent fork commits touch 14
files (574 insertions, 47 deletions): Bar volume participation fill model;
borrowed/count-only history/report access and archive IDs; reservation for
opening/closing fills; native fee-model installation; opt-in effective-dated
matching instrument updates. Compare each with upstream implementations before
carrying a patch forward. The common ancestor with rc10 is
`c6e6ff1a7bb0c10e9b3dc4d1996ab7610056be25`; this is not a fast-forward upgrade.

Potential upstream reuse: rc9 custom catalog factories and lazy instrument
loads; rc10 typed custom-data histories, catalog builder and complete account
balance snapshots. These are candidates, not proof they replace our bounded
replay/history or historical-rule patches. rc10 changes cache capacity names,
Position/PortfolioSnapshot layout, catalog query methods and PostgreSQL schema;
blindly updating the pin would invalidate bindings/configuration and native
artifacts. Keep existing Alpha IC operators rather than porting them into the
application during retirement.

Next qualification must compare the eight patch intents against candidate
upstream code, retain only uncovered deltas, update bindings/config/schema
readers together, then run Rust/native-plan, full T/TL replay policies, IC
warmup/labels, accounts/fees, historical readback and browser chart contracts.
Use a fixed candidate and resource-bounded build; no nightly chase. This is an
initial release/inventory check, not completed upstream migration.

Sources checked directly:
- https://github.com/nautechsystems/nautilus_trader/releases/tag/v2.0.0rc10
- https://github.com/nautechsystems/nautilus_trader/releases/tag/v2.0.0rc9
- https://github.com/tradingview/lightweight-charts/releases/tag/v5.3.0
- GitHub release API `repos/nautechsystems/nautilus_trader/releases?per_page=3`

- GitHub upstream API `repos/msd-rs/py-alpha-lib/commits/main` (commit metadata only)
