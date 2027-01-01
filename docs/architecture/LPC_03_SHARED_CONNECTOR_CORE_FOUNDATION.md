# LPC-03A — Shared Connector Core Foundation

- Status: Initial implementation slice
- Date: 2027-01-01
- Base: main after LPC-02C merge
- Change class: Additive local desktop package and contract tests
- Production impact: None

## 1. Purpose

The merged LPC-02A/B/C work establishes canonical provider identity, engine
ownership, runtime registry reconciliation and adapter readiness. It does not
create a local connector process or installer.

The original LPC architecture ADR's shared-core and provider-pack work is
therefore split into small implementation increments. LPC-03A establishes the
shared package substrate; later LPC-03 increments add the process host,
outbound control-plane transport, platform-specific lifecycle and provider
workers. Desktop, Gateway and Financial packs remain separate integration
stages.

This sequencing note does not renumber or claim completion of the original
Desktop, Gateway, Financial, certification or release exit criteria.

## 2. Existing components to preserve and reuse

### TTL Windows Agent

The Windows Agent already provides device enrollment and approval, Ed25519
device identity, outbound authenticated WebSocket heartbeat/inventory and
revocation handling. It also has a separate enrollment-specific Provider
Connector identity, command client and provider-keyed executor map, plus
explicit MT5 session-discovery consent and an existing read-only MT5 executor.

Its identities are Windows DPAPI-protected. The Agent is Windows-specific and
includes a Windows-only MetaTrader5 SDK dependency. LPC-03A does not modify or
copy those implementations.

### IBKR Bridge

The IBKR Bridge already provides a cross-platform Windows/macOS desktop shell,
explicit Windows Credential Manager/macOS Keychain selection, the existing
local TWS/IB Gateway collector lifecycle and canonical Gateway adapter use.
It uses a separate connection-scoped TTL credential and local loopback socket
connection.

The official IBKR TWS API Python SDK remains user-installed pending written
redistribution/commercial-use clarification. LPC-03A does not bundle, download
or redistribute that SDK and does not alter the IBKR Bridge or its signing
workflow.

## 3. LPC-03A deliverables

- A new, isolated Python package for shared core primitives.
- Windows/macOS per-user application-data path resolution; Linux rejected until
  the institutional profile is separately accepted.
- Explicit Windows Credential Manager/macOS Keychain backend selection with no
  automatic, plaintext or third-party fallback.
- A strict provider-pack manifest model describing canonical provider/engine
  identity, pack, version compatibility, supported platform, integration
  mode, read-only operations, evidence categories, permissions, worker
  isolation and package-signature metadata.
- A metadata-only plugin registry that requires an injected resolver backed by
  TTL's canonical provider identity contract. Unknown providers and engine
  mismatches are rejected. Registration never enables execution.
- A versioned JSON-lines worker IPC contract with bounded frames, request
  correlation, opaque credential references and a read-only operation
  allowlist.

## 4. Explicit exclusions

LPC-03A does not pair a device or call the TTL cloud control plane, poll provider
enrollments, claim server commands, execute worker processes, load dynamic
plugin code, verify artifact signatures, install/update provider packages or
produce an installer.

It does not change the Windows Agent, IBKR Bridge or canonical engine adapters;
register/enable providers; change entitlements; mutate workspace connections
or credentials; migrate a database; or deploy production services.

Signature metadata is validated structurally only. The future package installer
must verify detached Ed25519 signatures against pinned trust anchors and check
artifact hashes before a package can be accepted or executed.

## 5. Exit criteria

- [ ] Python 3.11 and 3.12 regression suite passes on Linux CI for
      platform-independent logic.
- [ ] Credential backend tests prove Windows Credential Manager/macOS Keychain
      selection and fail-closed behavior for Linux and fallback stores.
- [ ] Manifest tests prove provider/pack/engine consistency, read-only
      operations and signature metadata shape.
- [ ] Registry tests prove canonical TTL ownership is mandatory and duplicate
      or wrong-engine entries are rejected.
- [ ] Worker protocol tests prove correlation, frame-size bounds, schema
      versioning, credential-reference-only handling and mutation rejection.
- [ ] Existing Agent and IBKR Bridge source trees remain unchanged.

## 6. Next increments

- LPC-03B: worker process host, restricted local IPC transport, health and
  diagnostics, update trust/verification design, and desktop lifecycle.
- LPC-03C: integration adapter around existing Windows Agent discovery/
  enrollment and IBKR Bridge without duplicating identity, credential, or
  Provider Connection authority.
- Later provider-pack stages implement NinjaTrader as the first genuinely
  local Desktop integration and IBKR Gateway convergence under existing
  vendor/licensing and Paper-acceptance constraints.
