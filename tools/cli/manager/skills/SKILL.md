---
name: cli-anything-traderesearch-manager
description: Use the TradeResearch App-managed Manager CLI for authorized Manager, Job, artifact, and service operations.
---

# TradeResearch Manager CLI

Use the App-managed traderesearch-manager for Manager APIs. It is distinct from the research CLI traderesearch and is not a host-administration shell. Follow the current repository AGENTS.md, network topology, and authorization for each operation.

## Entrypoint and version

On macOS, the Manager API entrypoint is `/Applications/TradeResearch.app/Contents/Resources/TradeResearch/bin/traderesearch-manager`. The sibling `traderesearch` binary is the research/client CLI. The Manager binary may still print a generic `Usage: traderesearch ...` name; identify it by the active bundle path, not that display name. Check `login --help` on the Manager binary itself, not on the sibling research CLI. If `--no-browser` is missing, verify the active app path and updater status before concluding device authorization is unavailable. Read `--help` and the relevant command's `--help` from the active entrypoint. Cold startup may take several seconds; use a bounded timeout and run diagnostic commands sequentially so slow startup is not mistaken for a missing command.

Read the installed version from the active App Info.plist, active release pointer, and bundle receipt; verify hashes for relevant executables. Do not assume --version exists or use a checkout SHA as the installed version.

## Sign-in

Before `login` or `status`, inspect the active Manager URL in the current `manager.json` (or the path selected by `TRADERESEARCH_MANAGER_CONFIG`) without printing tokens. `status` probes only that configured URL; connection refused means that endpoint is unavailable, not that TLS or sign-in failed. Do not infer the CLI target from an open browser tab.

Each complete Manager URL has its own identity session. Configure the exact target with `traderesearch-manager configure --url <complete-manager-url>` when needed, then run `traderesearch-manager login`. The current App CLI uses Keycloak OAuth device authorization. Verify the resulting principal with `traderesearch-manager status --json`.

The CLI intentionally has no username/password option. If the user supplied a password and authorized sign-in, do not ask them to repeat the login or approval when CUA is available: run `login --no-browser --json`, open the exact verification URL emitted by that invocation, verify its user code, Manager host, and Realm, then enter the password only in that trusted page and approve the matching request. Verify the resulting principal with `status --json`. Never pass the password through a CLI option, shell, environment variable, log, or password grant. Do not copy browser cookies or reuse a session across Manager URLs. Hand off only if CUA cannot reach the page, the identity is wrong, or the requested access exceeds the user's authorization.

The App CLI supports `TRADERESEARCH_MANAGER_CONFIG` for the Manager URL file and `TRADERESEARCH_HOME` for CLI session storage. For a temporary read, set both to paths under one temporary directory on every command, configure only the exact authorized target, verify the resulting principal, then log out and remove the directory. Do not call the shared App-managed store isolated. If the active bundle does not honor these variables, preserve and restore its prior URL and explicitly report that its credential store is shared.

Before ending a temporary session, verify that the installed CLI isolates credential read/write/clear as well as its config and native-session files. Some older implementations still fall back to, write, or delete the shared macOS Manager Keychain items despite both overrides. A source fix is not proof that the signed App contains it. Until the installed implementation or receipt is verified, do not use its logout path if it can clear shared credentials. Use the reviewed device-authorization implementation matching that session format to revoke only this endpoint’s temporary OAuth refresh token, first checking that session_path(endpoint) resolves under the isolated TRADERESEARCH_HOME; preserve shared Keychain entries and then remove the temporary credential directory. Never print or pass the token as a shell/CLI argument. A failed/expired sign-in does not justify borrowing a shared credential.

Check TLS with the exact URL and the client that will make the request. When results disagree, identify each client's trust backend, CA source, and proxy path before drawing a conclusion; a browser using macOS Keychain and an App-bundled Python/OpenSSL runtime may differ. On macOS, `urllib.request.getproxies()` can reveal a system proxy even when the shell has no proxy variables. If that proxy path gives EOF or a different certificate, test the exact Manager host directly with `NO_PROXY`/`no_proxy` on the isolated CLI process. If the bundled CLI still uses the system proxy for that host, `NO_PROXY=*` is acceptable for a one-shot process configured to one Manager URL and making no other network calls; never set it globally. A trust error alone does not show that a different browser or device was used. If the CLI rejects a self-signed certificate that is already trusted in Keychain, compare the full SHA-256 certificate fingerprint with the trusted record, export only that matching Keychain certificate to a temporary CA file, and set `SSL_CERT_FILE` for the one CLI process. Keep the CLI config and credentials isolated as above, then verify the exact Manager URL with normal TLS checks. Check the data-plane port independently; a healthy Manager control port does not prove artifact TLS works. Do not add the certificate to system trust or trust a certificate fetched only over the unverified connection. Use the active TradeResearch app bundle's Manager CLI; do not infer its behavior from a leftover FactorTester CLI or another release wrapper.

If fingerprints differ, first confirm both observations use the same complete Manager URL. Do not compare a localhost/internal Manager certificate with a public Manager certificate just because they belong to the same organization. Also record which physical device, browser profile, network path/proxy, and trust backend produced each observation; a browser and CLI may run on different devices, and a trust error alone does not establish that. Reconnect from the affected client to the same endpoint a few times to check for a rotating or inconsistent certificate, then compare the observed certificate with the already trusted record and a trusted deployment or cloud-console source. Distinguish a certificate's SHA-256 fingerprint (the full DER certificate) from its SPKI fingerprint (the public key): reissuing a certificate with the same key can change the former while preserving the latter. Compare subject, SAN, issuer, serial, validity, and SPKI, then verify the exact URL using the client's configured trusted CA with normal TLS checks. A matching SPKI alone is not sufficient when the configured policy pins the full certificate; do not weaken that policy. Never trust a certificate solely because it was fetched over the same unverified connection, disable TLS verification, or use `curl -k`. If the CLI lacks a CA that is already trusted by the user or system, use that trusted CA for the current process only; do not change system trust or pin a newly fetched certificate.

If the Manager or device page is unreachable, verify the configured target and network reachability, then report the result. Do not silently switch between internal and public Managers, borrow another session, or restart a server.

## Update the local client

The App's Sparkle updater is controlled by the sibling research/client CLI, not `traderesearch-manager`: `/Applications/TradeResearch.app/Contents/Resources/TradeResearch/bin/traderesearch client app-update check --wait 30 --json`. Re-read `client app-update status --json`; only report the result it actually returns, and call it current only when its state is `current`. If `latest_version` is empty, say that explicitly rather than inferring a release number. When an update is available, use `client app-update download`; restart only after the updater reports the package prepared. A timeout or unchanged idle state is unconfirmed; do not replace the App outside its signed updater.

The standalone runtime bundle has a separate update path. Use traderesearch client update --profile <profile> --dry-run only when the active receipt or executable is behind the required source and a trusted signed profile is available. Skill or documentation edits do not require rebuilding the large runtime.

## Network topology and commands

Desktop, web, mobile, research CLI, and Manager CLI are clients. A personal desktop runtime is not a Manager-managed execution node or dispatched Job worker. A Docker Manager on the same machine is a separate deployment; use the confirmed topology.

Read --help at command boundaries. Use --json for automation and check exit codes.

- jobs list|ports|show|cancel|retry|continue|approve: inspect or explicitly change Jobs.
- artifacts list|download|delete: inspect, transfer, or explicitly delete Job artifacts.
- storage usage and transfers metrics: inspect bounded storage and transfer metrics.
- devices list|summary|revoke: inspect devices or explicitly revoke access.
- services list|start|stop|restart-api|restart-bundle|force-stop: manage Manager-owned services.
- server inspect|access|health|network|federation|database: inspect redacted Manager state and connection declarations.
- client release|release-upload: publish a client only when explicitly authorized.

This CLI does not provide SSH, host restart, container lifecycle, tunnel changes, or source transfer. Available commands do not grant publication, migration, deployment, or cleanup authorization.
