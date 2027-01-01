# TTL Local Provider Connector (LPC)
## Architecture Decision Record — LPC-ADR-001

- Status: **Proposed; approved direction for implementation planning**
- Date: 2026-12-31
- Scope: Shared local connectivity runtime for Desktop Trading, Gateway and Financial evidence acquisition
- Change class: Documentation and architecture baseline only
- Production impact: None

## 1. Decision

TTL will build **one cross-platform Local Provider Connector product** from a shared core, with three independently governed, optional provider packs:

1. Desktop Provider Pack
2. Gateway Provider Pack
3. Financial Provider Pack

This is neither one monolithic executable containing every vendor SDK nor three separately maintained connector applications.

The product has one installation and lifecycle experience, one device/workspace identity model, one security and transport foundation, and one update trust model. Provider packs are optional and independently versioned. Provider workers that require incompatible runtimes, vendor SDKs or security boundaries execute in isolated processes.

The initial customer-facing desktop targets are Windows x64 and macOS (Apple Silicon and Intel where each dependency supports the target). The architecture must also accommodate a later institutional on-premises gateway deployment, including a Linux service profile. The Linux service profile is an architectural target, not a claim that a customer-ready Linux product already exists.

## 2. Goals

- Provide a secure, cross-platform bridge between a customer-controlled environment and TTL's cloud platform when a provider requires local access.
- Reuse the existing provider adapters, bridges, engine lifecycle, Provider Connections service, UEA and PSC.
- Support local desktop applications, local socket APIs, native SDKs, private-network-only endpoints and approved file exchange.
- Allow a customer to install only the provider capabilities required by its workspace.
- Separate connector/device health from provider authorization, provider verification and evidence acquisition status.
- Preserve workspace isolation, source provenance, data minimization and auditable acquisition.
- Allow desktop and institutional on-premises deployment profiles without maintaining independent product codebases.
- Keep provider-specific SDK, OS and vendor-license requirements outside the shared runtime.

## 3. Non-goals

The connector is not:
- A replacement for any of the three TTL evidence acquisition engines.
- A replacement for existing provider adapters, MT4/MT5 bridges, cTrader OAuth, IBKR Gateway adapter or canonical evidence processors.
- A broker terminal, trading workstation, order router or portfolio-management system.
- A universal credential vault or a place to collect broker usernames, passwords or MFA codes.
- A remote shell, general-purpose command executor or arbitrary code execution service.
- A requirement for providers that can be integrated securely through their approved cloud APIs.
- Evidence that a provider is implemented merely because its application is discovered or its API endpoint is reachable.

Order placement, order modification, cancellation, transfers, withdrawals and custody actions are outside the initial LPC scope. Provider capabilities must be read-only unless a separately governed product decision and risk review explicitly expands them.

## 4. Target architecture

```text
TTL Control Centre / Provider Connections
             |
             | workspace-scoped enrolment, approval, policy and revocation
             v
TTL Cloud Connector Control Plane
             ^
             | outbound authenticated TLS / WSS only
             |
+----------------------------------------------------------+
|              TTL Local Provider Connector                |
|                                                          |
|  Shared Core                                             |
|  - device identity and pairing                           |
|  - secure credential-store abstraction                   |
|  - workspace binding and revocation                      |
|  - typed job protocol and response correlation           |
|  - health, diagnostics, audit and update verification    |
|  - local policy and capability enforcement               |
|                                                          |
|  Optional Provider Packs                                 |
|  +----------------+ +----------------+ +---------------+ |
|  | Desktop Pack   | | Gateway Pack   | | Financial Pack| |
|  | provider       | | provider       | | provider      | |
|  | plugins/workers| | plugins/workers| | plugins/workers||
|  +----------------+ +----------------+ +---------------+ |
+----------------------------------------------------------+
             |
             | provider-specific, least-privilege local IPC
             v
 Local terminal / local API / vendor SDK / private network /
 customer-approved report or file exchange
             |
             v
 Existing TTL Provider Connection and Engine adapters
             |
             v
 Desktop Trading Engine | Gateway Engine | Financial Engine
             |
             v
 UEA canonical evidence handling + PSC source context,
 scope, binding and provenance + validation/verification
```

The diagram is logical. A provider with a direct cloud API may bypass the LPC and connect through its existing or future cloud adapter. The LPC is used only when its local execution context adds a real integration capability.

### 4.1 Shared core responsibilities

The shared core owns:
- Application lifecycle, single-instance policy and deployment profile.
- Device identity, one-time pairing, explicit workspace approval and revocation.
- Platform service abstractions (secure storage, process discovery, startup integration, logging and IPC).
- Outbound transport, reconnect/backoff, message size limits, request IDs, replay protection and protocol version negotiation.
- Typed, capability-scoped acquisition job dispatch.
- Local policy evaluation: provider, workspace, connection, account reference, environment, operation and evidence-category allowlists.
- Health and diagnostics that do not leak credentials, account identifiers or local filesystem details.
- Signed release/update manifest verification and update-channel policy.

The shared core does not make provider verification decisions or normalize evidence into engine canonical models.

### 4.2 Provider packs

Each pack owns only the provider-specific plugin catalogue, runtime dependencies and provider worker implementations for its engine family.

A pack is:
- Optional at install time.
- Independently versioned and compatibility-declared.
- Signed and hash-verified before loading.
- Explicit about supported operating systems, architectures and provider versions.
- Explicit about API/product edition, SDK dependency, licence/redistribution constraints and required entitlements.
- Restricted to declared capabilities and typed messages.
- Unable to register itself as a new canonical engine or bypass the TTL Provider Connections lifecycle.

A provider manifest must declare at least:
- provider ID and canonical engine ID;
- plugin and protocol versions;
- supported OS/CPU/runtime combinations;
- integration mode(s);
- required provider application/API version;
- required entitlements, vendor approvals and SDK dependencies;
- declared operations and evidence categories;
- required permissions and whether user consent is necessary;
- read-only status and environment restrictions;
- health/readiness semantics;
- signing identity and package digest;
- certification and customer-acceptance status.

### 4.3 Worker isolation

Do not load all native SDKs into one long-lived process.

The shared core should communicate with provider workers over restricted local IPC. Use OS-supported local IPC (for example, named pipes on Windows and Unix-domain sockets on macOS/Linux), with peer identity checks, restrictive permissions, bounded payloads and versioned message schemas.

Separate workers are required when a provider SDK has incompatible runtime requirements, native-library conflicts, process-global state, vendor licensing restrictions or a materially different privilege profile. A worker crash must not terminate the shared core or unrelated provider workers.

No worker may open a remotely reachable listener. Any provider-required local callback/listener must be bound to loopback or the narrowly approved customer network interface, authenticated, documented and independently threat-modelled.

## 5. Deployment profiles

### 5.1 Desktop profile — initial customer release

- Per-user installation and execution; do not require local administrator privileges for ordinary operation.
- Windows x64 and macOS builds from a shared source tree.
- OS credential storage: Windows Credential Manager/DPAPI and macOS Keychain.
- Application/process discovery only where required by the provider plugin.
- Explicit consent before local account/session inspection.
- No background auto-start unless the user or administrator explicitly enables it.
- Customer can stop, pause, unpair and revoke the connector.
- Connector initiates outbound TLS/WSS; no general inbound control port.
- Windows artifacts require Authenticode signing and clean-machine SmartScreen validation.
- macOS artifacts require Developer ID signing, hardened runtime, notarization and stapling.
- Provider SDK packaging is subject to each vendor's written redistribution and commercial-use terms.

### 5.2 Institutional on-premises profile — architecture target

The same shared core may run as a managed service or gateway within an institution's controlled network.

- Intended for Windows Server or Linux hosts where supported by the selected provider workers.
- Managed service identity, explicit administrator provisioning and institution-controlled secret source.
- Explicit workspace/tenant binding; no implicit access to every network segment or data source.
- Network egress allowlist and institution-approved proxy support.
- Segregated provider workers, least-privilege service accounts and auditable configuration.
- No user-session desktop discovery unless separately enabled and justified.
- Linux packaging, service hardening, secret integration and customer acceptance are a later delivery phase.

The server profile must not be enabled merely by changing a command-line flag on a desktop package. It requires a separate deployment configuration, threat model and acceptance suite while retaining the same core protocol and provider manifests.

## 6. Provider connection modes

The architecture must support multiple modes; a provider is not permanently tied to one mode. The correct mode depends on the specific product edition, vendor-approved API, deployment location, SDK, entitlement and customer network.

Supported mode identifiers:

- `cloud_api`: direct TTL-to-provider HTTPS/API integration; LPC normally not required.
- `cloud_stream`: direct hosted streaming API (WebSocket, gRPC or equivalent); LPC normally not required.
- `local_socket`: customer-local application or gateway socket API.
- `native_desktop_plugin`: provider-native plugin/add-on inside a desktop application.
- `local_sdk_worker`: vendor SDK requiring execution in a customer-controlled local runtime.
- `private_network_relay`: secure outbound relay from an institution's private network.
- `file_exchange`: explicitly authorized report/export acquisition, with source-file hashing and provenance.
- `hybrid`: a declared combination of the above.

The provider adapter must remain the canonical owner of provider semantics. The LPC handles transport and local execution only. A mode selection must never silently change evidence meaning or verification criteria.

## 7. Canonical provider ownership

The approved target ownership is:

### Desktop Trading Engine
- MetaTrader 4 (MT4)
- MetaTrader 5 (MT5)
- cTrader
- NinjaTrader

### Gateway Engine
- Interactive Brokers (IBKR)
- Match-Trader
- DXtrade
- Rithmic
- CQG
- Trading Technologies (TT)

### Financial Engine
- Addepar
- FundCount
- SimCorp One
- SS&C Geneva
- Bloomberg AIM

The ownership above is canonical at the product architecture level. Existing legacy adapters or UI catalogues in another engine must not be removed until repository references, stored provider identifiers, active connection records, API routes, test fixtures and migration requirements have been reconciled. Until that audit is complete, legacy paths are compatibility-only and must not become the basis of new integrations.

## 8. Provider-specific connector policy

### Desktop pack

- **MT4:** preserve the existing TTL MT4 EA/bridge and Desktop adapter. LPC may discover the terminal, manage device lifecycle and facilitate existing bridge pairing. It must not duplicate MT4 evidence operations or create another account credential store.
- **MT5:** preserve the existing outbound EA/bridge and Desktop adapter. Local native inspection remains explicit-consent, read-only and optional. Never upload broker login/password or terminal paths.
- **cTrader:** cloud-first through the existing TTL-managed OAuth/Open API lifecycle. LPC is optional for local discovery or customer-specific network needs; it is not a mandatory cTrader transport.
- **NinjaTrader:** Windows-specific provider worker/AddOn integration. Require a real authenticated AddOn handshake and explicit account selection. Application detection or a reachable health endpoint alone is not verification.

### Gateway pack

- **IBKR:** first local Gateway pack implementation. Reuse the current cross-platform IBKR bridge and canonical Gateway Engine adapter. Connect only to a customer-authenticated local TWS/IB Gateway session, with explicit Paper/Live environment validation and read-only operations. Do not duplicate the old Desktop adapter. Do not bundle the official IBKR SDK until redistribution and commercial-use permission is resolved.
- **Match-Trader:** prefer the current vendor-approved Broker API v2 interface where the customer's contract and deployment allow direct cloud access. LPC is not the default.
- **DXtrade:** prefer authorized REST/WebSocket/FIX integration directly from the Gateway service where reachable and permitted. Use an on-prem relay only for a documented network or deployment constraint.
- **Rithmic:** select the vendor-authorized R|API+ or R|Protocol API integration for the customer's entitlement. A local worker may be required by the chosen SDK/deployment. Confirm platform, conformance and licensing constraints before selection.
- **CQG:** prefer an authorized hosted WebAPI integration where contracted. A local worker is conditional on use of a Client API or a customer-local CQG environment.
- **Trading Technologies:** canonical owner is Gateway Engine. Prefer the approved REST/FIX or server-side SDK interface; a local worker is conditional on a customer-side .NET/native runtime requirement. Existing Desktop Engine references are legacy/compatibility pending ownership reconciliation.

### Financial pack

- **Addepar:** cloud-first API integration using customer-authorized API credentials and least-privilege scopes. LPC is not the default.
- **FundCount:** prefer an approved API or customer-authorized report/export channel. Use the on-prem relay where deployment/network topology requires access from inside the customer's environment.
- **SimCorp One:** use only the APIs, data services and file interfaces enabled for the customer's deployment and entitlement. LPC is conditional on private-network or local runtime requirements.
- **SS&C Geneva:** do not assume a generic public API or fixed protocol. Confirm product/version, deployment model, vendor-approved interface, customer entitlement and supported extraction scope before committing to an adapter or worker.
- **Bloomberg AIM:** use only Bloomberg-approved and customer-entitled connectivity/data services. Confirm the AIM deployment, permitted interfaces, data rights and commercial/vendor approvals before selecting API, FIX, file or server-side integration.

These are initial integration-mode decisions, not assertions that vendor-specific adapters, entitlements or contracts have already been completed. Every provider requires a technical discovery and vendor/customer acceptance record before implementation is labelled operational.

## 9. Provider lifecycle and truthful maturity states

Keep product-wide capability maturity separate from workspace connection state.

The lifecycle should distinguish:

1. **Catalogued** — provider and intended engine ownership are registered.
2. **Discovery available** — a local application or endpoint can be detected; this is not authentication.
3. **Connector enrolled** — the device/gateway is paired and approved for a workspace.
4. **Provider authorized** — vendor authentication/entitlement has been confirmed.
5. **Account selected** — the user explicitly selects the intended provider account or scope.
6. **Provider verified** — the canonical engine adapter has completed its verification contract.
7. **Evidence acquired** — a bounded acquisition operation completed.
8. **Evidence validated** — canonical validation, provenance and integrity requirements passed.
9. **Suspended / action required** — a separate status, never silently treated as operational.

A provider can be operational as a product capability while an individual workspace still requires authorization, account selection, configuration or remediation. Conversely, an enrolled connector does not mean every provider pack or provider account is ready.

## 10. Security requirements

- Device identity must be distinct from provider credentials and connection identity.
- Pairing must be short-lived, single-use, workspace-scoped, explicitly approved and revocable.
- Device private keys and provider credentials must use the OS or institution-approved secure store; unsupported/plaintext fallback fails closed.
- The server sends typed acquisition jobs, not scripts, shell commands, SQL, arbitrary URLs or code.
- Enforce an allowlist over provider, connection, account reference, workspace, environment, operation and evidence category.
- Enforce message schema/version, bounded size, timestamp validity, nonce/challenge and monotonic replay sequence.
- Outbound TLS/WSS only from the connector core. Never trust a provider endpoint or redirect supplied in an unvalidated job.
- Provider SDK workers run with least privilege and restricted filesystem/network access.
- Logs, heartbeats, inventory and support bundles exclude raw credentials, MFA data, full account identifiers, access tokens, process command lines and unnecessary local paths.
- Every acquisition response is correlated to its authorized request and carries source/provider identifiers, observation/acquisition timestamps and integrity metadata as applicable.
- No connector/device heartbeat may be interpreted as provider verification.
- Signed packages, pinned update trust anchors, artifact hashes, rollback protection and secure release channels are mandatory before customer update enablement.
- Every provider pack requires a threat review and provider-specific security acceptance.

## 11. Existing repository components to reuse

The following are reuse candidates, not permission to rewrite them:

- `desktop/ttl-windows-agent`: device discovery, enrollment, approval/revocation, authenticated outbound transport, health and diagnostics, provider readiness and signed-update verification.
- `desktop/ibkr-bridge`: cross-platform desktop shell, Windows Credential Manager/macOS Keychain abstraction, IBKR profile lifecycle and existing local collector protocol.
- `backend/app/services/provider_connections`: canonical provider connection lifecycle, enrolment and credential references.
- `backend/app/services/evidence_acquisition/desktop_trading_engine`: canonical Desktop adapters, bridges, provider lifecycle and evidence processing.
- `backend/app/services/evidence_acquisition/gateway_engine`: canonical Gateway adapters and IBKR Gateway integration.
- `backend/app/services/evidence_acquisition/financial_engine`: canonical Financial Engine evidence processing.
- UEA: canonical evidence handling.
- PSC: source context, scope, binding and provenance.

### Preservation rules

- Do not replace the validated MT4, MT5 or cTrader adapters.
- Do not make cTrader depend on a local connector.
- Do not move evidence normalization or verification into the LPC.
- Do not make the LPC's private discovery catalogue a competing TTL provider registry.
- Do not create a second Provider Connection lifecycle or credential authority.
- Do not change production databases, migrations, deployment settings or provider connection records in LPC-01.
- Do not remove legacy IBKR or Trading Technologies Desktop references until the ownership audit and compatibility plan are approved.

## 12. Delivery sequence and exit criteria

### LPC-01 — Architecture and provider ownership reconciliation
- [x] Record one shared cross-platform core with three optional packs.
- [x] Define desktop and institutional on-premises deployment profiles.
- [x] Define provider ownership and initial integration modes.
- [x] Record repository reuse and preservation boundaries.
- [ ] Complete code-level audit of duplicate/legacy provider ownership and connection routes.
- [ ] Approve provider-by-provider API, entitlement and SDK/licensing discovery records.

### LPC-02 — Shared connector foundation
- [ ] Inventory and select reusable Windows Agent and IBKR Bridge components.
- [ ] Define platform abstraction and secure storage interfaces.
- [ ] Define the versioned typed acquisition-job protocol.
- [ ] Define plugin manifest, signature and worker isolation contracts.
- [ ] Add cross-platform unit/contract tests before provider pack integration.

### LPC-03 — Desktop pack
- [ ] Integrate discovery and lifecycle with canonical Provider Connections.
- [ ] Preserve MT4/MT5 EA bridge flows and cTrader OAuth.
- [ ] Implement and certify NinjaTrader local worker/AddOn.
- [ ] Complete multi-terminal/account isolation and reconnection acceptance.

### LPC-04 — Gateway pack
- [ ] Converge IBKR Bridge with shared core without changing Gateway adapter semantics.
- [ ] Complete IBKR Paper account acceptance and release gates.
- [ ] Integrate Match-Trader and DXtrade cloud-first paths.
- [ ] Validate Rithmic, CQG and TT deployment-specific workers and entitlements.

### LPC-05 — Financial pack
- [ ] Complete vendor/customer discovery for Addepar, FundCount and SimCorp One.
- [ ] Establish SS&C Geneva and Bloomberg AIM approved interfaces and entitlement requirements.
- [ ] Implement API/file/private-network paths based on confirmed customer deployments.
- [ ] Prove source integrity, scope and record reconciliation.

### LPC-06 — Certification and release
- [ ] Windows and macOS clean-machine installation and upgrade acceptance.
- [ ] Code signing/notarization and update trust anchors.
- [ ] Provider-specific security and evidence acceptance.
- [ ] Workspace isolation, revocation, reconnect and failure-recovery acceptance.
- [ ] Customer documentation and support/recovery procedures.
- [ ] Separate approval for any Linux institutional gateway release.

## 13. LPC-01 acceptance boundary

LPC-01 is complete as an architecture baseline when:
- The shared-core/three-pack decision is recorded.
- Provider ownership and intended connection modes are explicit.
- Existing implementation reuse and preservation rules are documented.
- Unresolved vendor/API/licensing assumptions are visible rather than represented as completed work.
- No production code, database or deployment changes have been made.

This ADR authorizes the next design and audit steps only. It does not authorize provider enablement, customer distribution, a production migration or a public connector release.
