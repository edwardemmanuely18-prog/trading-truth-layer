# LPC-03D — Production host composition and authenticated IBKR Bridge IPC

- Status: Merged implementation slice
- Date: 2027-01-02
- Merge: `33e3afd07d89cc2378c7cc061de372974f502aa7`
- Pull request: #283
- Change class: Additive opt-in Bridge-side local IPC and shared runtime binding
- Provider activation: None
- Production deployment: None

## 1. Purpose

LPC-03D connects the shared Local Provider Connector runtime to a separately
running instance of the existing TTL IBKR Bridge without moving the Bridge's
credential authority, Gateway session ownership or canonical adapter. It
provides an authenticated local transport and a client adapter that can be
composed by trusted host code.

This slice does not wire the Windows Agent startup path, claim cloud commands,
create Provider Connections or activate a provider.

## 2. Enablement and ownership

The existing IBKR Bridge desktop UI provisions a random IPC key into the
current user's Windows Credential Manager or macOS Keychain and sets a
machine-local profile flag only after explicit user action. The flag is
disabled by default. Profile import forcibly clears the flag so a profile
copied to another machine cannot silently enable a listener. The Bridge
publishes the endpoint only after restart.

The Bridge remains authoritative for:
- TTL enrollment and its existing connection-scoped pairing credential;
- the local TWS/IB Gateway session and callback lifecycle;
- the canonical Gateway Engine adapter;
- serialized polling and local Gateway operations.

The LPC IPC credential is separate from the TTL pairing credential. Neither
credential is included in endpoint metadata, command-line arguments,
environment variables, logs or IPC request payloads.

## 3. Transport and authentication

- The listener binds only to IPv4 loopback (`127.0.0.1`) on an ephemeral port.
- A private per-user endpoint record contains the endpoint identity, PID,
  port and protocol metadata; an HMAC authenticates the record.
- Per-user endpoint and instance-lock files reject symlinks and are protected
  with restrictive POSIX permissions or Windows ACLs.
- A process-lifetime OS lock prevents a second Bridge instance from taking
  ownership of the active endpoint.
- The client and server authenticate each other using HMAC-SHA256 proofs
  bound to fresh 32-byte nonces, endpoint identity and direction-specific
  domain strings.
- HKDF-SHA256 derives a fresh 256-bit session key; AES-256-GCM protects each
  direction-specific frame.
- Frame and handshake sizes, connection timeouts and concurrent handler
  counts are bounded.

This is authenticated loopback IPC, not a remotely reachable listener or a
general-purpose local command channel.

## 4. Operation and data boundary

The protocol currently accepts only:
- `health`: connection state and account count;
- `discover_accounts`: account count only;
- `acquire`: approved collection counts only.

Caller-supplied payloads are rejected. Account IDs, raw provider-native
snapshots, credentials and arbitrary operations do not cross the boundary.
Trade, order, transfer, withdrawal, connect/disconnect and account-selection
operations are not exposed by the IPC wire protocol. The Bridge's existing
cloud command path remains separate and authoritative.

The in-process `IBKRBridgeRuntimeAdapter` remains available for same-process
composition. `IBKRLocalIPCRuntimeAdapter` is the separately running Bridge
client. `LocalProviderConnectorHost` accepts the client only through
explicit trusted host construction; no provider is registered automatically.

## 5. Lifecycle and failure behavior

When local IPC is explicitly enabled, Bridge startup fails closed if the
credential store, endpoint publication or listener startup fails. On shutdown,
the Bridge stops accepting new connections, drains active authenticated
requests, removes only its own endpoint record, releases the instance lock,
and only then closes the Gateway adapter. A failed drain does not permit the
adapter to close underneath an active IPC operation.

The existing Windows Agent lifecycle is unchanged. This PR provides a local
Bridge transport primitive and shared runtime client adapter, not complete
production Agent-to-worker wiring.

## 6. Validation

All PR validation workflows passed on the reviewed head before merge:
- LPC shared core: six OS/Python combinations (Ubuntu, Windows and macOS;
  Python 3.11 and 3.12);
- Provider Connections frontend and backend regressions;
- IBKR backend regression and Windows x64, macOS Intel and Apple Silicon
  packaged desktop builds;
- PowerShell source-bridge pilot;
- Feedback Centre frontend and backend regressions.

These are CI and packaging regressions, not a real-broker Paper-account
acceptance test. No customer account, provider activation, database migration
or production deployment was performed.

## 7. Remaining release gates

The worker host is still a process supervisor, not a complete OS security
sandbox. Before untrusted provider worker code can be enabled, a subsequent
slice must define and validate OS-enforced process containment and descendant
process cleanup on Windows and macOS. Package publisher authentication,
detached signature verification, pinned trust-anchor lifecycle and secure
installer/update behavior also remain outstanding.

## 8. Recommended next milestone — LPC-03E

LPC-03E should establish the platform-enforced worker trust boundary before
wiring provider workers into production Agent or customer-facing host startup.
The design and acceptance criteria should cover Windows process/job containment
and least privilege, macOS sandboxed helper execution and entitlements,
filesystem and network boundaries, resource limits, signed package verification,
trust-anchor rotation, rollback-safe installation/update, and adversarial
tests for child-process escape, tampered packages and shutdown.
