# TradeResearch Manager CLI

`traderesearch-manager` is the CLI-Anything-style application client for an
authenticated TradeResearch Manager. It calls the real Manager HTTP API and
7997 capability data plane; it does not reimplement platform behavior or
administer the host.

## Command groups

Use `--help` at each boundary and `--json` for automation:

- `server inspect|access` — read server-owned identity and access metadata;
- `server access check|script download` — check local operator readiness or
  download a server-declared, digest-checked connection script without running
  it;
- `server health|network|federation|database` — inspect TradeResearch runtime,
  federation, and redacted control-database status;
- `jobs list|ports|show|cancel|retry|continue|approve` — inspect or explicitly
  act on TradeResearch Jobs;
- `artifacts list|download|delete` — inspect, transfer, or explicitly delete
  retained Job artifacts;
- `storage usage` — read storage usage;
- `transfers metrics` — inspect bounded 7997 transfer telemetry;
- `devices list|summary|revoke` — inspect or explicitly revoke public-access
  devices;
- `services list|start|stop|restart-api|restart-bundle|force-stop` — control
  Manager-owned TradeResearch services;
- `client release` — build and publish an authorized TradeResearch client release.
- `client release-upload` — send an already-built signed Beta package to one
  or more explicit Manager targets through 7998/7997.

Host/container/tunnel/repository transport is deliberately outside this CLI.
If a server declares operator access in its settings, `server access --json`
displays that non-secret metadata without executing it. `server access check`
only checks whether a declared environment variable or macOS Keychain entry
appears to exist; it never prints the value. A downloaded script is written
owner-only, verified against the server-declared SHA-256, and never executed.
`--skip-credential-check` is an explicit operator override for credentials
managed by an external tool. A `wireguard` declaration describes only an
authenticated server-to-server capability; this CLI does not manage peers,
keys, routes, or tunnel lifecycle.

`login` uses Keycloak OAuth device authorization and verifies the resulting
Manager principal before saving an endpoint-scoped session. If the user has
provided credentials and explicitly asked Codex to sign in, enter them only on
the verified interactive Keycloak page emitted by that CLI invocation and
complete its matching device approval; do not ask the user to repeat approval.
Never pass credentials through a CLI option, shell, environment variable, log,
or password grant. Without credentials and a self-sign-in instruction, ask the
user to complete sign-in. Sessions are stored by the platform credential store
(or the isolated client home used for acceptance) under the complete Manager
URL. Each Manager URL has its own session; a token from one server is never
sent to another.

The CLI may not expose `--version`. Read the App-managed client's active release
pointer and receipt for its version; read the Manager's health/inspection
response separately. A source checkout SHA is not proof of the installed CLI
version. Update the installed CLI only when required executable code is behind
the checked-out source; text-only documentation changes do not require rebuilding
the packaged runtime.
