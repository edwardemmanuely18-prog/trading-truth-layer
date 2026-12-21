# Domain 05 — Trust Intelligence: Working Source

**Internal source-audit record — not part of the public guidebook.**  
**Source audit snapshot:** main at 4368642c9d153a8f856368b1966e0255f890428a.  
**Prepared:** 21 December 2026  
**Scope:** Trust Intelligence overview, canonical synthesis service, eleven lower-pillar dependency model, eight public subdomain contracts, source ownership, confidence and readiness, retained history, material-change observations, Temporal Trust revalidation, decision-context boundaries, workspace access and guidebook publication.

> **Internal audit qualification.** This is a source-code, UI and regression-contract review of the repository snapshot. It does not certify that every workspace has a complete or current institutional record, that every lower-pillar provider is reachable, that an institution is suitable for a particular purpose, or that an external decision should rely on the presented state. The customer guidebook describes the implemented capabilities and boundaries; live state and access remain workspace-specific.

<!-- CUSTOMER_GUIDEBOOK_START -->

# Domain 05 — Trust Intelligence

Trust Intelligence brings together the governed state of an institution's lower trust pillars so that authorized users can understand the current institutional posture, the basis supporting it, what remains limited or unresolved, and what has changed over time.

It presents a traceable institutional assessment. It does not replace the source systems, independently verify evidence, or make an investment decision.

## 1. What Trust Intelligence does

Trust Intelligence is the synthesis layer for the eleven lower trust pillars used by Trading Truth Layer. It reads the canonical records and assessments produced by the responsible domains and systems, then presents their combined institutional state with its provenance, confidence, readiness, history and limitations.

The eleven lower pillars are:

- Identity
- Infrastructure
- Financial
- Trading
- Risk
- Governance
- Due Diligence
- Transparency
- Integrity
- Compliance
- Reputation

Each pillar remains a distinct area of institutional evidence and assessment. Trust Intelligence does not replace a pillar's underlying claim, create missing evidence, or take ownership of the specialist verification or analytical work that supports it.

Use the domain to understand the combined institutional picture, inspect the source conditions behind that picture, and identify where further evidence, review or an authoritative reassessment may be needed.

Trust Intelligence does not produce a universal numeric trust score. Its classifications and explanations are based on the canonical state, dependencies, verification context, coverage, confidence methodology and recorded temporal information available to the system.

## 2. How it fits into Trading Truth Layer

Trust Intelligence depends on other parts of TTL rather than duplicating them.

| Product area or system | Responsibility in the wider process |
|---|---|
| Claim Operations | Defines canonical claims, their versions, questions, scope and lifecycle. |
| Evidence Registry | Holds registered evidence records and their source and collection lineage. |
| Trading Verification System (TVS) | Owns claim verification outcomes and verification context. |
| Data Analytics System (DAS) and Trading Performance System (TPS) | Own their respective analytical and performance outputs. |
| Temporal Trust | Owns formal temporal event, revalidation and affected-scope determinations. |
| Market Environment | Owns governed market-data sources, observations, analytics and market-context snapshots. |
| Trust Intelligence | Synthesizes the available lower-pillar state and presents the resulting institutional posture, basis and limitations. |
| Public Trust Layer | Owns the governed publication path for authorized external trust and market-context disclosures. |

A status shown in Trust Intelligence remains attributable to its source. For example, a verification outcome remains a TVS determination, an analytical observation remains owned by its responsible analytical system, and a formal revalidation decision remains a Temporal Trust determination.

The synthesis therefore helps users interpret the combined state without transferring authority away from the system that produced each underlying record.

## 3. Where to work

The Trust Intelligence workspace has an overview and eight specialist pages.

| Page | What it is for |
|---|---|
| **Cross-Pillar State** | Inspect the eleven lower-pillar records, their current posture, verification, dependency, freshness and reconstruction coverage. |
| **Institutional Trust State** | Review the current institutional state, its identity and basis, confidence, readiness, historical relationship and limitations. |
| **Composition & Drivers** | Understand the governed conditions that support, constrain or remain unresolved in the institutional posture. |
| **Coverage, Confidence & Readiness** | Inspect these three separate assessments and the evidence or conditions behind each one. |
| **Stability & Trend** | Compare a current institutional state with retained, comparable historical state observations. |
| **Material Change & Trust Events** | Review recorded changes, source event references, affected pillars and related analytical observations. |
| **Revalidation** | Inspect Temporal Trust's formal revalidation determination, triggers, affected scope and open requests. |
| **Decision Context** | Review the diligence delta, state determination, principal drivers, reliance context and limitations. |

Start at the overview to understand the current posture and the availability of the underlying read models. Open a specialist page when you need to inspect a particular part of the assessment. The workspace navigation and page descriptions identify the relevant surface.

Some pages and operations may not be available to every workspace member. Their availability depends on the workspace's access rules and plan. An unavailable or unmaterialized view should be treated as unavailable, not as evidence that the underlying condition is satisfactory.

## 4. Read Cross-Pillar State

Cross-Pillar State shows the lower-pillar records that Trust Intelligence uses as its synthesis dependencies.

For each represented pillar, the page can expose the canonical claim and version reference, lifecycle, snapshot status, verification state or band, dependency health, freshness information and any recorded limitation. It also reports whether the required pillar population has been reconstructed.

Use the page to answer three questions:

1. Are the expected lower-pillar records represented?
2. What posture and verification context does each represented pillar carry?
3. Are any dependencies missing, stale, unresolved, blocked or otherwise limited?

A missing or unresolved record is not silently treated as established. A stale snapshot remains distinguishable from a current one. A verification state is not inferred from the existence of a record, and an analytical output does not substitute for verification.

The pillar list is a dependency view, not a ranking. The number of represented pillars is a coverage count; it is not a trust percentage or a weighted contribution to a score.

## 5. Understand Institutional Trust State and Composition & Drivers

**Institutional Trust State** presents the current canonical institutional posture together with its state identity, methodology, basis, historical relationship, confidence, readiness, stability and trend where those are established.

The state classification reflects the conditions of the required lower-pillar dependencies. A state may be not established, developing, limited, supported, established or insufficient. Read the accompanying basis and limitations rather than interpreting a label in isolation. For example, a limited or stale dependency may constrain reliance even when other pillars are current.

The page's state determination explains which canonical rule and conditions led to the selected posture. It is not a new verification decision and it does not overwrite the underlying lower-pillar records.

**Composition & Drivers** explains how the observed pillar conditions relate to the institutional posture. It can distinguish:

- binding constraints that limit the current posture;
- supporting conditions that the governed method identifies as supporting;
- countervailing conditions that work against a posture;
- developing conditions that are not yet established as supporting; and
- unresolved conditions for which the available record does not justify a stronger conclusion.

The driver register and determination trace provide a way to inspect source lineage, pillar posture, verification context, condition classification and the rule applied. Counts describe the records in each category. They are not numeric weights, pillar percentages or a browser-calculated trust score.

A developing pillar is not automatically a supporting driver. The page uses the source classification supplied by the governed methodology; it does not re-score the institution in the browser.

## 6. Keep Coverage, Confidence and Readiness separate

The Coverage, Confidence & Readiness page presents three related but different questions.

**Coverage** asks whether the required lower-pillar records and their canonical snapshots are present and current. It can show missing, stale, unresolved or unavailable dependencies and the resulting exceptions. A current snapshot does not, by itself, prove that every source is fresh or that its evidence is sufficient for every purpose.

**Confidence** describes the dependability of the current institutional basis under the defined methodology. The projection separates five dimensions:

- evidence availability;
- verification availability;
- freshness;
- cross-pillar completeness; and
- dependency health.

Each dimension retains its source and measurement basis. A missing value or unevaluated freshness policy is not silently converted into a positive result. Read the dimension details, source ownership and limitations alongside the summary classification.

**Readiness** presents the canonical readiness outcome selected from the institutional state, blockers and material limitations. It is not the same as coverage or confidence. It is also not a universal permission to rely on the institution for every possible decision: purpose-specific qualification must be established for the relevant scope.

Use the exception and determination details to understand what prevents a stronger conclusion and which source owner is responsible for the underlying condition. Do not treat a percentage from one dimension as a replacement for the complete institutional assessment.

## 7. Interpret Stability & Trend

Stability & Trend compares the current canonical institutional state with retained historical state observations.

A comparison is established only when the prior and current observations have a valid chronological relationship and a comparable methodology basis. Where the required prior record, timestamp or methodology comparison is missing, the result remains not established.

A state change means that the categorical state differs across the valid comparison. It does not, by itself, mean the institution improved or deteriorated, and it does not prove what caused the change. Stability describes the persistence of comparable observed states; trend must be read with its stated basis and limitations.

Review the prior and current state, observation times, methodology, transition result and retained history together. A missing historical comparison should not be interpreted as stable performance or as evidence that no change occurred.

## 8. Review Material Change & Trust Events

Material Change & Trust Events provides a workspace-level view of recorded temporal events and related analytical observations. It helps users inspect event timing, source identity, affected pillars, recorded materiality and available links to claims or versions.

The page can include a source event register and identity-adjudication views. These help authorized users inspect source-native event identities and their recorded relationships. An event's existence does not automatically establish its materiality, its effect on institutional state or a formal revalidation requirement. Where materiality or impact is not supplied or established, that uncertainty remains visible.

The page also presents analytical observations and history from their responsible source systems. Their metric definitions, units, methodology and lineage should be reviewed before comparing values. Separate source series are not automatically interchangeable or comparable.

An authorized operating user may have access to a bounded historical reconciliation action. That action records or confirms source observations from eligible existing history. It does not assess event materiality, make a Trust Intelligence state decision or create a Temporal Trust revalidation request. Review the reported scan, candidate and recorded counts, as well as any skipped records, before treating reconciliation as complete.

## 9. Understand Revalidation

The Revalidation page presents the formal revalidation information owned by Temporal Trust.

It can show whether a formal determination has established that revalidation is required or not required, the recorded triggers, affected pillars or scope, minimum revalidation scope and open requests. It also provides the associated event and request context where available.

Keep these distinctions clear:

- A diagnostic observation or possible trigger is not automatically a formal Temporal Trust trigger.
- A recorded event is not automatically a revalidation requirement.
- A missing determination is **not established**; it must not be read as “not required.”
- A list of affected dependencies is not automatically an approved reassessment scope.
- An open request is not proof that the required work has been completed or closed.

Trust Intelligence displays the authoritative Temporal Trust result; it does not create, approve, close or replace that determination. Follow the owning workflow and its authorization requirements when a formal reassessment is needed.

## 10. Use Decision Context responsibly

Decision Context brings together the institutional state determination, principal drivers, material limitations and the difference between prior and current state where a valid comparison exists.

The diligence delta can identify which dimensions changed, which pillars are affected, and what remains limited. Its purpose is to make the current institutional basis easier to inspect and discuss. It does not independently establish the truth of a claim or explain causation that the source records do not demonstrate.

Trust Intelligence does not issue an investment recommendation, a suitability finding or a universal numeric trust score. It does not acquire market data directly. Market Environment remains the owner of market observations and scoped market-context snapshots; any authorized external disclosure follows the relevant Public Trust Layer publication controls.

Before relying on the page, check the state basis, source provenance, current and prior observation times, methodology version, affected dependencies and stated limitations. A summary label should never replace inspection of the records supporting it.

## 11. Access, provenance and safe use

Trust Intelligence is a governed workspace domain. What a user can view or operate depends on the workspace role, relevant page access and plan entitlements. Some users may be able to inspect the overview while specialist analytical or event pages and operating actions remain restricted.

For safe and reliable use:

- Confirm that the workspace and institution are the ones you intend to review.
- Check the lower-pillar claim and version references before interpreting a synthesized state.
- Read the source owner, snapshot status, verification context and limitations for each material dependency.
- Keep evidence coverage, verification availability, analytical output, confidence and readiness distinct.
- Treat missing, stale, unresolved and unavailable values as limitations, not positive findings.
- Compare historical states only when the timestamps and methodology make the comparison valid.
- Treat recorded events and diagnostic signals separately from formal materiality and revalidation decisions.
- Use the owning domain or system for source corrections, verification, analytics, performance assessments and formal reassessment.
- Do not present Trust Intelligence as an investment recommendation, guarantee, certification of every underlying source or substitute for professional due diligence.

Trust Intelligence is most useful when its institutional summary is read together with the lower-pillar records, source-owned assessments, temporal context and explicit limitations on which that summary depends.

<!-- CUSTOMER_GUIDEBOOK_END -->

## 12. Internal reviewer appendix — implementation observations and acceptance

<em>Internal review material — exclude this section from the public reader.</em>

### Audit findings

**TI-01 — Domain ownership and synthesis boundary**

- Canonical service: backend/app/services/trust_intelligence_v2/service.py.
- The service is explicitly a synthesis consumer. It does not calculate lower-pillar analytics, issue TVS verification, persist raw evidence or recursively materialize lower claims.
- Source-owned verification, analytics, performance and temporal context remain attributed to their owning systems.
- The customer article preserves this boundary and does not present Trust Intelligence as an independent verifier.

**TI-02 — Eleven lower-pillar dependency model**

- Canonical inventory: backend/app/services/trust_intelligence_v2/profiles.py and backend/app/services/trust_intelligence_v2/domain_resolver.py.
- The lower-pillar inventory is Identity, Infrastructure, Financial, Trading, Risk, Governance, Due Diligence, Transparency, Integrity, Compliance and Reputation.
- The synthesis node is Trust Intelligence itself and is not included in the lower-pillar denominator.
- backend/app/services/trust_intelligence_v2/tests/test_subdomains.py asserts the eleven-pillar count and confirms no numeric score or trust_score field is introduced by the subdomain synthesis.

**TI-03 — Public subdomain contract**

- Public contract: backend/app/services/trust_intelligence_v2/domain_contract.py.
- Frontend navigation and descriptions: frontend/src/components/trust-intelligence-v2/TrustIntelligenceTypes.tsx and frontend/src/app/workspace/[workspaceId]/trust-intelligence/_components/config.ts.
- Eight public pages are Cross-Pillar State, Institutional Trust State, Composition & Drivers, Coverage, Confidence & Readiness, Stability & Trend, Material Change & Trust Events, Revalidation and Decision Context.
- Revalidation is explicitly owned by TEMPORAL_TRUST, not by Trust Intelligence.
- backend/app/services/trust_intelligence_v2/tests/test_domain_contract.py validates the complete eight-subdomain contract and the explicit not-established availability state.

**TI-04 — Posture classification and non-established handling**

- State and posture rules: backend/app/services/trust_intelligence_v2/profiles.py, institutional_state.py and service.py.
- Missing, unresolved, stale, blocked, limited, developing and established conditions are kept distinct.
- The service does not infer a formal not-required revalidation decision when Temporal Trust has not supplied an established determination.
- The UI uses explicit not-established/availability states rather than fabricating a state in the browser.

**TI-05 — Confidence and readiness are separate**

- Projection: backend/app/services/trust_intelligence_v2/coverage_confidence.py.
- Confidence dimensions: evidence availability, verification availability, freshness, cross-pillar completeness and dependency health. Source-owner and methodology details remain attached to each dimension.
- Freshness policy presence and freshness evaluation are not interchangeable; the current projection can report freshness as not established and policy evaluation as not performed.
- Readiness is a separate canonical outcome based on institutional state, blockers and material limitations; the page does not infer purpose-specific suitability from the readiness label.

**TI-06 — Composition and driver interpretation**

- Projection: backend/app/services/trust_intelligence_v2/composition.py.
- UI: frontend/src/components/trust-intelligence-v2/TrustIntelligenceTI03CompositionDrivers.tsx.
- The UI distinguishes pillar posture from driver class, direction, persistence and materiality. It explicitly prevents a developing pillar from being automatically treated as a supporting driver and explains that counts are not numerical weights.

**TI-07 — Stability and historical comparison**

- Projection: backend/app/services/trust_intelligence_v2/stability_trend.py.
- Retained history and route enrichment: backend/app/api/routes/trust_intelligence_v2.py.
- A transition is established only with a valid chronological and methodology-comparable prior/current pair. A changed categorical state is not classified as improvement or deterioration, and no causal explanation is inferred from the transition alone.

**TI-08 — Material change and event boundary**

- Projection and route: backend/app/services/trust_intelligence_v2/observations.py and backend/app/api/routes/trust_intelligence_v2.py.
- UI: frontend/src/components/trust-intelligence-v2/TrustIntelligenceTI06MaterialChange.tsx, EventIntelligenceRegister.tsx and EventIdentityAdjudications.tsx.
- Workspace event reads return recorded Temporal Trust events; they do not invent missing history or infer materiality.
- Bounded historical reconciliation is an operating action. It records source observations only and does not assess materiality or create revalidation requests.
- Analytical metrics and specialist calculations remain owned by TPS/DAS; canonical event and temporal determinations remain owned by Temporal Trust.

**TI-09 — Revalidation owner and fail-closed determination**

- Projection: backend/app/services/trust_intelligence_v2/revalidation.py.
- Workspace enrichment: backend/app/api/routes/trust_intelligence_v2.py.
- The Revalidation subdomain names TEMPORAL_TRUST as owner. An absent required/not-required determination remains not established.
- backend/tests/test_trust_intelligence_batch_2_4_3_5_authorization_contract.py protects read access and the operating-domain boundary for the reconciliation operation.

**TI-10 — Decision and market-context boundary**

- Projection: backend/app/services/trust_intelligence_v2/decision_context.py and domain_contract.py.
- Trust Intelligence records institutional diligence context and explicitly disables investment recommendations, a universal numeric trust score and browser-side synthesis.
- Market Environment owns market observations and market-context snapshots. Trust Intelligence does not acquire that data directly; the contract identifies the authorized publication boundary through Public Trust Layer.

**TI-11 — Workspace access and request handling**

- API: backend/app/api/routes/trust_intelligence_v2.py.
- UI: frontend/src/components/trust-intelligence-v2/TrustIntelligenceDataBoundary.tsx, TrustIntelligenceSubdomainPage.tsx and TrustIntelligenceOverview.tsx.
- Read endpoints use the Trust Intelligence read capability. Higher-level pages and selected operations have separate page/plan entitlements. The event-history reconciliation endpoint requires operating access.
- The request boundary validates workspace identity, distinguishes access/plan/service failures and retains a prior snapshot only for a transient service failure on the same view. It does not convert access denials or missing data into positive state.

### Focused source register

- backend/app/services/trust_intelligence_v2/profiles.py
- backend/app/services/trust_intelligence_v2/domain_resolver.py
- backend/app/services/trust_intelligence_v2/domain_contract.py
- backend/app/services/trust_intelligence_v2/read_models.py
- backend/app/services/trust_intelligence_v2/service.py
- backend/app/services/trust_intelligence_v2/coverage_confidence.py
- backend/app/services/trust_intelligence_v2/cross_pillar_state.py
- backend/app/services/trust_intelligence_v2/institutional_state.py
- backend/app/services/trust_intelligence_v2/composition.py
- backend/app/services/trust_intelligence_v2/stability_trend.py
- backend/app/services/trust_intelligence_v2/observations.py
- backend/app/services/trust_intelligence_v2/revalidation.py
- backend/app/services/trust_intelligence_v2/decision_context.py
- backend/app/api/routes/trust_intelligence_v2.py
- frontend/src/app/workspace/[workspaceId]/trust-intelligence/page.tsx
- frontend/src/app/workspace/[workspaceId]/trust-intelligence/_components/config.ts
- frontend/src/components/trust-intelligence-v2/TrustIntelligenceOverview.tsx
- frontend/src/components/trust-intelligence-v2/TrustIntelligenceTI01CrossPillarState.tsx
- frontend/src/components/trust-intelligence-v2/TrustIntelligenceTI02InstitutionalState.tsx
- frontend/src/components/trust-intelligence-v2/TrustIntelligenceTI03CompositionDrivers.tsx
- frontend/src/components/trust-intelligence-v2/TrustIntelligenceTI04CoverageConfidence.tsx
- frontend/src/components/trust-intelligence-v2/TrustIntelligenceTI06MaterialChange.tsx
- frontend/src/components/trust-intelligence-v2/TrustIntelligenceTI07Revalidation.tsx
- frontend/src/components/trust-intelligence-v2/TrustIntelligenceTI08DecisionContext.tsx
- frontend/src/components/trust-intelligence-v2/TrustIntelligenceDataBoundary.tsx
- backend/app/services/trust_intelligence_v2/tests/test_subdomains.py
- backend/app/services/trust_intelligence_v2/tests/test_domain_contract.py
- backend/tests/test_trust_intelligence_batch_2_4_3_5_authorization_contract.py
- frontend/tests/trustIntelligenceRequestBoundary.regression.mjs

### Publication acceptance checklist

- [ ] Only the marked customer article is copied to the public Markdown asset.
- [ ] The public reader uses the shared guidebook renderer and server-loads the Markdown content.
- [ ] The Guidebook Centre exposes Domain 05 as a public preview and preserves the existing four public readers.
- [ ] Public copy uses the eleven lower-pillar model and documents all eight public subdomains.
- [ ] Revalidation is attributed to Temporal Trust.
- [ ] Coverage, confidence and readiness remain distinct.
- [ ] No universal numeric trust score, investment recommendation, automated suitability finding or browser-side re-scoring is described.
- [ ] Historical comparison, event materiality and formal revalidation limits are explicit.
- [ ] The Domain 05 public asset exactly matches the marked customer content.
- [ ] Regression, TypeScript, focused ESLint and production build pass before merge.
- [ ] Production deployment is verified before the live review handoff.