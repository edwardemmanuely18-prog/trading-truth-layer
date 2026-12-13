# TTL Windows Agent — Security Model

## v0.1 security posture

The first release slice is read-only local discovery. It does not authenticate to TTL Cloud and does not access broker credentials.

### Allowed in v0.1

- Read standard Windows uninstall-registry display metadata.
- Read process ID, process name and executable path through the operating-system process inventory API.
- Match these records against the local Desktop provider catalogue.
- Display full paths/process IDs in local diagnostic mode when explicitly requested.

### Prohibited

- Reading process command lines or environment blocks.
- Reading process memory, browser profiles, cookies or password stores.
- Collecting, prompting for, transmitting or persisting broker passwords, API keys, OAuth tokens or refresh tokens.
- Automatically logging into a broker or switching the currently active terminal account.
- Issuing trades, orders, transfers, withdrawals or other financial actions.
- Creating, testing, verifying, activating or synchronizing TTL Provider Connections as a side effect of discovery.
- Exposing an inbound listener on the customer's computer.
- Executing arbitrary commands or scripts received from TTL Cloud.

## Data minimization

Default report serialization omits:
- install locations;
- executable paths;
- process IDs.

The \`--include-local-paths\` CLI option is for local diagnostic use only. A future cloud transport must use a separately defined allowlisted DTO and must never forward local diagnostic fields by default.

## Future pairing/transport requirements

Before cloud pairing is implemented, a separate security design and tests must cover:

- short-lived, single-use pairing authorization scoped to a TTL user and workspace;
- unique revocable agent identity;
- outbound TLS connections with server identity validation;
- device key protection using Windows DPAPI or an equivalent OS-backed secret facility;
- replay protection, request IDs, expiry and bounded message sizes;
- provider/action allowlists with workspace and connection authorization;
- signed agent updates and rollback protection;
- explicit user consent for account discovery and data categories;
- redacted audit events without secret values.

No cloud-provided payload may be interpreted as an operating-system shell command.
