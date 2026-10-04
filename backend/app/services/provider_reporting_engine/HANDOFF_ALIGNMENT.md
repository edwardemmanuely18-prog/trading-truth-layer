# Provider Reporting Engine — Handoff Alignment v3

This build follows the 11 September 2026 TTL handoff. The Reporting Engine remains an acquisition engine, not a verifier, and converges into the existing UEA/Evidence Registry pipeline.

## Common lifecycle
Connect/authorize -> resolve provider capability -> select report -> acquire raw provider artifact/source -> hash/preserve -> parse -> map -> normalize -> validate -> canonical evidence package -> existing evidence synchronization.

## Acquisition truth rules
- `PORTAL_EXPORT` is a first-class provider report acquisition path.
- `MANUAL_UPLOAD` accepts a provider-issued artifact and records user mediation.
- `AUTHENTICATED_ACCOUNT_RUNTIME` is explicitly marked as provider/platform runtime source data and never claims that the runtime JSON is an official provider-generated report artifact.
- `API_REPORTING` is marked operational only where the adapter contains a real provider request implementation.
- `SFTP` remains declared only where the catalog requires it; no false operational claim is made where a transport implementation is absent.

## Evidence classification
- Provider/platform source records remain `PROVIDER_SOURCE`.
- Provider/platform analytics/statistics remain `PROVIDER_DERIVED`.
- The Reporting Engine never emits `TTL_RECONCILED`.

## Initial catalog
The catalog follows the handoff: MT5, MT4, cTrader, MotiveWave, NinjaTrader, Sierra Chart, Interactive Brokers, Binance and Kraken, with core reports and supplementary derived surfaces where specified.

## Credential boundary
The engine continues to reuse the canonical TTL ProviderConnection and does not create a second credential store. Credential references remain server-side. Raw broker passwords are not introduced by this engine.
