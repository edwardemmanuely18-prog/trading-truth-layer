# TTL Windows Agent — Architecture

## Preservation boundaries

The Agent is an additive subsystem. It does not replace or become the owner of TTL Desktop, Desktop Trading Engine, Gateway Engine, existing adapters, bridges, registries, UEA, PSC, API routes or database schemas. The Agent's local discovery registry is private to this package and does not mutate TTL engine registries.

## Stage 1 — Discovery

1. Host inventory reads Windows uninstall-registry metadata and process identity/path metadata.
2. Provider discovery plugins match one immutable inventory snapshot.
3. A local family-scoped registry prevents Gateway plugins entering the Desktop catalogue.
4. Discovery service produces a normalized report.
5. Privacy projection omits installation paths, executable paths and process IDs by default.

## Stage 2 — User-session runtime

1. AgentPaths resolves per-user Local AppData storage on Windows.
2. AgentInstanceLock prevents duplicate runtime instances using an OS-managed file lock.
3. AgentRuntime performs an immediate scan, repeats every 90 seconds by default and writes health heartbeats every 10 seconds.
4. AgentStateStore atomically persists local operational health.
5. SystemTrayController offers scan-now, open-log and exit controls.
6. Startup registration is explicit and writes only to the current user's HKCU Run key. Source/development runs cannot register themselves.
7. Rotating logs and a privacy-minimized support ZIP support local diagnosis.
8. Update manifest verification uses Ed25519 and an explicitly supplied trust-key map. Empty trust configuration fails closed.

## Lifecycle health is not provider health

The Agent reports its own process state, heartbeat and last scan summary. A detected terminal process does not prove a user is logged in, a broker is connected, a bridge is paired, or an account is verified. Those facts require later provider-native authorized plugins and the existing TTL verification lifecycle.

## Provider family ownership

The Desktop discovery catalogue contains ten Desktop providers. IBKR belongs to the Gateway Engine and is excluded. A future Gateway-side Agent capability must use a separate Gateway namespace and Gateway Engine contracts.

## Security posture

- Runtime operates in the signed-in user's session, not as SYSTEM.
- No inbound network listener is exposed.
- Broker secrets, process command lines and process memory are not read.
- Startup is opt-in and current-user scoped.
- Support ZIP content is allowlisted.
- Update metadata is accepted only after Ed25519 signature and release-origin verification.
- No update download or installation is enabled in Stage 2.

## Future transport

Pairing, Agent identity, outbound TLS/WebSocket transport, authorization, heartbeat exchange with TTL Cloud and revocation remain Stage 3. Provider commands must use a typed allowlisted protocol; arbitrary cloud-supplied shell commands are prohibited.
