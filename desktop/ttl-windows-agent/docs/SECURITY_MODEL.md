# TTL Windows Agent — Security Model

## Stage 1 and Stage 2 posture

The Agent performs read-only local discovery and persists local operational health. It does not authenticate to TTL Cloud or broker accounts.

### Allowed
- Read standard Windows uninstall-registry display metadata.
- Read process ID, process name and executable path through the OS process inventory API.
- Match these records against the local Desktop discovery catalogue.
- Persist Agent status, timestamps, aggregate scan counts and error class codes.
- Write rotating local logs.
- Register opt-in current-user startup using HKCU Run.
- Create a support ZIP with an allowlisted health projection and Agent logs.
- Verify update manifest signatures against explicitly pinned public keys.

### Prohibited
- Reading process command lines or environment blocks.
- Reading process memory, browser profiles, cookies or password stores.
- Collecting, prompting for, transmitting or persisting broker passwords, API keys, OAuth tokens or refresh tokens.
- Automatically logging into a broker or switching the active terminal account.
- Issuing trades, orders, transfers, withdrawals or other financial actions.
- Creating, testing, verifying, activating or synchronizing TTL Provider Connections as a side effect of discovery.
- Exposing an inbound listener on the customer's computer.
- Executing arbitrary commands or scripts received from TTL Cloud.
- Installing an update whose signature, origin, expiry or artifact hash has not been validated.

## Runtime isolation and storage

- Runtime is per Windows user, not a SYSTEM service.
- State and logs are stored under the user's Local AppData.
- Single-instance lock is OS-managed and released at process exit.
- State writes use a same-directory temporary file and atomic replace.
- Startup registration writes only to HKCU and is opt-in; source runs are refused.
- Health fields contain no account identifiers or credential values.

## Diagnostics

Default discovery output omits install paths, executable paths and process IDs. Support bundles use an explicit state-field allowlist; they do not include environment variables, command lines, account data, registry dumps or arbitrary filesystem content. Local logs are included and should be reviewed before sharing.

## Update verification contract

Signed manifest verification uses Ed25519. A pinned public-key map is supplied by a signed build. Verification covers signature, schema, semantic version, release channel, timestamp validity, artifact SHA-256 syntax and HTTPS hostname allowlist.

An empty trust-key map fails closed. The verifier does not download, execute or install artifacts. No production update channel is enabled until the public trust anchor, artifact origin, code-signing certificate and release pipeline are provisioned.

## Future pairing/transport requirements

Before cloud pairing, a separate security design and tests must cover one-time TTL pairing authorization, revocable Agent identity, Windows DPAPI-protected keys, outbound TLS, replay protection, workspace/action allowlists, signed updates, explicit user consent and redacted audit events. No cloud payload may become an operating-system shell command.
