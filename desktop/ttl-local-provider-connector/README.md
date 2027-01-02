# TTL Local Provider Connector — shared core and worker host

This package establishes local platform primitives and worker-process
supervision for the TTL Local Provider Connector. It does not activate a
provider or replace the existing TTL Windows Agent, IBKR Bridge,
Provider Connections service, or evidence-acquisition engines.

## Included

- Windows and macOS per-user application-data paths.
- A fail-closed credential-store abstraction backed only by Windows Credential
  Manager or macOS Keychain.
- A versioned provider-pack manifest model and metadata-only local registry.
  Provider identity and engine ownership are confirmed by an injected resolver
  backed by TTL's canonical provider identity contract.
- A bounded, versioned JSON-lines worker request/response contract with
  correlation, opaque credential references, secret-field rejection and a
  read-only operation allowlist.
- A one-request-per-process worker host using private stdin/stdout pipes,
  hash-pinned interpreter and entrypoint paths, a scrubbed environment,
  bounded queue/concurrency, request deadlines, process cleanup and
  sanitized health counters.
- An opt-in, authenticated IBKR Bridge loopback IPC client/server binding (LPC-03D), limited to read-only operational summaries.
- Regression tests and a dedicated Python 3.11 / 3.12 GitHub Actions workflow.

## Worker trust and isolation boundary

The worker host accepts only WorkerLaunchSpec definitions supplied by trusted
host code. Provider manifests cannot choose an executable, command-line flags,
entrypoint path or environment variables. Runtime and entrypoint SHA-256 hashes
are checked immediately before process creation. Package entrypoints cannot
traverse outside the package root or use symlink components.

The host starts the interpreter without a shell, passes one validated request
over stdin, accepts one correlated response from stdout, drains but never
retains worker stderr, and terminates the worker on timeout, protocol failure,
cancellation or host shutdown. Queue and process concurrency are bounded.

**This is process supervision, not a complete OS sandbox.** LPC-03B does not
yet configure Windows restricted tokens/AppContainer/Job Objects, macOS
sandbox profiles, filesystem ACLs, network denial or resource quotas enforced
by the operating system. On POSIX the host starts a new process session and
terminates that process group; on Windows this slice terminates the direct
worker process only. Before any untrusted provider code is enabled, a later
platform host must add OS-enforced containment and descendant-process cleanup.

The package installer and signature-verification/trust-anchor lifecycle are
also not implemented. Hash pinning detects changes relative to a trusted
registration record; it does not establish who produced that record and does
not eliminate a time-of-check/time-of-use race if an attacker can modify the
package or executable after verification. Runtime and package directories
must therefore be installed from a trusted source and protected against
untrusted writes. Manifests remain descriptive metadata, not execution
authorization.

## Authenticated IBKR Bridge IPC (LPC-03D)

The existing IBKR Bridge can publish a local endpoint only after the user
explicitly enables Local Provider Connector in the Bridge desktop UI and
restarts the Bridge. The setting is machine-local, disabled by default, and
is forced off when a connection profile is imported. The shared core does not
start the Bridge or enable this listener on its own.

The listener binds exclusively to 127.0.0.1. A random 256-bit shared secret is
provisioned into Windows Credential Manager or macOS Keychain; it is not put
in the profile, endpoint file, environment, command line or logs. The client
and Bridge perform mutual HMAC challenge/response authentication with fresh
nonces, derive a session key using HKDF-SHA256, and encrypt framed messages
with AES-256-GCM. Endpoint metadata is authenticated, restricted to the current
user, and protected by single-instance process ownership.

The wire allowlist is limited to health, account-discovery counts and
acquisition collection counts. Requests carry no caller-selected account IDs
or arbitrary payloads. The Bridge remains the owner of the TWS/IB Gateway
session, enrollment, connection credential and canonical Gateway adapter.
This local IPC is not a general remote-control port and does not add trade,
order, transfer or withdrawal operations.

`IBKRBridgeRuntimeAdapter` remains the in-process adapter for an existing
Bridge object. `IBKRLocalIPCRuntimeAdapter` is the separate-process client for
the opt-in Bridge listener. Neither adapter activates a provider or changes
the existing Windows Agent's command lifecycle.

## Credential handling

OSCredentialStore explicitly selects Windows Credential Manager or macOS
Keychain. It refuses unknown platforms, unavailable stores and plaintext or
third-party fallback backends. Worker messages contain credential references,
not credential values. The host does not fetch credentials or forward secrets
to a worker in this slice.

The existing Windows Agent continues to use its established DPAPI identity
stores, and the existing IBKR Bridge continues to use its established OS
credential-store helper. No identity or persisted secret migration is included.

## Platform boundary

The desktop runtime targets Windows x64 and macOS (Intel and Apple Silicon).
Linux is not enabled as a desktop profile; it is a future institutional
service target and the credential-store abstraction fails closed there.

## Deliberately not included

- Cloud/WebSocket transport, device pairing, provider-enrollment polling or
  server command claiming.
- No remotely reachable listener or general inbound control port. The only
  network socket added in LPC-03D is an authenticated, opt-in 127.0.0.1 IBKR
  Bridge endpoint described above.
- Manifest-driven worker registration, dynamic package loading or automatic
  package installation/update.
- Cryptographic package signature verification, trusted-key rotation or
  customer-distributable installers.
- Windows Job Object/restricted-token/AppContainer enforcement or macOS
  sandbox-profile enforcement.
- Provider adapters, live account access, order entry, transfers, withdrawals,
  database migrations, entitlement changes, provider activation or production
  deployment.

## Opt-in runtime integration bindings (LPC-03C)

The package includes an injectable adapter for the Windows Agent's existing
`provider_connector_executors` map. It does not replace Agent enrollment,
DPAPI identity, connector heartbeat, command claim/completion, retries or
provider consent. The caller must construct a canonical `WorkerRequest` from
the already-claimed command and selected connection/account context, using the
Agent's existing account-reference and consent checks. The request UUID must
equal the claimed command UUID. The helper refuses duplicate provider handlers.
Nothing is registered automatically in the packaged Agent.

Worker results are reduced to approved aggregate fields and evidence
references. Raw provider account identifiers, native records, local paths,
order/execution identifiers and secrets are rejected. Worker success is not
TTL verification: the adapter always returns `verified=false` until a trusted
downstream ingestion/verification receipt establishes that state.

The LPC-03C IBKR binding is an in-process adapter over an existing
`TTLIBKRBridge` object. Its public Bridge port serializes operations against
the existing poll loop and returns connection status, account counts and
collection counts only. It does not return broker account IDs or
provider-native snapshots.

LPC-03D adds a distinct `IBKRLocalIPCRuntimeAdapter` client and an
`IBKRLocalIPCService` hosted by the existing Bridge process. The Bridge
listener is published only after the local user explicitly enables the
machine-local setting and restarts the Bridge. It binds to 127.0.0.1, uses an
OS-credential-store secret, mutually authenticates the peer, encrypts frames,
and exposes only health, account-discovery counts and acquisition collection
counts. It does not accept account-selection payloads or mutating broker
operations. The Bridge remains the owner of the imported connection profile,
OS-backed credential, TWS/Gateway session and canonical Gateway adapter.

The bindings remain opt-in and do not replace the Agent's command lifecycle.
They do not poll, pair, claim commands, create a Provider Connection or
auto-launch the Bridge. The LPC host does not open the listener. Only the
existing IBKR Bridge opens its loopback listener after explicit local opt-in.
No provider is automatically registered or activated. Production Agent
startup remains unchanged; OS-enforced worker isolation and package-signature
trust are still required before untrusted provider workers can be enabled.

The current worker process host and runtime adapters are executable primitives
and test targets; no provider is automatically registered or activated.

## Development

    cd desktop/ttl-local-provider-connector
    python -m pip install -e ".[dev]"
    python -m pytest
