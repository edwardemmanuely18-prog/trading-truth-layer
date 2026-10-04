# Provider Reporting Engine — Rebuilt Foundation

## Boundary

Provider Reporting Engine is a separate evidence-acquisition engine alongside
the existing Desktop Trading Engine, Gateway Engine and Financial Engine.

It consumes an already-established TTL Provider Connection and hands report
evidence into the existing Universal Evidence Adapter.

It does not:
- verify claims;
- calculate trust;
- reconcile source systems;
- write directly to the Evidence Registry;
- create a second credential store;
- duplicate Provider Connections.

## Canonical pipeline

ProviderConnection
  -> Provider Reporting Adapter
  -> Report Capability / Definition
  -> Acquisition Connector
  -> Original Provider Report Artifact
  -> SHA-256 identity + immutable preservation
  -> Provider-neutral parser
  -> Provider-specific report mapping
  -> Provider-neutral normalization
  -> Reporting validation
  -> Existing UEA RawEvidence
  -> Existing Universal Evidence Synchronizer
  -> Canonical Evidence / Evidence Registry

## Provider adapters included

1. MetaTrader 5
2. MetaTrader 4
3. MotiveWave
4. cTrader
5. NinjaTrader
6. Sierra Chart
7. Interactive Brokers
8. Binance
9. Kraken

## Initial testing strategy

For each existing Provider Connection:

1. Resolve connection by its existing connection ID.
2. Confirm workspace/provider identity.
3. Resolve the Provider Reporting adapter.
4. Resolve declared report catalog.
5. Resolve supported acquisition methods.
6. Acquire an official report artifact (portal export or supported remote API).
7. Preserve original bytes and verify SHA-256.
8. Parse without inventing provider truth.
9. Map to existing evidence types.
10. Preserve provider-source vs provider-derived class.
11. Convert to UEA RawEvidence.
12. Run existing UEA synchronization.
13. Verify canonical Evidence Registry records.
14. Compare reporting evidence against existing API/Gateway evidence only
    after both acquisition paths have independently registered source evidence.

A provider is not "implemented" merely because its adapter imports. Steps 1–13
are the completion gate.

## Remote acquisition

OAuth/API/SFTP are declared where appropriate, but remote fetchers must be
explicitly injected. This keeps credentials and provider authentication under
the existing Provider Connections/security architecture.

## Credential rule

The Reporting Engine does not log or print credentials and does not create
another credential persistence mechanism.
