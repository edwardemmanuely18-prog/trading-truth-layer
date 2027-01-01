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
- A local network listener or remotely reachable IPC endpoint.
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

The IBKR binding is an in-process adapter over an existing `TTLIBKRBridge`
object, not an IPC client for a separately running Bridge executable. Its
public Bridge port serializes operations against the existing poll loop and
returns connection status, account counts and collection counts only. It does
not return broker account IDs or provider-native snapshots. The Bridge remains
the owner of the imported connection profile, OS-backed credential, TWS/
Gateway session and canonical Gateway adapter.

The bindings are opt-in libraries, not production wiring. They do not poll,
pair, claim commands, create a Provider Connection, auto-launch a bridge, open
a local listener or enable a provider. Production Agent and Bridge startup
paths remain unchanged until a separately reviewed host-composition change
provides trusted launch registration, platform isolation and lifecycle ownership.

The current worker process host and runtime adapters are executable primitives
and test targets; no provider is automatically registered or activated.

## Development

    cd desktop/ttl-local-provider-connector
    python -m pip install -e ".[dev]"
    python -m pytest
