# LPC-02A — Canonical Provider Identity and Engine Ownership Contract

- Status: **Implemented on feature branch; draft review required**
- Date: 2026-12-31
- Parent architecture: LPC-ADR-001
- Scope: Canonical provider identifiers, engine ownership, alias resolution and compatibility mapping
- Change class: Shared contract, backend/frontend resolver integration and regression tests
- Production impact: None

## 1. Decision

TTL now has a single versioned JSON identity catalogue at:

`shared/contracts/provider_identity_catalogue.json`

Contract identity:
- Contract ID: `ttl.provider-identity`
- Contract version: `1.0.0`
- Schema version: `1`

The contract is consumed by:
- Backend resolver: `backend/app/services/evidence_acquisition/provider_identity.py`
- Frontend resolver: `frontend/src/lib/providerIdentity.ts`

Provider identity is deliberately separate from adapter availability, provider authorization, commercial entitlement, connection readiness, evidence acquisition and evidence verification.

The contract defines identity and intended ownership only. An entry marked `target: true` is part of the planned canonical provider scope; it is **not** evidence that the adapter is implemented, vendor access is approved, entitlement is granted, or the provider is operational.

## 2. Canonical engine identifiers

| Canonical engine ID | Existing UI/form key | Legacy engine aliases |
|---|---|---|
| `desktop_trading` | `desktop_engine` | desktop, desktop trading, desktop trading engine, desktop_trading_engine |
| `gateway` | `gateway` | gateway engine, gateway_engine, gateway_trading_engine |
| `financial` | `financial` | financial engine, financial_engine, financial_infrastructure_engine |

Persisted legacy values remain readable. New API/contract work should emit canonical IDs and use an explicit alias/compatibility mapping when reading historical rows.

Reporting and IEC engine aliases remain in the existing entitlement layer. They are outside this three-engine identity catalogue and continue to use their existing mappings.

## 3. Canonical target provider IDs

### Desktop Trading Engine

| Canonical ID | Display name | Target maturity |
|---|---|---|
| `mt4` | MetaTrader 4 | Existing validated integration |
| `mt5` | MetaTrader 5 | Existing validated integration |
| `ctrader` | cTrader | Existing validated integration; cloud-first |
| `ninjatrader` | NinjaTrader | Planned |

### Gateway Engine

| Canonical ID | Display name | Target maturity |
|---|---|---|
| `ibkr` | Interactive Brokers | In progress |
| `match_trader` | Match-Trader | Planned |
| `dxtrade` | DXtrade | Planned |
| `rithmic` | Rithmic | Planned |
| `cqg` | CQG | Planned |
| `trading_technologies` | Trading Technologies | Planned |

### Financial Engine

| Canonical ID | Display name | Target maturity |
|---|---|---|
| `addepar` | Addepar | Planned |
| `fundcount` | FundCount | Planned |
| `simcorp_one` | SimCorp One | Planned |
| `ss_c_geneva` | SS&C Geneva | Planned |
| `bloomberg_aim` | Bloomberg AIM | Planned |

The exact target sets are protected by backend and frontend regression tests.

## 4. Legacy identity and compatibility rules

A provider display name is not always a globally unique identifier. Historical provider rows can share display labels across engines.

The shared contract therefore supports engine-aware resolution and an optional `legacy_provider_code`. This lets the resolver express canonical ownership while retaining the provider code currently used by existing adapters and persistence.

| Historical/provider label | Persisted engine context | Resolved identity | Compatibility provider code |
|---|---|---|---|
| Interactive Brokers / IBKR / TWS | Gateway | `ibkr` | `ibkr` |
| Interactive Brokers Desktop / IBKR Desktop | Desktop Trading | `ibkr_desktop_legacy` | `ibkr` |
| Interactive Brokers Desktop / IBKR Desktop | Gateway | `ibkr` | `ibkr` |
| Trading Technologies / TT | Gateway | `trading_technologies` | `trading_technologies` |
| Trading Technologies / TT | Desktop Trading | `trading_technologies_desktop_legacy` | `trading_technologies` |
| TradeStation | Desktop Trading | `tradestation_desktop` | `tradestation` |
| TradeStation | Gateway | `tradestation_gateway` | `tradestation` |

If an alias maps to multiple provider identities and no engine hint is supplied, resolution raises an explicit ambiguity error. Existing provider connections must supply their persisted engine during normalization. New creation flows must supply an engine selected from the authoritative provider contract.

**Do not rewrite historical provider/engine columns in this change.** The compatibility code is a bridge for staged migration and existing adapter lookup, not a bulk database migration.

## 5. Providers versus transport profiles

FIX, REST, WebSocket, gRPC and OpenAPI are represented as `transports`, not provider identities.

This preserves the distinction between:
- the organization/provider whose evidence is being acquired; and
- the transport mechanism through which the evidence is obtained.

The resolver returns a typed `TransportIdentity` for these profiles. Backend `normalize_provider_code()` does not return a transport as a canonical provider ID; it retains the existing legacy transport code only where a Gateway engine caller explicitly requires that compatibility behavior.

Future engine/provider forms should store the provider identity and transport/profile as separate fields.

## 6. Resolution contract

Both backend and frontend implement the same rules:

1. Normalize Unicode-independent display/key punctuation and whitespace into a comparison key.
2. Resolve a supplied engine hint to a canonical engine ID.
3. Filter provider aliases by that engine when supplied.
4. Return one canonical provider identity if exactly one candidate remains.
5. Raise an ambiguity error when multiple provider identities remain.
6. Resolve transport profiles separately from providers.
7. Return unresolved for unknown identity.
8. Never default an unknown provider to Desktop.
9. Do not infer provider operational maturity from identity resolution.

The backend entitlement normalizer now accepts engine context:

`normalize_provider_code(value, engine_key=...)`

Connection read projections and adapter-entitlement comparisons pass the persisted engine. The legacy fallback remains for historical identifiers and generic transport keys not yet represented as a product provider.

The frontend provider form resolver uses the same JSON catalogue. Explicit engine mismatches and unknown provider names fail closed. Existing form callers restoring legacy providers must pass the persisted engine as context.

## 7. Runtime catalogue compatibility

The existing backend `desktop_provider_catalogue.py` remains in place for this phase.

It continues to represent the existing runtime-registration/read-projection surface and contains provider identities outside the new 15-provider target (for example MotiveWave, MultiCharts, Quantower, Sierra Chart, Binance, Bybit, Kraken, SWIFT and generic Bank).

Its docstring now explicitly distinguishes it from the canonical identity contract.

This is intentional:
- Identity ownership belongs to the shared contract.
- Runtime registration and adapter support remain governed by their existing engine registries.
- Commercial provider scope remains governed by Entitlements V2.
- Provider connection creation remains governed by Provider Connections.
- A provider is not operational merely because it appears in the shared identity contract.

The legacy runtime catalogues and forms will be reconciled in subsequent engine-specific implementation PRs after their persisted identifiers and callers are mapped.

## 8. Backend integration

Implemented:
- Canonical engine normalization in the acquisition entitlement boundary, while retaining Reporting/IEC aliases.
- Engine-aware provider normalization for provider comparisons and entitlement checks.
- Persisted engine context in Provider Connections read projections.
- Canonical resolver supports legacy provider code output for safe, staged compatibility.

Unchanged:
- Gateway provider allowlist.
- Financial reserved-engine restriction.
- Validated adapter SQL/source attestation requirements.
- Plan/engine/adapter entitlement checks.
- Provider Enrollment V2's Desktop-only route policy.
- Provider verification and evidence acquisition behavior.
- Existing Provider Connection database rows and migrations.

Accordingly, LPC-02A does not enable Match-Trader, DXtrade, Rithmic, CQG, TT or any Financial provider.

## 9. Frontend integration

Implemented:
- Shared TypeScript resolver backed by the common JSON catalogue.
- Engine-aware form resolution.
- Cross-engine alias ambiguity and unknown-provider errors.
- Existing UI engine key `desktop_engine` mapped to canonical `desktop_trading`.
- Regression coverage for exact target provider sets, aliases, legacy ownership, transport profiles and fail-closed behavior.

The new forms for the five planned Financial providers and the four not-yet-wired Gateway providers are not introduced here.

## 10. Regression and validation gate

Backend test:
`backend/tests/test_provider_identity_contract.py`

Frontend test:
`frontend/tests/providerIdentity.regression.ts`

Frontend command:
`npm run test:provider-identity`

The Provider Connections GitHub Actions workflow is updated to include the shared JSON contract, backend/frontend resolvers, identity regression tests, entitlement integration and form resolver paths for both push and pull-request triggers.

Acceptance checks:
- Exact Desktop/Gateway/Financial target provider sets.
- Alias normalization and legacy engine aliases.
- IBKR canonical Gateway and legacy Desktop contextual mapping.
- TT canonical Gateway and legacy Desktop contextual mapping.
- TradeStation Desktop/Gateway contextual mapping.
- Ambiguous alias rejection without engine context.
- Unknown provider rejection rather than Desktop fallback.
- FIX/REST/WebSocket/gRPC/OpenAPI classified as transports.
- Provider entitlement normalization uses the persisted engine.
- Existing commercial allowlists and Financial reservation remain unchanged.

Application CI must report results before this change is treated as accepted. A source-level review or successful documentation preview is not a substitute for the backend and frontend regression runs.

## 11. Deployment/packaging note

The shared JSON catalogue is outside the `backend` and `frontend` application subdirectories. Current full monorepo checkout and frontend build configuration must include the root `shared/contracts` directory.

Before using a backend-only deployment artifact or a separately packaged frontend, verify that the same contract file is included. A missing or unreadable contract is a startup/build failure; do not silently fall back to a second independent copy.

### 11.1 Application build boundaries

The canonical JSON remains at `shared/contracts/provider_identity_catalogue.json`. Backend deployments may use `backend/` as their application/build root, and Next.js/Turbopack uses `frontend/` as its root. Neither application should depend on traversing outside its package at runtime.

The canonical root contract is generated byte-for-byte into two package-local mirrors:
- `backend/app/services/evidence_acquisition/provider_identity_catalogue.json`
- `frontend/src/generated/provider_identity_catalogue.json`

The mirrors are never edited manually:
- From the repository root, run `node scripts/sync-provider-identity-contract.mjs`.
- From either application root, the frontend scripts `npm run sync:provider-identity-contract` and `npm run verify:provider-identity-contract` provide the corresponding generation and parity check.
- CI verifies both package-local copies against the canonical root JSON.
- Backend runtime loads the file beside its resolver module; frontend bundles the generated file inside `frontend/src`.

The generated files are build inputs, not separate sources of truth. A missing or stale mirror fails CI rather than silently using divergent provider mappings.

## 12. Explicit non-goals

This PR does not:
- Move or delete the legacy Desktop IBKR or Trading Technologies adapters.
- Re-register Gateway or Financial adapters.
- Remove old provider IDs or rewrite Provider Connection records.
- Expand Gateway entitlements or unreserve Financial Engine.
- Change provider enrollment route capabilities.
- Change provider credentials, account selection, RLS or grants.
- Change MT4, MT5 or cTrader evidence acquisition behavior.
- Implement LPC runtime, packaging, Windows/macOS signing or customer distribution.
- Enable provider connections or deploy to production.

## 13. Exit criteria and next work

LPC-02A is ready for acceptance when the PR review confirms:
- One authoritative shared provider identity catalogue is the source for backend and frontend identity resolution.
- Every target provider has one canonical ID and engine.
- Historical aliases are contextual and non-destructive.
- Unknown and ambiguous identities fail closed.
- The backend and frontend regression suites pass.
- Existing entitlement and engine readiness gates are preserved.

Next: LPC-02B — audit every runtime registration, API payload, UI caller, provider connection row and adapter mapping against this contract. Produce a migration/compatibility plan first; only then update registries and frontend catalogues in a separate reviewed change.
