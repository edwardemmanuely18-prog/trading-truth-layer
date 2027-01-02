# LPC-02D — Windows Agent executor host binding

- Status: Opt-in integration primitive
- Date: 2027-01-02
- Change class: Additive dispatch registration and drain-safe lifecycle binding
- Provider activation: None
- Agent production startup changes: None

## 1. Purpose

LPC-02D allows a trusted host to attach already-constructed
`AgentProviderConnectorExecutor` callables to the existing
`AgentTransportClient.provider_connector_executors` dispatch map. It closes
the remaining library-level gap between LPC-03C executor primitives and the
Agent's current command dispatch port.

It is not a second Agent runtime and does not run independently of the Agent's
existing transport loop.

## 2. Ownership preserved

The Windows Agent remains authoritative for:

- device Ed25519 identity, bearer token and DPAPI-protected device state;
- enrollment-specific connector Ed25519 identities and DPAPI-protected
  provider-connector credentials;
- enrollment discovery, pairing, credential repair and connector heartbeat;
- outbound authenticated WebSocket session and Agent health;
- command claim, dispatch scheduling, completion/acknowledgement, retry and
  revocation behavior;
- Agent diagnostics, installation and update lifecycle.

The LPC host receives only the already-claimed command and Agent state via the
existing executor callable. It does not receive or persist device identity
material, pairing tokens, connector private keys, bearer tokens or provider
credentials. There is no credential migration or second credential authority.

## 3. Registration contract

The Agent transport exposes two narrowly scoped methods:

- `register_provider_executor(provider_key, executor)` normalizes and validates
  the provider key, requires a callable and rejects a duplicate owner.
- `unregister_provider_executor(provider_key, executor, drain_timeout_seconds)`
  removes only the exact callable registered by the caller and waits for
  in-flight provider-command batches to finish.

The transport tracks active batches from before command claiming through
command completion acknowledgements. Unregistration first removes the handler
from future dispatch, then waits for its active count to reach zero. If the
drain deadline expires, the handler remains detached and the active count is
retained so unregistration can be retried. A new handler cannot take that
provider key while the old handler is still draining.

## 4. LPC binding lifecycle

`AgentProviderExecutorBinding` validates the supplied executor set, registers
it transactionally, and rolls back already-registered handlers in reverse
order if a later registration fails. It stores exact callable identity and
never removes another component's handler.

`LocalProviderConnectorHost.attach_agent_transport` attaches the host's
explicitly constructed `agent_provider_executors`. On host shutdown the
binding is detached and drained before the worker event-loop thread is closed.
If drain or ownership validation fails, host shutdown remains incomplete and
can be retried; worker processes are not stopped underneath an active Agent
command.

The binding is explicit and opt-in. It does not modify the Agent CLI,
application startup, enrollment poll schedule or provider consent policy.
There is no automatic provider registration.

## 5. Validation

Focused tests cover:
- normalized provider-key validation and duplicate protection;
- exact-owner unregistration;
- active-command drain timeout followed by successful retry;
- transactional rollback after partial registration;
- preservation of an existing provider executor;
- host detach-before-worker-shutdown ordering and idempotent close.

The Windows Agent CI covers the Agent transport tests on Windows and Ubuntu
with Python 3.11 and 3.12. The LPC shared-core workflow covers the binding and
host lifecycle across Ubuntu, Windows and macOS with Python 3.11 and 3.12.

These are contract and lifecycle tests. They do not activate MT4, MT5,
cTrader, NinjaTrader or any other provider, and do not constitute live provider
or customer acceptance.

## 6. Explicit exclusions

- No Agent device-identity or provider-connector identity migration.
- No transfer of secrets or credentials into the shared host.
- No second Agent polling loop, command client or acknowledgement path.
- No changes to MT4, MT5 or cTrader acquisition.
- No provider activation, database change, deployment or customer release.
