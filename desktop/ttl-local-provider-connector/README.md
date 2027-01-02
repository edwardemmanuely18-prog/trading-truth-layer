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

**This remains partial worker isolation, not a complete OS security sandbox.**
LPC-03E adds a Windows Job Object around each worker, assigned before the
suspended process is resumed. The job applies kill-on-close descendant cleanup,
a one-process limit, memory limits and a per-process CPU-time limit. It does
not yet apply a restricted token/AppContainer, filesystem write allowlists or
network denial. Windows Job Objects provide process-tree/resource containment,
not a complete security boundary against a same-user process.

On macOS (and all non-Windows production hosts) worker execution now fails
closed until a separately signed and provisioned sandbox helper is integrated.
POSIX process groups remain available only to the test fixture and are not
treated as production isolation.

LPC-03E also adds Ed25519-signed package verification, an explicit trust-store
model with active / verify-only / revoked key states, bounded ZIP extraction,
immutable version directories, atomic activation pointers, rollback validation
and launch-time re-verification of the signed manifest and every installed
file. Trust-anchor distribution, signed trust-store updates/rotation, code
signing, notarized helper packaging and the customer installer/update channel
are still separate release tasks. Manifests remain descriptive metadata, not
provider authorization.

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
- Provisioning and distribution of the trusted signing-key set, signed
  trust-store updates/rotation, revocation service and customer-distributable
  installers.
- Windows restricted-token/AppContainer, filesystem/network policy or macOS
  signed sandbox-helper enforcement.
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

## Windows Agent host binding (LPC-02D)

The shared host can be attached explicitly to an already-created
`AgentTransportClient` by calling `LocalProviderConnectorHost.attach_agent_transport`.
This is an opt-in library binding, not an Agent startup change. It registers
only the host's already-constructed, canonical-engine-checked provider
executors in the Agent's existing `provider_connector_executors` dispatch map.

The Agent remains the exclusive owner of:
- device identity, bearer token and DPAPI-protected device state;
- enrollment-specific Ed25519 connector keys and DPAPI-protected connector credentials;
- enrollment discovery, pairing, connector heartbeats and credential repair;
- outbound authenticated WebSocket transport, command claiming and acknowledgements;
- retry, revocation and Agent diagnostics/update lifecycle.

No Agent identity, private key, bearer, pairing token or connector credential is
copied into LPC. The caller-supplied request factory still receives the
already-claimed command and Agent state, and remains responsible for applying
the existing provider-consent and account-reference rules. Request UUID and
provider/engine correlation remain enforced by the LPC executor.

The Agent transport exposes duplicate-safe registration and exact-owner
unregistration. The LPC binding attaches transactionally and rolls back partial
registration. During shutdown it detaches each exact executor and waits for
active claimed batches and their acknowledgements to drain before closing the
worker host. A drain timeout leaves the binding retryable; it does not close
the worker runtime underneath an active command.

Nothing is attached automatically in the packaged Agent. No new polling loop,
identity authority, credential store, Provider Connection lifecycle or
provider activation is introduced. MT4, MT5 and cTrader acquisition paths
remain unchanged.

## Read-only Agent control-plane projection (LPC-02E)

The shared host can optionally receive an `AgentControlPlaneAdapter`. It
accepts only a small, immutable `AgentIdentityProjection` (Agent ID and
SHA-256 fingerprint of the public key) and an Agent state store's read-only
`read()` port. The adapter returns a typed snapshot of identity state, cloud
connection state, runtime freshness, version, timestamps and a sanitized
error code.

It does not retain the DeviceIdentity object and never receives or exports
the Agent bearer token, private key, provider-enrollment keys, pairing tokens,
connector credentials, process paths or executable metadata. Unknown state
values are normalized to `unknown`; stale heartbeat age is reported
separately from provider verification.

This is a status/diagnostics projection only. Device identity, credential
storage, enrollment discovery, pairing, outbound transport, command claim,
completion, retry and revocation remain owned by the Windows Agent. The
projection is opt-in and does not attach transports, start polling, or activate
providers.

## Shared identity, readiness and lifecycle (LPC-02F)

The host can bind to the exact, already-running `AgentTransportClient` through
`attach_agent_transport`. The transport remains the owner of device identity,
credentials, pairing, outbound connectivity, command claiming, completion,
retry and revocation. LPC keeps only a weak reference to the transport, derives
a public Agent UUID/key fingerprint projection, and reads the Agent's existing
read-only state port. It does not start or poll the Agent.

The Agent projection distinguishes heartbeat states (`fresh`, `stale`,
`missing`, `invalid` and `future`), runtime state and cloud state. It
normalizes unknown values and exposes sanitized error codes only; bearer
tokens, private keys, pairing tokens, connector credentials and local process
paths are not part of the projection.

`LocalProviderConnectorHost.readiness()` returns one immutable snapshot of
host lifecycle, exact Agent binding, Agent health, package-trust readiness,
worker-host health and OS containment. `control_plane_ready` and
`provider_execution_ready` are separate signals. A control-plane-only host
with no worker definitions may report `ready=true` while
`provider_execution_ready=false`; the warning
`no_provider_workers_registered` makes the scope explicit. When workers are
registered, provider execution remains blocked until package trust and a
complete OS sandbox are available. The current Windows Job Object is partial
containment, and non-Windows production execution remains fail-closed.

Lifecycle transitions are observable as `starting`, `running`, `draining`,
`degraded` and `stopped` (or `failed` on construction failure). Shutdown
unregisters only LPC's exact Agent executors and drains claimed work before
closing the worker runner and optional Bridge client. A failed drain or close
leaves cleanup retryable rather than closing the worker runtime underneath
active work.

These readiness signals do not authorize providers, establish vendor
connectivity, grant account consent, verify imported evidence or assert TTL
verification. No provider activation or production deployment is performed.

## Development

    cd desktop/ttl-local-provider-connector
    python -m pip install -e ".[dev]"
    python -m pytest
