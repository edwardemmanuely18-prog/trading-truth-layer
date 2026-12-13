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

- [ ] TTL-scoped one-time pairing authorization.
- [ ] Revocable device identity and Windows DPAPI key protection.
- [ ] Agent-initiated outbound TLS/WebSocket transport.
- [ ] Heartbeat, reconnect, expiry and revocation.
- [ ] Strict typed job protocol; no arbitrary remote command execution.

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
