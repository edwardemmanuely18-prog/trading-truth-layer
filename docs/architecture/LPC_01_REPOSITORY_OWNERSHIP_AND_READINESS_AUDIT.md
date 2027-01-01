# LPC-01 Repository Ownership and Readiness Audit

- Status: **Audit findings recorded; remediation not yet applied**
- Review date: 2026-12-31
- Base reviewed: `main` at `2aaa54c3ba6c7ea1aa96792c785b4c28531660a1`
- Scope: Current ownership, runtime composition, frontend routing, enrollment catalogue and entitlement gates for the three evidence acquisition engines
- Change class: Documentation only
- Production impact: None

## 1. Executive conclusion

The repository already has separate Desktop, Gateway and Financial runtime/composition paths. TTL does **not** need to collapse these engines into one runtime to introduce the Local Provider Connector.

The LPC should be a local execution, discovery, security and transport layer that calls the existing engine-owned provider lifecycle. The canonical Provider Connections service and persisted provider connection remain the workspace configuration authority; the engine adapter remains the provider I/O and evidence contract authority; UEA and PSC remain the canonical evidence and provenance authorities.

However, current provider catalogues, frontend ownership routing, Provider Enrollment V2 and Entitlements V2 are not yet aligned with the agreed 15-provider target. These are blockers to enabling the target providers, not reasons to rebuild the existing engines.

**Do not solve these inconsistencies by changing labels or adding providers to a UI catalogue.** The relevant backend route, canonical engine, validated adapter mapping, commercial entitlement, persistence identifier and provider acceptance must agree.

## 2. Current-state findings

### Finding 1 — The canonical provider catalogues do not match the target ownership

Source: [desktop_provider_catalogue.py](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/main/backend/app/services/evidence_acquisition/desktop_provider_catalogue.py)

The current source declares:

| Current catalogue | Current entries |
|---|---|
| Desktop Trading | MT4, MT5, cTrader, MotiveWave, MultiCharts, NinjaTrader, Quantower, Sierra Chart, TradeStation, Trading Technologies |
| Gateway | Interactive Brokers, Binance, TradeStation, Bybit, Kraken |
| Financial | Bank |

The agreed target provider sets for this workstream are:

| Canonical engine | Target providers |
|---|---|
| Desktop Trading Engine | MT4, MT5, cTrader, NinjaTrader |
| Gateway Engine | IBKR, Match-Trader, DXtrade, Rithmic, CQG, Trading Technologies |
| Financial Engine | Addepar, FundCount, SimCorp One, SS&C Geneva, Bloomberg AIM |

Consequences:
- Trading Technologies is currently included in the Desktop catalogue but must become Gateway-owned for new canonical connections.
- TradeStation is present in both current Desktop and Gateway catalogues. It is not part of this 15-provider target and must be treated as an existing compatibility case, not copied into the new packs.
- The current Gateway catalogue does not include Match-Trader, DXtrade, Rithmic or CQG.
- The current Financial catalogue does not include any of the five planned Financial providers.
- The current Desktop catalogue includes providers outside the four-provider target (MotiveWave, MultiCharts, Quantower, Sierra Chart and TradeStation). Do not remove these existing identities as part of LPC work without a separate product/connection compatibility decision.

### Finding 2 — Entitlements currently prevent the planned Gateway and Financial scope

Source: [acquisition_entitlement.py](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/main/backend/app/api/acquisition_entitlement.py)

Current rules:
- `GATEWAY_PROVIDER_ALLOWLIST` contains only `ibkr`, `binance` and `kraken`.
- Gateway provider codes outside that set are explicitly denied.
- `ensure_acquisition_engine_entitlement` explicitly denies Financial Engine acquisition as reserved.
- `ensure_acquisition_adapter_access` also denies Financial Engine acquisition, even if a future adapter or entitlement value is present.
- `available_acquisition_providers` omits Financial from its operational engine scan.

This means:
- Match-Trader, DXtrade, Rithmic, CQG and TT cannot become operational under the current Gateway provider allowlist.
- Addepar, FundCount, SimCorp One, SS&C Geneva and Bloomberg AIM cannot become operational under the current Financial entitlement gate.
- The LPC itself cannot override these denials and must not be used as an alternate authorization path.

**Required remediation:** a separate, reviewed change must update the engine/provider entitlement contracts, commercial scope, exact adapter mappings and validation rows together. This must not be bundled into the LPC runtime foundation.

### Finding 3 — Provider Enrollment V2 is currently Desktop-scoped

Sources:
- [enrollment_v2.py](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/main/backend/app/services/provider_connections/enrollment_v2.py)
- [provider_connections.py](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/main/backend/app/api/routes/provider_connections.py)

The current `PROVIDER_ENROLLMENT_CATALOG` contains:
- cTrader as `available` with OAuth and no required local connector.
- MT4 and MT5 as connector-implementation-pending.
- NinjaTrader and other current Desktop discovery providers as connector-pending or otherwise not operationally available.
- IBKR labelled **Interactive Brokers Desktop**, connector-pending.
- Trading Technologies as connector-required and runtime-unavailable.

The enrollment routes currently:
- Require the Desktop Engine manage capability.
- Call `ensure_acquisition_engine_entitlement` using `engine_key="desktop_trading"`.
- Return the Desktop enrollment catalogue through the Desktop route.

This is not a cross-engine provider-pack catalogue.

Important qualification: the MT4/MT5 pending values in Provider Enrollment V2 describe that separate connector-enrollment workflow. They do not, by themselves, negate the existing MT4/MT5 direct bridge/provider workflows that have been implemented and validated. TTL must keep these capability and workflow states distinct.

**Required remediation:** design an engine-aware enrollment/connector catalogue and route policy, or a separately governed connector-enrollment API that binds the selected provider to its canonical engine. Do not reuse the Desktop-only endpoint for IBKR Gateway or Financial providers.

### Finding 4 — Frontend provider routing can classify unknown providers as Desktop

Source: [forms/registry.ts](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/main/frontend/src/components/provider-connections/forms/registry.ts)

Current behavior:
- `Trading Technologies` and `TT` appear in `DESKTOP_PROVIDERS`.
- The Gateway set contains IBKR names and generic protocol labels (FIX, REST, WebSocket, gRPC and OpenAPI), but not the agreed Gateway provider names Match-Trader, DXtrade, Rithmic or CQG.
- `getProviderEngine()` falls back to `desktop_engine` for an unknown provider.
- The type model supports `financial`, but the implicit provider-name resolver has no Financial provider set.
- The Financial form branch is generic and states that no provider-specific Financial form is registered.

Risk:
- If a new provider is resolved by name only, an unknown Gateway or Financial provider may be treated as Desktop by the fallback.
- A caller that explicitly supplies the engine can avoid the fallback, but the current implicit resolver is not a safe canonical ownership authority.

**Required remediation:** provider-to-engine resolution must come from an authoritative engine-aware catalogue/API or a mandatory explicit engine. Unknown provider identities should fail closed rather than default to Desktop. Add regression tests for all canonical names, aliases, legacy names and unknown names before changing the frontend.

### Finding 5 — Financial runtime composition currently supports SWIFT, not the five planned providers

Source: [provider_connections/service.py](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/main/backend/app/services/provider_connections/service.py)

The Financial Engine has a separate connection-scoped runtime builder and Financial-to-UEA evidence path. That is a useful foundation and should be retained.

However:
- `_build_financial_provider()` currently accepts only `swift` and `swift api`.
- It constructs a `SwiftAdapter` with a `ProviderConnectionFinancialConnector`.
- Provider Connections engine overview currently reports one Financial provider.
- `desktop_provider_catalogue.py` currently names `Bank` as the sole Financial provider identity.
- Financial engine authorization remains reserved as described in Finding 2.

Thus the Financial Engine has a runtime composition pattern, but this audit did not establish any of the five planned institution-platform adapters as implemented.

**Required remediation:** perform a vendor/product-version interface discovery for each planned Financial provider, then add provider-specific Financial adapters that feed the existing Financial canonical batch and UEA/PSC flow. A local relay is conditional on customer network topology, not a prerequisite for all five providers.

### Finding 6 — Provider Connections already has distinct engine composition paths

Source: [provider_connections/service.py](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/main/backend/app/services/provider_connections/service.py)

Current architecture observed:
- Desktop provider composition uses the Desktop adapter, translator and `DesktopConnector`.
- Gateway provider composition uses Gateway adapters/connectors and the Gateway RawEvidence-to-UEA path.
- Financial composition uses a separate Financial provider builder and Financial RawEvidence-to-UEA path.
- Gateway and Financial verification are distinct from evidence synchronization.
- The canonical Provider Connection is restored from persistence and runtime composition is based on its persisted engine.

This is the foundation LPC should integrate with. Do not route Gateway or Financial provider evidence through the Desktop adapter, and do not move provider normalization or verification into the local connector.

### Finding 7 — Persisted engine and provider identifiers are compatibility-sensitive

Sources:
- [provider_connection.py](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/main/backend/app/models/provider_connection.py)
- [provider_connections/models.py](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/main/backend/app/services/provider_connections/models.py)

The persisted `provider_connections` model stores `provider` and `engine` as string columns. The service/domain model also represents them as strings rather than a strict canonical engine enum.

The runtime and API contain legacy values/aliases including:
- `desktop_trading` and `desktop_trading_engine`
- `gateway` and `gateway_trading_engine`
- `financial` and `financial_engine`
- multiple IBKR display and provider-key spellings.

The implementation has explicit compatibility paths for older provider records.

**Required remediation:** establish canonical immutable provider IDs, canonical engine IDs and an explicit alias/compatibility map. Before changing an existing provider's owner, audit persisted rows, enrollment rows, active connections, credentials, bridge configuration, API clients, source-context bindings, entitlement mappings, reports and test fixtures. Use a staged compatibility migration; do not bulk-rewrite provider/engine strings as part of LPC-01.

## 3. Target ownership reconciliation

| Provider | Current repository observation | Target canonical owner | Immediate action |
|---|---|---|---|
| MT4 | Desktop adapter/bridge and existing direct workflow; enrollment V2 still has separate connector-pending status | Desktop | Preserve existing acquisition; reconcile V2 status and connector lifecycle separately |
| MT5 | Desktop adapter/bridge and consent-gated Agent discovery | Desktop | Preserve outbound EA flow; keep local discovery consent and account selection distinct |
| cTrader | Desktop Open API/OAuth; enrollment V2 available | Desktop | Keep cloud-first; local connector optional |
| NinjaTrader | Desktop adapter/bridge and Agent AddOn readiness support | Desktop | Complete AddOn live acceptance within Desktop |
| IBKR | Canonical Gateway adapter/paired bridge plus legacy Desktop adapter references; V2 label says Desktop | Gateway | Gateway canonical; audit and deprecate legacy Desktop routing without breaking records |
| Match-Trader | No provider-specific canonical adapter demonstrated in inspected Gateway catalogue | Gateway | Vendor/API discovery; current Gateway entitlement blocks enablement |
| DXtrade | No provider-specific canonical adapter demonstrated in inspected Gateway catalogue | Gateway | Vendor/API discovery; current Gateway entitlement blocks enablement |
| Rithmic | No provider-specific canonical adapter demonstrated in inspected Gateway catalogue | Gateway | Confirm API family, platform, conformance and SDK licence |
| CQG | No provider-specific canonical adapter demonstrated in inspected Gateway catalogue | Gateway | Confirm WebAPI vs Client API and customer entitlement |
| Trading Technologies | Desktop adapter/catalogue and enrollment references | Gateway | Set Gateway as canonical target; preserve old connections and reconcile all Desktop references |
| Addepar | No provider-specific Financial adapter demonstrated in inspected adapter catalogue | Financial | Confirm API scopes, access and data contract |
| FundCount | No provider-specific Financial adapter demonstrated in inspected adapter catalogue | Financial | Confirm deployment, approved API/report/file route |
| SimCorp One | No provider-specific Financial adapter demonstrated in inspected adapter catalogue | Financial | Confirm customer modules and approved API/data service |
| SS&C Geneva | No provider-specific Financial adapter demonstrated in inspected adapter catalogue | Financial | Obtain product/version-specific integration contract before design commitment |
| Bloomberg AIM | No provider-specific Financial adapter demonstrated in inspected adapter catalogue | Financial | Confirm Bloomberg entitlements, data rights and approved interface |

"Not demonstrated" means not established by this static source review; it is not a claim that no private, external or uninspected integration exists.

## 4. LPC integration implications

### The LPC must not become a second Provider Connections service

The current Provider Connections application service already owns workspace-scoped persisted connections, runtime reconstruction, credential resolution, capacity/lifecycle handling and separate engine-specific verification/synchronization paths.

The LPC should:
- Enrol a local device or institutional gateway.
- Bind that connector identity to an explicitly approved workspace.
- Advertise installed, signed provider packs and capability/version metadata.
- Maintain local process/endpoint readiness.
- Receive typed, allowlisted acquisition tasks only for a provider connection already authorized in TTL.
- Return a correlated, bounded result to the owning engine adapter or acquisition service.

The LPC must not create an alternate canonical provider record, assign an account without selection, store a second provider credential source or independently mark a provider connection verified.

### The engine owns provider meaning

- Desktop pack jobs must terminate at the canonical Desktop adapter/bridge contract.
- Gateway pack jobs must terminate at the canonical Gateway adapter/connector contract.
- Financial pack jobs must terminate at the Financial provider contract and canonical Financial batch.
- UEA/PSC continue canonical registration, scope, source context, integrity, binding and provenance.

### Engine-aware policy must precede provider expansion

Before enabling new provider connections, the platform needs:
1. One canonical provider/engine identity catalogue shared or generated across backend and frontend.
2. Engine-specific enrollment and connector capability policy.
3. Engine-specific entitlement and commercial provider scope.
4. Exact validated adapter mapping and source-attested adapter identity.
5. Provider-specific connection verification and account selection.
6. Provider-specific acceptance and maturity state.
7. Backwards-compatible treatment of existing provider/engine strings.

## 5. Recommended remediation order

| Sequence | Work item | Reason |
|---|---|---|
| 1 | Freeze canonical provider IDs and engine ownership in a shared provider catalogue contract | Prevents new alias/ownership drift |
| 2 | Audit and map every legacy IBKR and TT Desktop reference | Prevents existing connection breakage |
| 3 | Replace frontend unknown-provider-to-Desktop fallback with explicit engine-aware resolution | Prevents silent engine misclassification |
| 4 | Design engine-aware Provider Enrollment/Connector Enrollment routes and policies | Current enrollment API is Desktop-scoped |
| 5 | Update Gateway allowlist/commercial entitlement only after adapter scope and contracts are approved | Current allowlist denies four planned Gateway additions and TT |
| 6 | Define Financial operational validation and entitlement-release criteria | Financial is deliberately reserved today |
| 7 | Implement shared LPC core and provider pack contracts without replacing engine adapters | Establishes reusable local execution |
| 8 | Integrate IBKR Gateway pack first; then Desktop/NinjaTrader and Financial/private relay providers according to acceptance readiness | Delivers incrementally and minimizes risk |

## 6. Out-of-scope for LPC-01

No changes in this audit:
- Move or delete an adapter or provider registration.
- Change a provider/engine value on an existing Provider Connection.
- Change the Gateway allowlist or Financial reserved entitlement.
- Enable Provider Enrollment V2 for Gateway or Financial.
- Change the existing MT4, MT5 or cTrader acquisition implementation.
- Change database schema, RLS, grants, credentials or production configuration.
- Publish, sign or distribute a local connector.
- Deploy application code or run a production database migration.

## 7. Audit completion criteria

LPC-01's repository audit is complete when:
- Target ownership and observed current ownership are documented.
- Provider/engine entitlement and enrollment blockers are explicit.
- Existing runtime ownership and reuse boundaries are clear.
- Legacy identifier and migration risks are recorded.
- The next code change can be made as a narrowly scoped, independently tested PR.

This audit is a static repository review of the referenced source on the base commit. It is not a runtime test, vendor certification, licence determination or approval to enable providers.
