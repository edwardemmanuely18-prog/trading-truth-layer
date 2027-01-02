# TTL Windows Agent — Implementation Stages

## Batch 03 — Desktop Provider Pack

### Implemented in this increment

- [x] Created a NinjaTrader 8 AddOn source project under `desktop/ninjatrader-addon/TTLProviderAddOn.cs`. It binds only to `127.0.0.1:17843`, uses authenticated GET-only requests, enforces bounded request/response sizes, and provides read-only account, snapshot, position, order and current-session execution views.
- [x] Added explicit unsupported responses for historical history and derived performance/analysis. No order-entry, cancel, account-connection, transfer or withdrawal route is implemented.
- [x] Added an Agent-owned, per-Windows-user local AddOn key. The Agent generates it once and stores only a DPAPI CurrentUser-protected envelope with domain-separated optional entropy. The key is never included in Agent cloud inventory or replaced with the Agent's cloud bearer token.
- [x] The existing NinjaTrader Agent discovery probe sends that key only in the loopback Authorization header and fails closed if protected key loading fails.
- [x] Updated the existing NinjaTrader bridge and adapter to fail closed when an explicitly selected account ID/name is unavailable; they no longer silently substitute another connected account.
- [x] Added credential-store, authenticated-probe and NinjaTrader account-scope regression tests. The Windows Agent CI workflow now includes the focused backend account-scope tests.

### Remaining implementation and acceptance gates

- [ ] Import and compile the AddOn in the supported NinjaTrader 8 NinjaScript Editor on Windows.
- [ ] Verify the selected NinjaTrader release exposes every referenced AccountItem and connection property; unsupported optional account values must remain null, not fabricated.
- [ ] Verify authenticated health/account/snapshot/position/order/execution requests with a real NinjaTrader process and one or more broker connections.
- [ ] Define and validate the approved handoff from the workstation-local DPAPI AddOn key to the engine bridge runtime. The local key must not be copied into Agent inventory, browser state or cloud telemetry; the engine's existing Provider Connection credential reference remains a separate boundary until that handoff is implemented.
- [ ] Validate account isolation for explicit account ID/name, missing account, reconnect, platform restart and revoked local key.
- [ ] Verify AddOn shutdown closes the listener and port conflicts fail closed with a customer-visible diagnostic.
- [ ] Build/package the AddOn through the supported NinjaTrader installation path and document upgrade/removal behavior.
- [ ] Complete MT4 and MT5 shared connector integration checks against the existing bridge contracts; do not replace either implementation.
- [ ] Complete cTrader compatibility acceptance against the existing TTL-managed Spotware OAuth boundary; do not add a second OAuth or credential lifecycle.
- [ ] Keep NinjaTrader read-only. Historical history, derived trade performance, order entry and mutating operations remain outside this increment.
- [ ] Run the Agent OS/Python matrix, backend account contract tests and a manual Windows NinjaTrader acceptance pass before closing Batch 03.

The source file is an implementation candidate until it has been imported, compiled and exercised in NinjaTrader itself. CI for the Python Agent/backend contracts cannot substitute for that vendor-runtime validation.

## Stage 1 — Discovery foundation

- [x] Standalone additive package boundary.
- [x] Ten Desktop provider discovery manifests.
- [x] IBKR excluded from Desktop Agent catalogue and identified as Gateway-owned.
- [x] Read-only Windows registry/process inventory.
- [x] Multi-installation and multi-instance result model.
- [x] Privacy-minimized report projection.
- [x] Provider boundary, matching and privacy tests.

## Stage 2 — Windows Agent runtime and lifecycle

- [x] Per-user runtime directories under Local AppData.
- [x] Cross-platform-tested single-instance OS file lock.
- [x] Immediate and periodic read-only discovery.
- [x] Local operational heartbeat and atomic health-state persistence.
- [x] Graceful stop and process signal handling.
- [x] Windows system-tray controls for opening the Agent dashboard, running discovery, opening logs and exiting.
- [x] Customer-facing dashboard opens from the Start-menu/desktop shortcut; a second launch reveals the existing instance rather than silently exiting.
- [x] Dashboard exposes explicit, revocable local MT5 read-only session/account consent and masked account previews.
- [x] Opt-in HKCU Run startup registration; no automatic enrollment.
- [x] Customer installer Finish-page launch enabled by default.
- [x] Optional, unchecked per-user Windows sign-in startup task with upgrade preference preservation and uninstall cleanup.
- [x] Background sign-in launch reuses the existing DPAPI identity and exits quietly if first-time pairing has not yet been completed.
- [ ] Validate the generated installer on clean Windows 10/11 x64, including first-run activation, sign-in restart, upgrade preference preservation and uninstall cleanup.
- [x] Rotating local logs.
- [x] Privacy-minimized diagnostic support ZIP.
- [x] Ed25519 signed-update manifest verification; no update download/install without pinned keys.
- [x] Windows executable packaging workflow for internal test artifacts.
- [ ] Production Authenticode certificate and signed release build.
- [ ] Customer-facing installer/MSI and uninstall/upgrade acceptance.
- [ ] Pin production Ed25519 update public key and trusted artifact origin.

## Stage 3 — Pairing, self-service enrollment and authenticated transport

- [x] Agent-initiated one-time device authorization with a ten-minute, human-readable activation code.
- [x] Authenticated workspace review and explicit device approval from the Desktop Provider Connection form.
- [x] Locally generated device secret, bearer token and Ed25519 key; private material remains DPAPI-protected on Windows.
- [x] Backward-compatible legacy direct-pair CLI/API path retained for internal use.
- [x] Separate Agent device bearer token; only its SHA-256 verifier is persisted server-side.
- [x] Agent-generated Ed25519 key pair; private key and device token protected with Windows DPAPI current-user scope.
- [x] Fresh 60-second server challenge, signed handshake and one-time challenge consumption.
- [x] Agent-initiated outbound HTTPS/WSS transport with bounded reconnect backoff.
- [x] Strict heartbeat and read-only ten-provider inventory schemas, bounded message size, timestamp validation and monotonic replay sequence.
- [x] Privacy-minimized inventory snapshot synchronization with opaque installation IDs and local paths/PIDs/account identifiers excluded.
- [x] Device activation request and human-code lookup rate limiting with workspace/user scope.
- [x] Workspace-scoped Agent listing/revocation with append-only lifecycle events.
- [x] Aggregate heartbeat snapshots are sampled; latest health remains on the Agent row.
- [x] Explicit local unpair command; no remote shell or provider command handler exists.
- [x] Separate windowed tray and console companion executables so pairing can accept hidden terminal input.
- [ ] Apply the additive Stage 3 completion SQL package using the approved Neon preflight/apply/postcheck procedure and validate live-device lifecycle acceptance.
- [x] Frontend workspace device register and revocation management retained.
- [x] Self-service activation-code entry, device review and approval embedded in Desktop Provider Connection setup.
- [x] Windows Agent management page redirects new enrollment to the Desktop provider onboarding flow; no PowerShell instructions for normal customers.


## Stage 4 — Provider-native plugins

### Implemented

- [x] Ten provider-specific Windows Agent plugin classes registered independently of TTL's provider engine registry; IBKR remains Gateway Engine-owned and excluded.
- [x] Shared Desktop setup page lists approved Agents, previews the latest synchronized installation inventory, and displays masked provider account previews with installation-scoped opaque references.
- [x] Strict, additive Agent inventory readiness/account schema; Stage 3 snapshots without these optional fields remain compatible.
- [x] MT5 native read-only terminal/account discovery through the pinned Windows MetaTrader5 package. Discovery is disabled by default and requires explicit per-user opt-in; the disable command revokes local consent.
- [x] MotiveWave and MultiCharts local bridge handshakes, heartbeat correlation, and account operations against the existing TTL bridge contracts.
- [x] NinjaTrader AddOn health/account endpoint probing and Quantower bridge health/snapshot probing; HTTP authentication failures are surfaced as pending rather than bypassed.
- [x] Sierra Chart read-only DTC logon, account-list request and logoff; the Agent sends no trading/order messages and reports authentication requirements when the DTC server requires credentials.
- [x] MT4, cTrader and Trading Technologies retain their existing TTL-managed bridge pairing, OAuth and SDK credential boundaries; no parallel credential store is added.
- [x] TradeStation Desktop Engine client/factory reuses the existing Gateway OAuth2/API adapter, resolves secrets through the server-side credential reference, discovers only accounts permitted to that OAuth identity, and requires explicit account selection before evidence acquisition; no parallel OAuth implementation or credential store is added.
- [x] Backend validation rejects raw account identifiers, secrets, duplicate account references and references to unknown installations.
- [x] Windows/Ubuntu Agent tests, backend contract tests, frontend typecheck and Windows package build have passed on earlier Stage 4 revisions.

### Remaining provider acceptance and integration work

- [ ] MT4: complete live Windows acceptance of existing per-connection bridge provisioning and pairing with the intended authenticated terminal. The canonical Provider Connection setup now offers the Stage 5 Agent/install/account binding step.
- [ ] MT5: run live Windows acceptance with multiple existing terminals; confirm process-to-terminal association, account metadata, and that the Stage 5 Agent/install/account binding selects only the intended terminal/account. The Stage 5 setup and route-binding implementation is complete; this live isolation validation is not.
- [ ] cTrader: validate an actual TTL-managed Spotware OAuth identity and explicit permitted account selection.
- [ ] MotiveWave: validate the paired local bridge against a real terminal and configured connection-scoped pairing token.
- [ ] MultiCharts: validate the local bridge handshake/account response with a real terminal and native account(s).
- [ ] NinjaTrader: validate AddOn authentication, health and account access with the existing bridge API key provisioned through the supported TTL path.
- [ ] Quantower: validate bridge authentication and account snapshot with its existing TTL session token.
- [ ] Sierra Chart: validate DTC configuration, logon requirements, account response and graceful logoff with a live Sierra Chart instance.
- [ ] TradeStation: complete live acceptance of OAuth refresh/rotation, permitted account discovery, explicit account selection and account isolation.
- [ ] Trading Technologies: validate the existing backend-managed SDK session and account scope.
- [ ] Bind the selected Agent, installation and account to the canonical Provider Connections test/create lifecycle in Stage 5.
- [ ] Complete per-provider Windows live acceptance, multi-terminal isolation, reconnect/revocation and evidence-scope tests before customer enablement.

## Stage 5 — TTL connection lifecycle integration

### Implemented for MT4 and MT5 setup

- [x] Explicit customer selection of an approved Windows Agent, exact provider installation and (when reported) account from the latest inventory snapshot.
- [x] Bind the selected Agent, installation and account to the canonical Provider Source Context from the existing MT4/MT5 setup lifecycle, using the inventory digest and existing desktop-agent-binding API.
- [x] Inspect any existing binding before replacement and require explicit operator confirmation; failed binding leaves the created Provider Connection intact and retryable.

### Canonical lifecycle boundaries

- [x] Existing Provider Connections service remains authoritative for connection creation.
- [x] Existing engine adapters remain authoritative for connect/verify/acquire.
- [x] Existing UEA remains authoritative for canonical evidence handling.
- [x] Existing PSC remains authoritative for source context, scope, binding and provenance.

### Remaining Stage 5 coverage

- [x] Keep cTrader on its existing Spotware OAuth and explicit permitted-account selection lifecycle; it does not require a local Windows Agent account binding.
- [ ] For MotiveWave, MultiCharts, NinjaTrader, Quantower and Sierra Chart, add the provider-specific canonical create/provision/handshake steps before mounting the shared Agent selection/binding step. Keep each existing TTL bridge, AddOn, API-key or DTC authentication boundary authoritative.
- [ ] For TradeStation and Trading Technologies, preserve the existing server-side OAuth credential-reference and SDK credential boundaries. Add workstation binding only where it contributes actual terminal/install provenance; never collect or copy OAuth or SDK secrets into Agent inventory or PSC authorization.
- [x] Add route-handler regression coverage for the connection-create → Agent-binding → safe detail-projection flow and replacement conflict path; the Provider Connections regression command executes this file explicitly.
- [ ] Complete live Windows acceptance, reconnect/revocation, multi-installation/account isolation and provider-specific evidence-scope validation before enabling any provider for customers.

## Stage 6 — Validation and release

- [ ] Per-provider detection tests on supported Windows versions.
- [ ] Per-provider authenticated connection tests.
- [ ] Multiple installations/accounts and environment isolation tests.
- [ ] Disconnect, Agent loss, terminal restart and revocation tests.
- [ ] Security, packaging, signing and upgrade regression.
- [ ] Explicit acceptance before enabling each provider for customers.
