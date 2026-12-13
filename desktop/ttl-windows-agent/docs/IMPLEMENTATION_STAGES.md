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

## Stage 3 — Pairing and authenticated transport

- [x] TTL-scoped one-time pairing codes with ten-minute expiry and one-time redemption.
- [x] Separate Agent device bearer token; only its SHA-256 verifier is persisted server-side.
- [x] Agent-generated Ed25519 key pair; private key and device token protected with Windows DPAPI current-user scope.
- [x] Fresh 60-second server challenge, signed handshake and one-time challenge consumption.
- [x] Agent-initiated outbound HTTPS/WSS transport with bounded reconnect backoff.
- [x] Strict heartbeat-only schema, 16 KB message limit, timestamp validation and monotonic replay sequence.
- [x] Workspace-scoped Agent listing/revocation with append-only lifecycle events.
- [x] Aggregate heartbeat snapshots are sampled; latest health remains on the Agent row.
- [x] Explicit local unpair command; no remote shell or provider command handler exists.
- [x] Separate windowed tray and console companion executables so pairing can accept hidden terminal input.
- [ ] Apply the additive SQL package using the approved Neon preflight/apply/postcheck procedure.
- [ ] Frontend workspace control-plane UI for issuing/revoking pairing codes and managing paired Agents.


## Stage 4 — Provider-native plugins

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
