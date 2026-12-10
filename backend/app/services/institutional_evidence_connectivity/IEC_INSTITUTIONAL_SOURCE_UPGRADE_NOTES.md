# TTL V2 IEC — Institutional Source Acquisition Upgrade Notes

## Scope and status

This delivery upgrades the supplied IEC service-package snapshot with a bounded institutional HTTPS JSON acquisition adapter family inside the existing IEC dispatch/orchestration lifecycle. It is **not** a fifth acquisition engine and does not create an IEC-owned evidence registry, metric store, UCS taxonomy, or verifier.

The supplied repository material did not include the complete live application package, actual RawEvidence implementation, canonical source-metric persistence, all UEA/Registry contracts, UCS requirement resolver, Claim Builder endpoint, or TVS entry point. Accordingly, this package adds explicit injection contracts for those owners rather than fabricating a new canonical store or inventing the 12 claim requirements.

## Gap classification

### A. Present in the supplied baseline

- Institutional profiles, topology/source nodes and relationships.
- Workspace-scoped authorization grant model and routes.
- Institutional HTTPS connection declaration, health test and capability discovery.
- UEC request/result, route-planning, authorization, orchestration and coverage foundations.
- Existing raw-evidence UEA/Registry registration bridge.
- Indicative 12-pillar/evidence-family crosswalk and frontend claim-mapping/index types.

### B. Incomplete and upgraded in this package

- Dispatch previously represented only one of the four existing engine families; institutional sources had no separately named adapter dispatch family.
- Institutional PSC capability discovery wrote no acquisition-engine bindings and had no explicit dispatch adapter reference.
- Institutional HTTPS integration validated health/capabilities but lacked a bounded evidence-acquisition request/result transport.
- SourceMetric data could flow in the in-memory acquisition result without a separately typed durable-registration receipt.
- Route and coverage results did not consistently carry registered source-metric references.
- Raw-only claim requirements could request optional metric keys; the route planner now requests metric keys only when the requirement policy permits source metrics.
- The orchestration/registration boundary now rejects false `REGISTERED` outcomes where required raw evidence or source metrics lack durable references.

### C. Explicitly still blocked pending canonical application files

1. **RawEvidence translator:** `InstitutionalSourceAcquisitionHandler` requires an injected `raw_evidence_adapter` that produces the actual TTL RawEvidence type and preserves native payload, native ID/type, source schema, connection, PSC and workspace. This was not guessed because the actual RawEvidence class/adapter source was not supplied.
2. **Canonical source-metric store:** `UEARegistryRegistrationPort` requires an injected `source_metric_registry.register_source_metrics(request=, route=, metrics=, registered_evidence_lineage=)` implementation. It must write through the existing canonical Registry/metric owner and confirm workspace-scoped durable readback. An in-memory ID or insert acknowledgement is not sufficient.
3. **Live composition:** the application’s service factory/dependency graph must bind the current institutional connection repository resolver, RawEvidence translator and metric registry. This cannot be safely changed from the supplied IEC ZIP alone.
4. **Acquisition API route:** public acquisition remains disabled. Add/wire an authenticated claim-scoped endpoint only after the live service binding and requirements resolution are connected, then apply the separate capability-discovery patch in `IEC_ROUTE_DISCOVERY_PATCH.md`.
5. **Claim requirements and evidence mapping:** frontend `IECClaimTypeMapping` / `IECRegisteredEvidenceClaimIndex` types are not proof of backend persistence. Before mapping is enabled, connect to the authoritative UCS claim definitions and versioned requirement profiles, then extend the existing Registry metadata/index path if required. No parallel taxonomy or IEC-owned sufficiency decision should be added.
6. **Claim Builder/TVS integration:** canonical mapping must make eligible evidence discoverable; Claim Operations/UCS keeps requirements ownership and TVS stays the sole verification authority.
7. **Cursor persistence:** first-page responses with `next_cursor` are marked partial, and the payload explicitly reports `source_cursor_persisted=false`. Durable bounded page/cursor storage and replay are not implemented in this slice.
8. **Transport limits:** this adapter supports HTTPS JSON on port 443 with deployment host allowlisting. FIX, webhooks, private-network direct access, database replicas, secure file transfer and edge agents must not be advertised as supported until separately implemented and tested.
9. **Live proof:** no current local repository test output was available for the full app. The included selected package tests verify contracts/routing/coverage/dispatch only; they do not prove a live institutional API, RawEvidence conversion, canonical metric-store implementation, public route, or end-to-end Registry persistence.

## Implemented design

- `AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER` separates institutional adapters from the four engine names without defining another engine.
- Institutional capability profiles must specify `adapter_ref`; route planning binds the selected connection ID and sets `engine_name=None`.
- Adapter identity is explicitly `institutional-https-json-v1`.
- Acquisition is claim/requirement scoped and rechecks workspace/profile/PSC/connection/grant/health/fields/record-types/metric-keys/time scope.
- HTTPS transport uses bounded request/response sizes, timeouts, no redirects, no ambient proxy inheritance, configured host allowlisting, schema and request-ID checks, duplicate source-identity checks, finite JSON checks, and rejects unexpected field/metric returns.
- Raw observations and source-produced metrics remain distinct typed values. Native input refs are not mislabeled as canonical evidence refs.
- The registration port routes raw observations through the supplied canonical UEA/Registry bridge and source metrics through an injected canonical metric-store contract.
- Source-metric references require a durable workspace-scoped readback receipt. Registration outcome cannot be `REGISTERED` merely because transport succeeded or only one required evidence class was registered.
- Coverage/result contracts carry metric registration refs separately from raw-evidence refs.
- Capability projection normalizes the current institutional capability evidence-basis value and projects explicit institutional dispatch metadata without fabricating one of the four engines.

## Current test evidence

The selected offline package suite is intended to cover:
- base contract tests,
- route/capability tests,
- acquisition coverage tests,
- institutional dispatch and registration receipt tests,
- bounded institutional HTTPS acquisition-response validation tests.

Those tests are not a replacement for tests that import the full `app` package, database ORM and actual UEA/Registry implementations.

## Pagination checkpoint foundation (Wave 03)

The checkpoint ORM table, Alembic revision, encrypted-cursor protector and workspace/source/grant/request/window-scoped repository are now implemented as persistence primitives. The repository rejects cursor cycles, expired leases, out-of-order page commits, source-snapshot changes and configured page/record/metric/byte/duration/retry limit overruns. Cursor values are never stored in plaintext. `TTL_IEC_CURSOR_ENCRYPTION_KEY` must be supplied by the deployment secret manager and must remain stable across workers and restarts.

**Integration status: NOT YET WIRED TO ACQUISITION.** `InstitutionalSourceAcquisitionHandler` still performs one source page per call and reports `source_cursor_persisted=false`. The next implementation slice must connect checkpoint resume to the institutional handler/orchestrator and commit each page checkpoint only after the required canonical Registry registration/readback succeeds. Do not treat this foundation alone as durable pagination acceptance and do not run staging to validate it.
