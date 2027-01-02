# LPC-03C — Windows Agent and IBKR runtime bindings

- Status: Opt-in integration primitives
- Date: 2027-01-01
- Base: LPC-03B merge `ccec823b05823f9aa040e502aa5c4db3db155910`
- Change class: Additive runtime adapters and local Bridge summary port
- Provider activation: None
- Production impact: None

## 1. Purpose

LPC-03C supplies a typed integration boundary between the shared worker host,
the Windows Agent's existing executor map, and an already-instantiated
`TTLIBKRBridge` object. The adapters are opt-in library objects; they are not
installed automatically into either customer application.

## 2. Windows Agent ownership is preserved

The Windows Agent remains authoritative for its existing responsibilities:

- Agent device identity and its existing DPAPI-protected state.
- Provider Enrollment V2 discovery and enrollment-specific Ed25519 connector
  identity/credential storage.
- Connector heartbeat, server command claiming, completion/acknowledgement
  and retry behavior.
- Existing provider consent, inventory and account-reference validation.
- The `provider_connector_executors` dispatch map.

`AgentProviderConnectorExecutor` is a synchronous callable matching that
existing map. It translates an already-claimed command by a caller-supplied
request factory and submits a validated `WorkerRequest` through a dedicated
async-loop thread runner. It does not poll or claim commands itself. It
requires the request UUID to equal the existing command UUID, validates the
provider and response correlation, and cannot overwrite an existing executor
when registered through the helper.

The request factory remains responsible for re-applying the provider-specific
consent and account-binding rules to the claimed command and current Agent
state. No request is accepted from an untrusted manifest and there is no
default request factory.

Worker results are reduced to an allowlist of aggregate fields (counts,
connection/status flags, environment, approved collection counts and evidence
categories). Provider-native records, account identifiers, order/execution IDs,
local paths and secrets are not forwarded. The executor always reports
`verified=false`; worker success alone is not TTL verification or durable
evidence ingestion.

## 3. IBKR Gateway ownership is preserved

IBKR remains a Gateway provider, not a Desktop Agent provider. The existing
Bridge continues to own:

- Its imported connection profile and OS Credential Manager/Keychain token.
- The authenticated connection identity and TTL bridge session.
- The local TWS/IB Gateway socket and callback thread.
- The canonical TTL Gateway Engine IBKR adapter.
- The existing heartbeat and poll loop.

The Bridge gains an in-process `execute_local_operation` port. It permits only
health, connect, account discovery, acquisition-summary and disconnect
operations. It serializes these operations with the existing poll loop using
the same re-entrant lock, refuses caller-supplied account-selection payloads
and rejects work after shutdown begins. Its return projection contains only
connection state, counts and collection counts. Broker account IDs and the
provider-native Gateway snapshot are not returned.

`IBKRBridgeRuntimeAdapter` requires the canonical engine resolver to confirm
that `ibkr` belongs to `gateway`. It consumes an existing Bridge object in
the same process. **It is not an IPC client and does not control a separately
running Bridge executable.** This remains the LPC-03C contract. LPC-03D adds a
separate `IBKRLocalIPCRuntimeAdapter` client and a Bridge-owned
`IBKRLocalIPCService` with mutual authentication, encrypted loopback frames,
OS-backed credential storage and a read-only summary allowlist. See
`LPC_03D_AUTHENTICATED_IBKR_BRIDGE_IPC.md` for the cross-process contract.

## 4. Thread and lifecycle management

`WorkerHostThreadRunner` owns one asyncio event-loop thread and marshals
synchronous Agent executor calls with `run_coroutine_threadsafe`. Request
timeouts cancel the submitted task; `close` closes the worker host, stops
the loop and joins its thread. Concurrent close callers wait for the first
close operation to finish and observe its completion/error.

The IBKR Bridge uses its operation lock for both the original command-poll
path and the new local port. Shutdown acquires that lock before closing the
Gateway adapter, so an in-flight local operation cannot race adapter cleanup.
Account-count reads use the existing account lock.

## 5. Security boundaries and non-goals

- No Agent or connector credential is copied into the worker host.
- The IBKR Bridge credential is never read by the LPC adapter.
- No new pairing, enrollment, command-polling or Provider Connection lifecycle
  is introduced.
- No provider is automatically registered, enabled or launched.
- LPC-03C itself adds no listener, IPC socket, WebSocket, cloud transport or
  command queue. The separate Bridge loopback IPC is an LPC-03D addition.
- No account IDs or raw Gateway snapshots cross the IBKR summary port.
- No order placement/modification/cancellation, transfer or withdrawal
  operation is added.
- No Windows/macOS OS sandbox, installer, package signature verifier or
  production deployment is added by LPC-03C or LPC-03D.

## 6. Validation

The LPC shared-core workflow exercises the Agent executor, thread runner,
strict result projection, correlation, opt-in duplicate-safe registration,
IBKR ownership and summary validation in its Ubuntu/Windows/macOS ×
Python 3.11/3.12 matrix. The existing IBKR desktop cross-platform workflow
compiles the Bridge and runs the Bridge unit suite on Windows x64, macOS Intel
and macOS Apple Silicon. Focused Bridge tests assert that discovery and
acquisition return counts only and that trade, transfer, account-selection
and post-shutdown calls are rejected.

These are regression tests, not real-terminal acceptance. No broker session,
customer account or production Provider Connection was used.
