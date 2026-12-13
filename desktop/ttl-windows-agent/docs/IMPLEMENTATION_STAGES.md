# TTL Windows Agent — Implementation Stages

## Stage 1 — Discovery foundation (this commit)

- [x] Standalone package boundary.
- [x] Ten Desktop provider discovery manifests.
- [x] IBKR excluded from Desktop catalogue and identified as Gateway-owned.
- [x] Read-only Windows registry/process inventory.
- [x] Multi-installation and multi-instance result model.
- [x] Privacy-minimized report projection.
- [x] Unit tests for provider boundaries, detection and privacy behavior.

## Stage 2 — Windows agent lifecycle

- [ ] Signed Windows executable/installer.
- [ ] User-session startup, tray/health surface and graceful shutdown.
- [ ] Version/capability manifest and controlled update mechanism.
- [ ] Agent diagnostics and local support bundle.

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
- [ ] Disconnect, agent loss, terminal restart and revocation tests.
- [ ] Security, packaging, signing and upgrade regression.
- [ ] Explicit acceptance before enabling each provider for customers.
