# Domain 04 — Market Environment: Working Source

**Internal review record — not part of the public guidebook.**  
**Source audit snapshot:** main at 436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3.  
**Prepared:** 21 December 2026  
**Scope:** Market Environment workspace pages, data catalogue ownership, connectors and provider readiness, acquisition queue/worker, temporal metadata, deterministic analytics, dimension-state materialization, claim-context relevance and scope, access controls, licensing and audit.  
**Publication note:** Only the content between the customer guidebook markers is intended for the public reader. Findings, source references and acceptance notes below are internal.

> **Internal audit qualification.** This is a source-code and regression-contract review of the repository snapshot. It is not a live audit of the production provider credentials, source contracts, database catalogue contents, active schedules or the current availability of each data series. The customer guidebook describes the implemented capability and its enforced boundaries; it does not certify live provider reachability or data coverage.

<!-- CUSTOMER_GUIDEBOOK_START -->

# Domain 04 — Market Environment

Market Environment provides governed macroeconomic and market data context for Trading Truth Layer. It organizes source authorities, provider connections, datasets, series, observations and releases, and provides controlled acquisition, deterministic analytics, dimension-state snapshots and point-in-time context for institutional claims.

The domain helps users understand what market information is available, where it came from, when the source published or revised it, how TTL collected it, and which transformations or contextual selections were applied. It also preserves the limitations of the available data so that a missing publication timestamp, incomplete series or stale snapshot is not mistaken for a verified market fact.

Market Environment is a data and context domain. It is not a trading signal service, a forecasting engine, a market-regime classifier or a capital-allocation decision-maker.

## 1. What the domain owns

Market Environment is responsible for the market-data lifecycle after a provider or source has been registered for use:

- preserving source authority, producer attribution, access and reuse terms;
- registering provider connectors and their configuration or licensing posture;
- maintaining dataset and canonical series definitions;
- collecting source observations through controlled acquisition runs;
- preserving observation periods, revisions, provider release timestamps and vintages when supplied;
- recording source-release metadata separately from TTL ingestion time;
- running approved deterministic calculations against eligible observations;
- materializing dimension-state coverage snapshots; and
- resolving and preserving market context for a specific canonical claim and version.

The domain does not own the original publication of market data, the external provider's release calendar, or the provider's corrections. It cannot make a source disclose metadata that the provider does not supply.

Market Environment does not replace Evidence Acquisition, Evidence Registry, Claim Operations, TVS or Trust Intelligence. Its source and analytical outputs can inform a claim, but Claim Operations defines the canonical claim question and scope, and the responsible verification systems decide how evidence is assessed. Market context by itself does not establish that a claim is true, false, suitable or investment-worthy.

## 2. Where to work

The Market Environment workspace provides an overview and eleven operating modules:

| Page | What it is for |
|---|---|
| **Overview** | Review the source-governed operating picture, provider readiness, available dimensions, observation currency and workspace acquisition activity. |
| **Sources** | Inspect the authority and source registry, including the named source, authority class, producer attribution, provider endpoint, documentation and reuse terms. |
| **Connectors** | Review provider adapter registration, enabled state, credential configuration references, licensing posture and recorded acquisition health. |
| **Datasets** | Discover provider-specific collection units, their source lineage, expected frequency, status and configured collection characteristics. |
| **Series** | Inspect canonical series definitions, provider identifiers, dimension mapping, frequency, native unit, currency and other interpretation metadata. |
| **Observations** | Query current canonical time-series records by dimension, series and observation period. Historical release and vintage details remain separate temporal evidence. |
| **Releases** | Inspect provider-supplied release identity, publication timestamps, reference-period coverage and source-vintage information. |
| **Analytics** | Run the registered deterministic indicator methods and inspect reproducible computation batches and persisted results. |
| **Dimension States** | Review coverage snapshots, dimension-level series counts, snapshot dates, methodology and scope lineage. |
| **Acquisition** | Create workspace-scoped provider collection requests, submit them to the worker, monitor outcomes and request eligible retries. |
| **Claim Context** | Materialize or retrieve the market-context snapshot associated with a canonical Claim Operations claim and version. |
| **Audit Events** | Review authorized workspace records of acquisition, analytics, connector-independent operations and state changes. |

Some modules are read-oriented while others expose governed operating actions. The action available to a user depends on workspace access, role, page entitlement, data access and, for certain analytical operations, the required operating mode.

## 3. Understand source authority and connectors

A source record identifies the provider or distribution route from which TTL may obtain data. It includes the source name and code, authority class, producer attribution where known, base endpoint, documentation, authentication model, licensing class and terms.

**Source authority and producer attribution are not interchangeable.** A distribution service may make an authoritative dataset available without being the original institution that produced the underlying statistic. Review both fields, along with the linked documentation and terms, before relying on a source.

The connector registry describes the adapter TTL uses to communicate with a provider. The current adapter catalogue includes sources such as FRED, U.S. Treasury, the Bureau of Labor Statistics, the Bureau of Economic Analysis, the Federal Reserve Bank of New York, the Office of Financial Research, the European Central Bank, the Bank for International Settlements and the U.S. Energy Information Administration. Certain licensed market-data feeds are subject to additional contractual entitlement and may not appear in the user-facing catalogue until that entitlement is confirmed.

Connector status should be interpreted carefully:

- **Registered** means a connector record exists.
- **Enabled** means it is configured as eligible for use by the platform.
- **Credentials configured** means the required secret references are present in the runtime environment; it does not prove that those credentials are valid.
- **Licensed** means the configured use has an accepted licensing posture; source terms and permitted use still apply.
- **Last successful acquisition** is recorded evidence that a collection completed successfully.
- **Not tested, not configured or recent failure** describe the available configuration and run history; they are not a live provider connectivity probe.

The overview does not make test requests to every provider. Its provider-readiness and current-observation summaries are platform-wide, while the acquisition-run history is limited to the selected workspace. Do not interpret every overview counter as a workspace-local count. It reports configuration and recorded operational evidence. A connector can be enabled while its endpoint is unavailable, its credentials are rejected or its latest acquisition has failed.

Credential values are not displayed in the Market Environment interface. Connector configuration changes and licensing administration may require platform-level authority. The connector page is not a general-purpose secret manager.

## 4. Understand datasets and series

A **dataset** is a provider-specific collection unit. It defines the collection boundary and links the provider source to the series that can be acquired. Dataset metadata may include a description, default frequency, timezone, revision policy, schedule configuration and provider-specific acquisition settings.

An enabled dataset is not proof that its series have been acquired or that observations exist for a requested date range.

A **series** is a canonical time-series definition within a dataset. It links TTL's series identity to the provider's own series key and a controlled market dimension. Its metadata can include:

- canonical series code and name;
- provider-specific series identifier;
- producing authority;
- market-dimension mapping;
- native unit and currency;
- daily, weekly, monthly, quarterly or other registered frequency;
- seasonal-adjustment convention;
- configured directional role, where applicable; and
- temporal publication or vintage capabilities.

Before comparing or combining series, check their frequency, unit, currency, seasonal adjustment, reference period and source identity. Two values that look numerically similar may describe different units, publication periods or statistical treatments.

The Series page supports search by name, canonical code, provider key, source authority and unit, with filters for dimension, provider, dataset, frequency and configured role. A missing or unconfigured field should remain unspecified; do not infer it from a provider name or a familiar ticker.

## 5. Request and monitor acquisition

Use the **Acquisition** page to request collection from an enabled dataset and its eligible series.

The general workflow is:

1. Choose the provider dataset.
2. Select the enabled series to collect.
3. Review the dataset and series guidance, including frequency, units, date-selection rules and any known endpoint limitations.
4. Enter the acquisition start and end dates where a bounded historical range is required.
5. Create the acquisition request.
6. Submit the pending request for execution.
7. Review the run status, received and persisted record counts, attempts and any provider diagnostic.

An acquisition request is persisted before provider collection begins. The dedicated worker performs the external provider call outside the interactive API request. A successful request submission therefore means the run was queued; it does not mean that the provider has returned observations.

Run history distinguishes pending, running, succeeded, failed and cancelled work. The record also reports received, inserted, revised and unchanged counts, the requested series and date range, and any available error information. These counts reconcile the provider response with the records TTL classified during persistence.

Failed runs can be retried while they remain within the configured attempt limit. Review the failure diagnostic, source terms, credentials, provider availability and requested period before retrying. A no-data response can be legitimate when the requested reference period has not yet been published or does not exist for that provider calendar; it should not automatically be treated as a broken connector.

Future acquisition periods are not accepted as historical collection windows. Select a period that the source could already have published, and respect its business-day, weekend, holiday and release schedule.

Some datasets may have configured scheduled acquisition. Scheduled work remains governed by the platform's configured schedule and worker controls; a scheduled dataset does not guarantee that a run will succeed.

## 6. Read observations, releases and revisions correctly

Market observations carry more than a numeric value. A canonical observation can preserve:

- the reference period to which the value applies;
- the raw provider value and normalized value, where available;
- unit and observation timestamp;
- source publication timestamp, when the provider supplies one;
- source-vintage date, when supported;
- linked release identity;
- revision number and current-record status; and
- TTL ingestion time.

Keep these dates distinct:

| Time field | What it tells you |
|---|---|
| **Observation period** | The date or period the statistic measures. It is not necessarily the date it became public. |
| **Source release or publication time** | When the provider says that the data or update was released, if the provider supplies that timestamp. |
| **Source vintage date** | The provider's dated version of the value, where vintage information is supported. |
| **Observed time** | A provider observation timestamp, where available. |
| **TTL ingestion time** | When TTL retrieved and persisted the record. It is not a substitute for provider publication time. |

The default Observations page focuses on current canonical records. The system also preserves revision and release context so that users can distinguish a current value from an earlier value or a subsequently revised publication.

The Releases page is the place to inspect provider release identity, release name, publication timestamp, reference-period start and end, and vintage date. Its date filters apply to provider-supplied publication metadata. TTL ingestion time is not substituted when source publication timing is unknown.

Provider adapters have different temporal capabilities. Some can return source vintages; some supply release timestamps only when present in the response; others provide observation dates without a verifiable release or vintage timestamp. The Series and acquisition guidance identifies the capability known to TTL, but the returned observation or linked release must still be checked. A registered capability is not proof that every returned record contains that metadata.

When point-in-time eligibility matters, do not assume that an observation was available on its reference date. Context and snapshot selection use demonstrable source-vintage or release-timestamp evidence where required. Records with unknown publication timing may be excluded from a point-in-time result rather than admitted on the basis of ingestion time.

## 7. Use deterministic analytics

The Analytics page offers only the methods currently registered and supported by the calculation service:

| Method | What it calculates |
|---|---|
| **Observed level** | Returns the eligible observation value without transformation. |
| **Absolute change** | Subtracts the preceding eligible observation from the target observation. |
| **Percentage change** | Calculates percentage change from the preceding eligible observation when the baseline is valid and positive. |
| **Year-over-year change** | Compares a target observation with an eligible earlier observation on or before its one-year calendar comparison date. |

The calculation workspace supports four scopes: **Latest**, **Single Period**, **Date Range** and **Full History**. The method's minimum input requirements apply. For example, a change calculation needs a prior eligible observation; a percentage change requires a positive baseline.

A computation batch preserves its selected series, indicator method, calculation scope, methodology version, execution-engine version, request identity and period-level outputs. Each persisted result retains its input-observation snapshot and reproducibility hash so that the output can be traced back to the records used.

Review skipped outputs and method explanations as well as successful results. An output may be unavailable because a series has too few eligible observations, a comparison period is missing, the requested scope is invalid or the source records do not meet the method's input conditions.

These are deterministic transformations of recorded observations. They are not forecasts, causal models, trade recommendations or proof that one market variable caused another. Recompute operations require the appropriate operating permissions and advanced analytics access.

## 8. Interpret dimension states and snapshots

The Market Environment dimension catalogue organizes observations into market-context areas. The current claim-context relevance policy uses twelve dimensions:

| Market-context dimension | General subject |
|---|---|
| Monetary policy | Central-bank policy settings and policy stance data. |
| Sovereign rates | Government yields and the sovereign-rate curve. |
| Real rates and inflation expectations | Inflation-adjusted rates and market-implied expectations. |
| Inflation and price pressure | Consumer and producer price measures and related inflation indicators. |
| Growth and activity | Output, production and broader economic activity. |
| Labor market | Employment, unemployment and labor-market conditions. |
| Credit and financial conditions | Credit availability, spreads and broader financing conditions. |
| Funding-market liquidity | Short-term funding, repo and liquidity conditions. |
| Volatility and risk appetite | Volatility measures and indicators associated with risk appetite. |
| FX conditions | Foreign-exchange rates and currency conditions. |
| Commodities and supply | Commodity prices and supply-related measures. |
| Systemic cross-market stress | Indicators used to review stress across more than one market area. |

These are market-context dimensions, not claim types, Trust Intelligence pillars or a single composite score.

A dimension-state snapshot records the canonical series expected for a dimension within a defined scope and how many of those series have eligible observations for the snapshot date. The current state foundation distinguishes:

- **Observed** — observations are present for all series included in that dimension's expected set;
- **Partial coverage** — observations are present for some, but not all, of that set; and
- **Not established** — no eligible observation is present for the expected set.

This is a coverage assessment. It is not a directional judgement that the market is bullish, bearish, tightening, easing, stressed or calm. The current state methodology does not establish directional state, confidence or frequency-aware freshness. Coherence and divergence outputs remain unassessed unless their required directional methodologies are implemented and approved.

The state system does not produce a universal market score. A dimension with observations is not automatically fresh, representative, sufficient or suitable for a particular claim.

A snapshot preserves its as-of date, generation time, scope, methodology and series/observation lineage. It is immutable once created. New observations do not silently rewrite an earlier snapshot; materialize a new snapshot when a newer coverage view is required.

Global snapshots describe the enabled platform-wide dimension catalogue. Claim-scoped snapshots use the canonical scope supplied by Claim Operations and only series with an explicit applicable-scope mapping. The two scopes must not be treated as interchangeable.

A snapshot may lag the latest observations. Compare its generation time and as-of date with the latest observation period before interpreting its coverage. A newer observation acquired after a snapshot was generated is not included in that snapshot.

## 9. Understand claim market context

The **Claim Context** page associates market information with one canonical claim and version. It does not create a new claim or change the claim's authoritative question, observation period or account scope.

Context resolution starts from Claim Operations' canonical claim type, period and scope. A versioned relevance policy uses the claim type as a starting point and may add dimensions based on the claim's declared asset classes and relevant terms in its question or decision context. This is a retrieval-selection aid, not a materiality or suitability determination.

The market scope is derived from the canonical claim scope, including applicable jurisdictions, asset classes, symbols, currencies and strategies. A scoped series must have an explicit, reviewed market-scope applicability mapping. TTL does not infer that a series is relevant merely because its name, provider or ticker looks familiar. If no eligible series maps to the claim scope, the scoped snapshot is blocked or reports the missing mapping rather than falling back silently to global data.

The context resolver also applies the claim's period. It can consider an observation whose reference period is inside the claim window, or an earlier reference period whose demonstrable source release or vintage became available within that window. Unknown publication timing and future vintages are not silently treated as available. The selected source references identify the series, source and producer authority, dataset, period, unit, release or vintage information and revision where available.

Materializing Claim Context creates a version-specific snapshot with its scope, selected dimensions, observation references, environment-state references, relevance basis and snapshot hash. A later refresh creates a later snapshot version; it does not turn the previous snapshot into a live view.

Use the Claim Context page to inspect the market information TTL selected and the limitations that accompanied it. Use Evidence Review and the responsible claim-verification systems to assess how that context relates to the claim. Market Context is not a verification certificate, a suitability finding or evidence that market conditions caused the claim's outcome.

## 10. Access, licensing and audit boundaries

Market Environment is a governed workspace domain. Access is evaluated across the user's domain role, the individual page, the requested operation, the workspace's data-access mode and any required commercial entitlement.

Reading a source or dataset record does not grant permission to change connector configuration, request provider acquisition, run advanced analytics, create a state snapshot or materialize claim context. Audit access is also restricted. Some connector and licensing controls require platform-level authority; acquisition and recomputation require operating authority; advanced analytical recomputation requires the advanced mode and associated entitlement.

Sample-only access mode currently has no separate canonical sample catalogue. Market Environment therefore blocks access to the shared live observation catalogue in that mode rather than presenting live observations as sample data.

Provider licensing is a separate control from technical connectivity. A credential being present does not authorize a restricted dataset, and a registered adapter does not establish that TTL or your organization has the contractual right to use the data. Review the provider terms and confirm the relevant entitlement before requesting licensed data. Follow any attribution, internal-use, research-only, redistribution or retention restrictions that apply.

Audit Events records governed actions and their actor, entity, timestamp and structured details. Use the audit record to understand what was requested or changed; it does not replace the source record, provider release or acquisition result.

For safe and reliable use:

- Check the source authority, producing institution and reuse terms.
- Confirm the exact dataset and series before requesting collection.
- Review native units, frequency, currency and seasonal-adjustment conventions before comparison.
- Treat the acquisition queue acknowledgement separately from a successful provider run.
- Compare observation period, source publication time, source vintage and TTL ingestion time as separate facts.
- Inspect release metadata where point-in-time availability matters.
- Read computation methodology, skipped outputs and input lineage alongside every derived value.
- Treat dimension states as coverage snapshots, not market direction or confidence.
- Verify that claim-scoped series have explicit applicability to the canonical market scope.
- Do not interpret market context as a claim-verification result or investment instruction.

Market Environment provides structured access to recorded market information and traceable context. The quality and permitted interpretation of any result remain bounded by the source authority, provider terms, actual records, temporal metadata, approved methodology and the scope for which the information was assembled.

<!-- CUSTOMER_GUIDEBOOK_END -->

## 12. Internal reviewer appendix — implementation observations and limitations

<em>Internal review material — exclude this section from the public guidebook.</em>

| ID | Area | Source-backed observation | Documentation treatment |
|---|---|---|---|
| ME-01 | Domain ownership | Market Environment owns source/dataset/series catalogues, provider adapter configuration, acquisition operations, observation and release persistence, deterministic indicator calculations, dimension-state snapshots and claim-market-context snapshots. | Describe ownership and handoffs; do not imply it owns provider publication or claim truth. |
| ME-02 | Workspace surface | Overview plus eleven modules: Sources, Connectors, Datasets, Series, Observations, Releases, Analytics, Dimension States, Acquisition, Claim Context and Audit Events. Section access uses per-page entitlements; the client route validates the allowed section list. | Publish the actual twelve-page map, not a legacy dashboard/engine hierarchy. |
| ME-03 | Connector set | Connector registry currently instantiates FRED, U.S. Treasury, BLS, BEA, New York Fed, OFR, ECB, BIS, EIA and CBOE adapters. The customer-facing presentation policy filters CBOE source, connector, dataset, series, observations, releases, indicators, runs, readiness and related audit payloads while contractual entitlement remains unconfirmed. | Do not expose the hidden licensed feed as generally available. State that restricted feeds may remain hidden pending entitlement. |
| ME-04 | Source authority | Source records distinguish authority_class from producer_authority, and include base URL, documentation URL, authentication, licensing class and terms. A distribution route can differ from original producer. | Explicitly distinguish authority and producer attribution. |
| ME-05 | Provider readiness | Overview readiness is platform-global and derives connector configuration plus recorded last-success/last-failure timestamps. It exposes credential status and required environment-variable names but no credential values. It performs no live endpoint health check. Provider readiness and current-observation summary are platform-global; acquisition history is workspace-scoped. | Never describe credential presence or enabled state as a live provider connectivity test; label aggregate scope. |
| ME-06 | Credentials and configuration | Connector PATCH is guarded by platform-owner authorization, persists enabled/licensing/configuration/non-secret env-name references, and writes a platform audit event. Secret values are not returned or stored by the connector registry UI. | Explain that connector administration is controlled and is not a secret-manager surface. |
| ME-07 | Licensing | Licensing helper explicitly allows PUBLIC and OPEN_GOVERNMENT, allows PUBLIC_WITH_TERMS subject to terms, and requires confirmed LICENSED_INTERNAL_USE or LICENSED_RESEARCH for restricted classes. The CBOE connector additionally checks a licensed flag plus required credential configuration. | Keep licensing distinct from connector reachability and source terms. |
| ME-08 | Sample mode | Access-mode dependency recognizes sample_read_only, core, advanced and full. The canonical dataset model has no trusted sample/live classifier; sample_read_only currently fails closed with sample_catalog_unavailable rather than reading the shared live observation catalogue. | State that a separate sample catalogue is not yet available and sample-only access does not expose shared live observations. |
| ME-09 | Dataset and series contract | Dataset stores source lineage, frequency, timezone, revision policy and provider configuration/schedule. Series stores source-series key, producer authority, dimension, units, currency, frequency, seasonal adjustment, directional role, expected-update hint and metadata. | Explain why dataset enabled state is not evidence of series coverage. |
| ME-10 | Temporal metadata | Observation stores observation period, observed_at, released_at, vintage_date, temporal availability basis, revision number, raw and normalized value, source-value hash, canonical identity, current flag and ingested_at. Release stores source release key/name, provider publication time, reference period and vintage date. | Separate the four time concepts; do not substitute TTL ingestion time for publication time. |
| ME-11 | Provider temporal capability matrix | Acquisition intelligence maps FRED curated series to SOURCE_VINTAGE; NY Fed/ECB release metadata is conditional; U.S. Treasury is OBSERVATION_DATE_ONLY; CBOE is observation-date-only licensed. Current adapter profile marks BIS, BEA, BLS, EIA and OFR as UNKNOWN_CURRENT_ADAPTER for source publication/vintage capture. Other series fall back to database metadata or explicit default labels. | Customer guide instructs inspection of the returned series/observation/release evidence and does not promise universal vintages. |
| ME-12 | Current observations and revisions | Repository observation views filter is_current=true. Canonical identity/revision persistence retains older record versions, while observation UI describes its default listing as current records and releases as separate provider update history. | Explain that current view and prior versions are not the same display. |
| ME-13 | Acquisition operation | Create-run validates an enabled dataset, source, selected enabled series and date range, persists a PENDING request/fingerprint/idempotency key and ACQUISITION_REQUESTED event. External provider collection is performed by the dedicated worker. Execute/retry routes acknowledge or queue work; a 202 response is not a successful collection. | Document the request → worker → result sequence. |
| ME-14 | Run limits and outcomes | Run stores requested workspace/actor, range, requested series, attempt count and configured max attempts (model default 5), record reconciliation counts, worker lease/next-attempt fields, safe error code/message and terminal status. Retry delay uses capped exponential backoff with optional provider Retry-After. | Say retries are controlled by configured attempt limits; do not promise all failures are retryable. |
| ME-15 | Acquisition windows and no data | Service rejects future historical acquisition windows. Provider calendars, unpublished periods, date range restrictions, rate limits and endpoint constraints are represented by curated dataset/series guidance and safe provider diagnostics. | Explain date and no-data limitations without labelling every empty response a connector defect. |
| ME-16 | Deterministic analytics | Approved methodology registry contains LEVEL, ABSOLUTE_CHANGE, PERCENT_CHANGE and YEAR_OVER_YEAR. Timeline engine scopes are LATEST, SINGLE_PERIOD, DATE_RANGE and FULL_HISTORY. Batch persistence carries methodology/engine versions and a JSON input snapshot plus SHA-256 input hash. | Publish the supported method list and clarify no forecasting or causal inference. |
| ME-17 | Recompute restrictions | Analytics recompute requires the analytics operating role, Market Environment analytics core and advanced mode entitlement. Limits and method input requirements are enforced in the backend timeline service. | Keep advanced access distinction; do not imply read access allows recompute. |
| ME-18 | Dimension-state methodology | EnvironmentStateEngine uses DimensionEngine, CoherenceEngine and DivergenceEngine. DimensionEngine only produces NOT_ESTABLISHED / OBSERVED / PARTIAL_COVERAGE from observation presence. Directional state is NOT_ASSESSED, confidence NOT_ESTABLISHED, freshness NOT_ASSESSED, and coherence remains NOT_ASSESSED without directional methodology. Engine explicitly returns universal_score=None; overview says regime_enabled=false. | This limitation is essential and is explicitly surfaced to the customer. Never present state cards as market signals, directional calls or a composite score. |
| ME-19 | State snapshot integrity | Snapshot service uses current observation records eligible by as-of date and temporal vintage/release policy, preserves dimension and observation lineage, scope mapping and methodology version, and rejects future dates. Contemporaneous materialization requires the current UTC date. | Distinguish historical/global snapshot and current scoped materialization, and preserve as-of/generation dates. |
| ME-20 | Claim relevance | RelevanceResolver version ME-CLAIM-RELEVANCE-1.0 starts from claim-type mappings and adds context from asset classes and keywords. It expressly states this is retrieval selection, not materiality/suitability/support/causality. | Explain that relevant dimensions are selected by a versioned retrieval aid, not by claim proof. |
| ME-21 | Canonical market scope | Claim scope is normalized from jurisdictions, asset classes, symbols, currencies and strategies; stable scope identity is hash-derived. Scoped series must expose explicit market_scope or scope_applicability metadata. No inference is made from provider or series name. | Document explicit scope mapping and blocked/empty-scope outcomes. |
| ME-22 | Point-in-time context | Resolver requires both claim period boundaries and filters for observations in-window or older periods released/vintaged in-window. Unknown timing and future vintages are excluded from eligible references. Context references include source/producer, dataset, unit, period, release/vintage and revision metadata when available. | Make date and temporal availability conditions clear; do not treat ingestion date as availability. |
| ME-23 | Context snapshot ownership | ClaimContextSnapshotService creates versioned snapshots for workspace, claim ID and version, stores relevance basis, market scope, selected dimensions, observation/state references, payload and snapshot hash. Claim Context read also requires Claim Operations read access. | Explain this as a version-specific context object, not a new claim or verification result. |
| ME-24 | Daily dimension-state scopes | ContemporaneousDimensionStateMaterializer registers scope profiles and uses DAILY cadence at 23:30 UTC by default. It is idempotent for the same daily scope; it records whether a generated snapshot is eligible for the claim-period cutoff. Global scope requires the full enabled dimension catalog. | Explain that daily scheduled state and on-demand claim context are different operations. |
| ME-25 | Workspace and platform scope | Catalog and current-observation health projection are platform-global; acquisition runs and claim-context snapshots are workspace-scoped; state snapshots use GLOBAL or canonical hashed scope; connector and scheduled-state audit events can be platform-provenance. | Avoid describing all Market Environment records as workspace-owned data. |
| ME-26 | Permissions | Each page is mapped to a separate page entitlement; API access requires V2 Market Environment domain authorization and page/operation entitlements when enforcement is enabled. Acquisition and analytics recompute require operating access; recompute needs advanced mode; audit read retains auditor/operator/owner restriction; connector admin and global snapshots require platform-owner control. Claim Context read additionally checks Claim Operations read. | Explain role and plan gates generically without publishing internal entitlement keys. |

### Internal review findings and caveats

- No Market Environment API, model, connector, schedule, methodology, entitlement, data record or business logic was changed during this documentation work.
- No provider endpoint was called, no credentials were inspected, no external data was acquired and no live source catalogue or database count was certified for this review.
- The repository exposes CBOE adapter implementation, but its records are intentionally hidden from user-facing Market Environment lists pending contractual market-data entitlement. Do not document it as generally accessible.
- The current observation view and provider release registry are separate. The absence of a provider timestamp must remain visible as an unknown temporal basis; it must not be filled with ingestion time.
- The state engine is a coverage foundation, not a directional macroeconomic engine. The separate Market Regime Engine file does not change the Market Environment overview's explicit regime_enabled=false boundary.
- The Market Environment public article deliberately avoids internal route names, environment-variable names, entitlement keys, ORM/database details, worker IDs and scheduler API paths.

## 13. Internal reviewer appendix — focused source register

<em>Internal review material — exclude this section from the public guidebook.</em>

All source links refer to the audited main snapshot 436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3.

### Frontend pages and presentation

- [Market Environment workspace layout and per-page gates](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/frontend/src/app/workspace/%5BworkspaceId%5D/market-environment/layout.tsx)
- [Market Environment overview](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/frontend/src/components/market-environment/MarketEnvironmentOverview.tsx)
- [Market Environment section pages](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/frontend/src/components/market-environment/MarketEnvironmentSection.tsx)
- [Market Environment module list and shared UI](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/frontend/src/components/market-environment/MarketEnvironmentUI.tsx)
- [User-facing provider visibility policy](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/frontend/src/components/market-environment/MarketEnvironmentVisibility.ts)
- [Market Environment frontend API contract](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/frontend/src/lib/market-environment-api.ts)

### Backend services and models

- [Market Environment API routes](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/api/routes.py)
- [Market Environment API dependencies and access policy](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/api/dependencies.py)
- [Secret-safe overview projection](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/api/overview_projection.py)
- [Provider connector registry](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/connectors/registry.py)
- [Connector base contract](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/connectors/base.py)
- [Acquisition execution service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/acquisition/execution.py)
- [Dedicated acquisition worker](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tasks/worker.py)
- [Market-scope canonicalization and explicit series applicability](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/context/market_scope.py)
- [Claim-to-market-context relevance resolver](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/context/relevance_resolver.py)
- [Claim market-context resolver](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/context/context_resolver.py)
- [Claim-context snapshot service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/context/context_snapshot_service.py)
- [Deterministic indicator methodology registry](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/analytics/methodology_registry.py)
- [Indicator computation engine](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/analytics/indicator_engine.py)
- [Versioned analytics timeline service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/analytics/timeline_service.py)
- [Dimension coverage engine](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/analytics/dimension_engine.py)
- [Dimension-state snapshot service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/state/snapshot_service.py)
- [Contemporaneous state materializer](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/state/contemporaneous_materialization.py)
- [Source and dataset licensing gate](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/governance/licensing.py)

### Focused regression and service tests

- [Connector behavior tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tests/test_connectors.py)
- [Vintage eligibility tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tests/test_vintage_eligibility.py)
- [Market-context relevance tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tests/test_context_relevance.py)
- [Claim-context temporal and identity tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tests/test_claim_context_observation_identity_20261105.py)
- [Claim-context status persistence tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tests/test_claim_context_status_persistence_20261104.py)
- [Dimension snapshot history tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tests/test_state_snapshot_history_20261104.py)
- [Acquisition worker workspace-scope tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tests/test_scheduled_run_workspace_scope_20261126.py)
- [Acquisition future-date guard tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tests/test_acquisition_future_date_guard.py)
- [Analytics methodology/scope matrix tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d7e2a2d2c17cd00cc8e4d2dea0298fd3/backend/app/services/market_environment/tests/test_analytics_scope_method_matrix_20261104.py)
- [Billing entitlement route contract tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d2e2d2c17cd00cc8e4d2dea0298fd3/backend/tests/billing_v2_batch_2_4_3_4/test_market_environment_route_contract.py)
- [Market Environment entitlement tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/436577a0d2e2d2c17cd00cc8e4d2dea0298fd3/backend/tests/billing_v2_batch_2_4_3_4/test_market_environment_entitlements.py)

## 14. Internal reviewer appendix — acceptance checklist

<em>Internal review material — exclude this section from the public guidebook.</em>

- [ ] Confirm Market Environment is presented as Domain 04 and retains the implemented workspace navigation.
- [ ] Confirm the twelve market-context dimensions and make clear they are not a composite score or Trust Intelligence pillars.
- [ ] Confirm Source Authority and Producer Authority are distinct and provider/distributor relationships are not conflated.
- [ ] Confirm connector readiness is described as configuration and recorded-run evidence, not a live endpoint health check.
- [ ] Confirm connector secret values are not exposed in the public article.
- [ ] Confirm licensed data is described as requiring provider terms and confirmed entitlement.
- [ ] Confirm the data catalogue distinguishes source, connector, dataset and series.
- [ ] Confirm acquisition is described as a durable request followed by dedicated-worker execution.
- [ ] Confirm future acquisition windows are not represented as valid historical requests.
- [ ] Confirm observation period, release timestamp, vintage date and ingestion time are separated.
- [ ] Confirm analytics lists only the four registered deterministic methods and makes no forecast/causality claim.
- [ ] Confirm dimension snapshots are described as coverage-only, with directional/confidence/freshness states not assessed.
- [ ] Confirm global and canonical claim-scoped snapshots are distinguished.
- [ ] Confirm claim context uses canonical Claim Operations scope and explicit series applicability mapping.
- [ ] Confirm point-in-time eligibility is based on source release/vintage evidence where available and not TTL ingestion time.
- [ ] Confirm Claim Context is described as contextual evidence rather than claim verification.
- [ ] Confirm role, page, operation, plan, license and audit access boundaries are accurately explained.
- [ ] Confirm platform-global source readiness/current-observation metrics are distinguished from workspace-scoped acquisition history.
- [ ] Confirm sample-only access is documented as unavailable until a canonical sample catalogue exists.
- [ ] Obtain product-owner review before treating the preview as an approved final customer guide.

---

**End of internal working source — Domain 04.**