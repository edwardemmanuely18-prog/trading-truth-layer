# Workflow 02 — Institutional Assessment and Monitoring: Working Source

**Internal source-audit record — not part of the public guidebook.**  
**Source audit snapshot:** main at ada00f5e901f9c36cee7a6f4940c20f9e9d31d12.  
**Prepared:** 23 December 2026  
**Scope:** cross-domain workflow mapping for the institutional workflow guidebook family.

> **Internal audit qualification.** The article maps the repository's published domain-guidebook contracts and the implementation inventory at the stated source snapshot. It is not a live acceptance test of every workspace, source connection, entitlement, case, claim, event or recipient. The sequence describes a governed operating path and may contain optional branches. It does not guarantee that every step is available to every actor or customer workspace.

<!-- CUSTOMER_GUIDEBOOK_START -->

# Workflow 02 — Institutional Assessment and Monitoring

This workflow connects claim-specific evidence and market context with Trust Intelligence's institutional posture and the formal monitoring and revalidation records owned by Temporal Trust. It helps authorized teams understand what the institution's current records support, what has changed, which dependencies may need attention and whether a formal revalidation decision exists.

It is a source-led assessment and monitoring process, not an autonomous investment recommendation or a promise that every source change will be detected immediately. The workflow must preserve which system produced each observation, analytical result, state, event and decision.

## 1. Purpose and intended outcome

Use this workflow when an institution needs a structured view of its current evidence-backed position and wants to review material developments over time. It can be used alongside a canonical claim, for institutional oversight, or for a defined diligence question.

The outcome is a traceable assessment snapshot with its source basis, market context where applicable, institutional posture, coverage, confidence, readiness, material-change observations, formal revalidation state where established, and explicit limitations.

The workflow does not produce a universal trust percentage, forecast, directional market call, suitability conclusion or investment recommendation.

## 2. Establish the assessment subject and time basis

Begin with the subject or canonical claim that frames the assessment. Where the assessment is claim-specific, use the exact claim identity and version from Claim Operations, including its subject, account and institutional scope, observation period and declared purpose.

Keep time concepts separate:

- the period an observation describes;
- the time a source published or revised it;
- the time TTL acquired and registered it;
- the time an assessment or snapshot was materialized; and
- the time a later event was recorded or formally determined.

A newer source observation does not automatically appear in an earlier materialized snapshot. An assessment must identify its as-of period and generation time so that reviewers can understand what information was available.

## 3. Assemble source-owned institutional inputs

Trust Intelligence synthesizes, but does not own, the lower-pillar evidence and assessments. Review the canonical inputs in their responsible domains before relying on the combined posture.

| Input | Source owner | Review focus |
|---|---|---|
| Canonical claims and versions | Claim Operations | Question, subject, type, scope, lifecycle and exact version |
| Registered evidence and provenance | Evidence Registry | Source, version, collection, timestamps, integrity references and limitations |
| Claim verification | Trading Verification System (TVS) | Exact claim-version decision, component states and blockers |
| Trading and analytical outputs | Trading Performance System (TPS) and Data Analytics System (DAS) | Methodology, units, source version and availability |
| Market observations and snapshots | Market Environment | Source authority, release/vintage, period, scope and acquisition status |
| Lower-pillar institutional records | Their owning TTL domains | Canonical source state, verification, dependency health and freshness |
| Formal event and revalidation decisions | Temporal Trust | Event identity, formal determination, trigger, affected scope and request status |

A record appearing in one of these areas does not automatically mean that its content is current, verified, material or relevant to every assessment. Missing and unresolved inputs remain visible.

## 4. Resolve market context where it is applicable

Market Environment provides governed market data and claim-scoped context. For a claim-related assessment, use the canonical claim type, period and scope to resolve the relevant market dimensions and eligible series.

The resolver uses a versioned relevance policy and explicit scope mappings. It must not select a series merely because its name or ticker looks familiar. If no eligible series maps to the claim's canonical scope, the scoped resolution is blocked or reports the missing mapping rather than silently falling back to a global snapshot.

Review source and producer authority, observation period, publication or vintage timing, units, revisions, as-of date, methodology and the snapshot hash. A connector being enabled or licensed is not proof that the requested acquisition succeeded. A queued acquisition is not an observation.

Market Environment's deterministic calculations transform eligible recorded observations. They are not forecasts or causal findings. Market-context coverage is not a directional statement that markets are bullish, bearish, tightening, easing, stressed or calm.

## 5. Materialize the claim-specific assessment context

When the assessment is tied to a claim, materialize or refresh the claim's current state for the exact claim version. The claim materialized state can include the applicable Registry records, analytical outputs, TVS context, Trust Intelligence and claim-scoped Market Environment snapshots supplied by their responsible systems.

Use Claim Operations Evidence Review and the claim's internal view to inspect the result. Review required coverage and sufficiency, evidence readiness, verification state, snapshot identity, staleness, source limitations and unresolved requirements.

Materialization makes available state reviewable; it does not verify the claim. A later source acquisition, revised claim definition, updated analytical output or governance decision may require a newer snapshot. Earlier versions remain historical records and must not be silently replaced by current values.

## 6. Read the institutional posture in Trust Intelligence

Trust Intelligence synthesizes the state of eleven lower trust pillars: Identity, Infrastructure, Financial, Trading, Risk, Governance, Due Diligence, Transparency, Integrity, Compliance and Reputation.

Review the Cross-Pillar State and Institutional Trust State together. The first shows represented lower-pillar records, verification context, dependency health, freshness and reconstruction coverage. The second presents the current canonical posture, methodology, basis, confidence, readiness, historical relationship and limitations.

Use Composition & Drivers to understand which conditions are classified as supporting, binding constraints, countervailing, developing or unresolved. A developing pillar is not automatically a supporting driver. Driver counts are not numerical weights or a browser-generated trust score.

Keep **Coverage**, **Confidence** and **Readiness** separate. Coverage concerns whether the expected records and snapshots are present and current. Confidence describes the dependability of the available institutional basis under the defined methodology. Readiness concerns whether the stated conditions for the intended use are satisfied. None should be inferred from one another.

## 7. Review material changes and trust events

The Material Change & Trust Events area provides a view of recorded temporal events and related analytical observations. Review event time, source identity, affected pillars, supplied materiality information and the links to claims or versions where available.

The existence of an event does not automatically establish its materiality, effect on institutional posture or need for formal reassessment. If the source has not supplied a supported impact or materiality determination, preserve that uncertainty.

Related analytical observations remain owned by their source systems. Review metric definitions, units, methodology and lineage before comparing observations; different series are not automatically comparable.

An authorized user may have access to a bounded historical reconciliation action for eligible existing history. That operation can record or confirm source observations. It does not assess materiality, determine the institutional state or create a Temporal Trust revalidation request. Review scan, candidate, recorded and skipped counts before considering a reconciliation complete.

## 8. Confirm the formal revalidation determination

Temporal Trust owns formal temporal events, revalidation determinations and affected-scope decisions. Trust Intelligence presents that information; it does not create, approve, close or replace the formal determination.

Review whether a formal determination establishes that revalidation is required or not required, the recorded trigger, affected pillars or scope, minimum reassessment scope and any open requests.

Maintain these distinctions:

- A diagnostic observation or possible trigger is not automatically a formal trigger.
- A recorded event is not automatically a revalidation requirement.
- A missing determination is **not established**; it does not mean “not required.”
- An affected-dependency list does not itself approve reassessment scope.
- An open request does not prove that reassessment is complete or closed.

When formal revalidation is required, follow the owning Temporal Trust request and decision workflow. Complete the necessary work in the source domains identified by the approved scope. Do not treat a dashboard change or a historical reconciliation as a substitute for that decision.

## 9. Respond to changes and refresh downstream state

Address a material issue in its owning domain. Examples include correcting a source connection in Evidence Acquisition, reviewing a canonical record in the Registry, revising an eligible claim version in Claim Operations, refreshing a Market Environment acquisition or addressing a lower-pillar dependency in its source domain.

After a material source or governed input changes, refresh the affected claim-specific or institutional snapshots through the supported workflow. Confirm that the new state references the expected subject, claim version, period and source versions. Preserve the former snapshot as history.

If a formal Temporal Trust revalidation is required, complete and close that process under its own authority. Trust Intelligence should reflect the supplied formal result and the current source posture; it must not infer a positive revalidation outcome from changed source data alone.

## 10. Review outputs and downstream use

The output is an assessment snapshot and an interpretable monitoring record: current institutional posture, lower-pillar basis, coverage, confidence, readiness, market context when applicable, temporal events, formal revalidation determination and unresolved limitations.

Decision Context can help reviewers inspect principal drivers and the difference between comparable prior and current states. It does not establish causation or tell an investor what to do. A state change is not automatically improvement or deterioration.

If the institution later needs an external representation, the exact eligible source versions and disclosure rights must pass the separate Public Trust Layer workflow. A Trust Intelligence preview is not an external disclosure approval or recipient grant.

## 11. Exceptions and safe interpretation

| Condition | How to handle it |
|---|---|
| Lower-pillar record missing | Keep coverage incomplete; address the owning source domain. |
| Source snapshot stale or unavailable | Preserve the limitation and refresh only through the supported source workflow. |
| Market series not mapped to claim scope | Do not substitute global observations; resolve the mapping under Market Environment governance. |
| Event recorded, materiality not established | Treat it as an observation; do not infer a formal trigger. |
| Temporal Trust determination missing | Report revalidation as not established, not “not required.” |
| Open revalidation request | Track it as open until the owning workflow records its decision and closure. |
| Historical comparison unavailable | Do not describe the institution as stable or unchanged. |
| Claim definition or inputs changed | Refresh the exact affected claim version and preserve prior snapshots. |

Monitoring cadence and source coverage depend on the underlying providers, configured acquisitions, emitted events, permissions and available records. This guide does not promise continuous detection, a specific polling frequency or automatic remediation.

## 12. Ownership boundaries

Claim Operations owns the claim and version; Evidence Registry owns canonical evidence; TVS owns claim verification; Market Environment owns market observations, analytics and claim-context snapshots; each lower-pillar domain owns its source records; Temporal Trust owns formal event/revalidation determinations; Trust Intelligence owns institutional synthesis; and PTL owns controlled external disclosure.

The assessment is only as reliable as the source records, scope, methodology, freshness, formal decisions and limitations it preserves.

<!-- CUSTOMER_GUIDEBOOK_END -->

## Internal reviewer appendix — source mapping and acceptance

### Source mapping findings

**WF02-01 — TI is a synthesis layer.** Claim Operations, Registry, TVS, TPS/DAS, Market Environment, lower-pillar domains and Temporal Trust remain source owners.

**WF02-02 — Claim market context is scoped.** It is resolved from the exact canonical claim period and scope using explicit series mappings. Missing mappings block or limit the snapshot; global data must not be substituted silently.

**WF02-03 — Market observations are not directional recommendations.** Market Environment describes source authority, observations, revisions, deterministic calculations and coverage snapshots; it does not forecast or decide suitability.

**WF02-04 — TI separates assessment dimensions.** Coverage, confidence and readiness are distinct. Institutional state and driver classifications must be read with their methodology and limitations.

**WF02-05 — Event presence is not materiality or formal revalidation.** Material Change & Trust Events reports recorded event and analytical context. Temporal Trust owns formal triggers, affected scope and revalidation determinations.

**WF02-06 — A missing formal determination is not established.** Do not interpret absence as “not required”; an open request is not completed reassessment.

**WF02-07 — No guaranteed continuous monitoring cadence is implied.** Provider schedules, event availability, source latency, entitlements and configured actions determine actual coverage.

### Focused source register

- docs/guidebooks/domain-03-claim-operations.md
- docs/guidebooks/domain-04-market-environment.md
- docs/guidebooks/domain-05-trust-intelligence.md
- backend/app/services/temporal_trust_v2
- frontend/src/app/workspace/[workspaceId]/trust-intelligence/material-change/page.tsx
- frontend/src/app/workspace/[workspaceId]/trust-intelligence/revalidation/page.tsx
- frontend/src/app/workspace/[workspaceId]/market-environment/[section]/page.tsx

### Publication acceptance checklist

- [ ] Public asset contains only the marked customer article and matches the master exactly.
- [ ] Article maps Claim Operations, Evidence Registry, TVS, TPS/DAS, Market Environment, lower-pillar owners, Temporal Trust and Trust Intelligence.
- [ ] Claim-specific market context is tied to the exact canonical claim version, time window and scope.
- [ ] Coverage, confidence and readiness remain distinct.
- [ ] Recorded events are not conflated with materiality or formal Temporal Trust determinations.
- [ ] Missing formal revalidation determination remains not established.
- [ ] No guaranteed continuous monitoring, automatic remediation or investment recommendation is implied.
