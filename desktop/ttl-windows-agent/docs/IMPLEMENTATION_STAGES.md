# TTL Windows Agent — Implementation Stages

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
- [x] Windows system-tray controls for scan, logs and exit.
- [x] Opt-in HKCU Run startup registration; no automatic enrollment.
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

### Implemented in the Stage 4 onboarding/readiness increment

### Implemented in the Stage 4 provider-plugin increment

- [x] Ten provider-specific plugin classes registered separately from TTL's provider engine registry; IBKR remains excluded.
- [x] MT5 read-only terminal/account probe using the Windows MetaTrader5 package; explicit per-user opt-in and disable commands are required before native attachment.
- [x] Masked account labels and HMAC-derived opaque account references, scoped to visible installation references; raw account IDs and executable paths remain local.
- [x] MotiveWave and MultiCharts correlated handshake/heartbeat/account operations against their existing local TTL bridge contracts.
- [x] NinjaTrader AddOn health/account endpoints and Quantower bridge health/snapshot endpoints are probed without sending credentials; unauthorized responses remain explicit.
- [x] Sierra Chart DTC read-only logon/account-list/logoff probe; no order-related message types are emitted.
- [x] MT4, cTrader, TradeStation and Trading Technologies retain their existing TTL-managed pairing/OAuth/SDK credential boundaries; no second secret store is introduced.
- [x] Strict backend/frontend inventory contract includes readiness and masked account previews while remaining compatible with older Stage 3 snapshots.
- [ ] Live Windows validation with installed vendor terminals, bridge configurations and authorized provider sessions.

- [x] Shared Desktop setup form uses the approved Windows Agent inventory for provider installation discovery across all ten Desktop providers.
- [x] Inventory carries an optional strict provider-readiness result while remaining backward compatible with Stage 3 snapshots.
- [x] Read-only, bounded, fixed-loopback health/listener checks for the existing MotiveWave, MultiCharts, NinjaTrader, Quantower and Sierra Chart local interfaces.
- [x] Explicit pending states for MT5 native attachment, MT4 bridge pairing, cTrader/TradeStation OAuth and Trading Technologies SDK authorization.
- [x] Provider-specific discovery/readiness/authentication guidance rendered by all ten provider form definitions.
- [x] Readiness contract and privacy tests reject secrets, account identifiers, commands and unknown statuses.
- [x] Windows Agent test matrix, backend inventory-contract tests and frontend TypeScript CI passed for this increment.
- [ ] Complete live Windows-machine verification against each installed provider and its actual bridge/OAuth/SDK session.

- [ ] MT5 session attachment and account discovery.
- [ ] MT4 existing bridge discovery/pairing health.
- [ ] cTrader existing OAuth lifecycle integration.
- [ ] MotiveWave existing bridge discovery/pairing health.
- [ ] MultiCharts existing bridge discovery/health.
- [ ] NinjaTrader existing AddOn discovery/health.
- [ ] Quantower existing bridge/native API discovery.
- [ ] Sierra Chart DTC endpoint discovery/health.
- [ ] TradeStation existing OAuth/API integration.
- [ ] Trading Technologies existing SDK integration.
- [ ] IBKR remains a separate Gateway Engine capability.

## Stage 5 — TTL connection lifecycle integration

- [ ] Explicit customer selection of discovered terminal/account.
- [ ] Existing Provider Connections service remains authoritative for connection creation.
- [ ] Existing engine adapters remain authoritative for connect/verify/acquire.
- [ ] Existing UEA remains authoritative for canonical evidence handling.
- [ ] Existing PSC remains authoritative for source context, scope, binding and provenance.

## Stage 6 — Validation and release

- [ ] Per-provider detection tests on supported Windows versions.
- [ ] Per-provider authenticated connection tests.
- [ ] Multiple installations/accounts and environment isolation tests.
- [ ] Disconnect, Agent loss, terminal restart and revocation tests.
- [ ] Security, packaging, signing and upgrade regression.
- [ ] Explicit acceptance before enabling each provider for customers.
