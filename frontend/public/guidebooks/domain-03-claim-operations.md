# Domain 03 — Claim Operations

Claim Operations helps your organization define, assess and govern institutional claims. A claim is a specific, scoped proposition that your organization wants the available evidence to establish. It identifies the subject, the institutional question, the decision the claim supports, the evidence period and account scope, and the conditions under which the claim may be verified and relied upon.

Claim Operations does not collect source information itself. It defines what a claim requires, brings the relevant registered evidence and analytical outputs into a claim-specific view, and coordinates review, verification and lifecycle decisions through the responsible TTL systems.

## 1. What Claim Operations does

Use Claim Operations to:

- define a new institutional claim using one of the supported claim types;
- state the question the claim should establish and the decision it will inform;
- set the observation period and relevant account scope;
- review the claim's required evidence and its current evidence state;
- inspect the claim's verification and governance context;
- record structured reviews, approvals, challenges and disputes;
- check whether the claim is ready for a lifecycle transition; and
- manage the progression from a private draft to a published and locked claim.

A claim is not simply a note or a number. It has a canonical identity, a type, a version, a purpose, a scope, requirements, governance context and a lifecycle. The same claim definition is used by downstream systems so that evidence, analysis and verification remain associated with the correct claim and version.

Claim Operations does not replace Evidence Acquisition, the Evidence Registry, the Trading Verification System (TVS), Trust Intelligence, the Investigation Centre or the Public Trust Layer. Each system retains its own responsibility and supplies defined outputs to the claim.

## 2. Where to work

The Claim Operations workspace contains pages for different parts of the claim process:

- **Claim Operations Overview** — explains the claim workflow, the canonical lifecycle, the claim composition and the twelve supported claim types.
- **Claim Builder** — creates a new draft or edits the user-authored fields of an existing draft. It captures the institutional question, decision supported, context, intended consumers, reliance limitations, observation window and account scope.
- **Claim Library** — the workspace inventory of canonical claims. Search and filters help you find claims by name or reference, lifecycle, claim type, visibility, pillar and materialization state.
- **Evidence Review** — presents the evidence context for one claim version, including available coverage, sufficiency, evidence readiness, TVS output and blockers or limitations.
- **Claim Governance** — records structured independent reviews, approvals, challenges and disputes for a particular claim and version.
- **Schema Registry** — shows the canonical claim types and the workspace's claim capacity, effective plan and governance posture. It is not a second Claim Builder.
- **Claim Templates** — stores reusable, builder-ready claim blueprints that can be opened in the Claim Builder.
- **Internal Claim View** — opens an individual claim and presents its definition, materialized evidence, analytical outputs, verification, relationships, governance and lifecycle information.

The pages available to a team member depend on workspace access and the relevant permissions. The page shown for an action may also depend on the claim's current lifecycle and the workspace's commercial entitlements.

## 3. Understand the twelve claim types

A claim type defines the institutional question the claim is intended to establish. It determines the canonical purpose and helps select the evidence, authority, verification, sufficiency and freshness requirements for that claim.

The twelve claim types are organized across four trust layers:

| Trust layer | Claim types | General purpose |
|---|---|---|
| Foundational Trust | Identity, Infrastructure, Financial | Establish who the subject is, which environment is involved and whether financial position and activity are supported. |
| Operational Trust | Trading, Risk, Governance | Assess trading activity, risk controls and operational governance. |
| Verification Trust | Due Diligence, Transparency, Integrity | Assess whether representations are sufficiently supported, traceable and authentic for institutional review. |
| Market Trust | Compliance, Reputation, Trust Intelligence | Assess obligations and reputation, and synthesize the wider institutional reliance context. |

For example, an Identity claim asks whether the evidence establishes the subject's identity, relevant account ownership, provider relationship and authority within the stated scope and period. A Trading claim asks whether source records and the declared calculation method support the reported activity and performance for the specified account, strategy and period.

Trust Intelligence is a cross-pillar claim type. It is not a substitute for the lower-level claims from which a wider trust assessment may be derived.

Choose the claim type that matches the institutional question. Do not select a type merely because it produces a familiar metric or because a particular source has already been collected.

## 4. Define a claim in the Claim Builder

Start from **Claim Builder** or choose a claim type from the Claim Operations overview.

The builder asks you to define the parts that are specific to your claim:

1. **Claim type and name** — select the institutional question and give the claim a clear name.
2. **Claim-specific question** — state what this particular claim should establish.
3. **Decision supported** — explain which institutional decision the claim will inform.
4. **Business context** — add context that helps a reviewer understand the claim.
5. **Intended consumers and reliance limitations** — identify who may use the result and any conditions or limitations that should accompany it.
6. **Evidence observation window** — define a historical period, a point-in-time assessment, a lookback window or an ongoing/event-driven scope.
7. **Account scope** — choose all currently eligible accounts or select an explicit account allowlist.
8. **Institutional source scope, where applicable** — include all eligible institutional parent connections or select a defined subset.
9. **Additional scope notes** — record boundaries such as symbols, strategies, jurisdictions or other conditions where relevant.

When selected-account scope is used, choose accounts from the available institutional account list. Where institutional-source topology applies, the builder also requires the eligible parent-connection hierarchy to load before it can save the claim. You can keep all eligible parent connections in scope or select a defined subset. If a required account list or parent-connection hierarchy cannot be loaded, the builder pauses creation rather than treating an unverified selection as valid.

The builder intentionally does not ask you to invent the formal evidence classes, authority rules, verification rules, sufficiency thresholds, materiality or freshness policy. These are derived from the canonical claim-type contract and managed by the responsible TTL systems.

Saving creates a private, mutable **DRAFT**. You are creating the canonical claim definition, not verifying the claim or publishing it. The builder opens the resulting claim in the Internal Claim View.

## 5. Understand the claim's two information planes

The Internal Claim View separates the claim definition from its materialized institutional state.

**Plane A — Claim Definition** is the persisted Universal Claim Specification. It exists after the draft is created and contains the claim's identity, question, purpose, scope, requirements, authority model, verification method, consumers and other authored or system-defined policy.

**Plane B — Materialized State** is the claim-specific state assembled from the Evidence Registry, applicable analytical systems such as TPS and DAS, TVS, Trust Intelligence and governed downstream systems. It contains only information actually supplied by those systems for the selected claim and version.

The canonical claim is organized into twelve chapters:

1. Claim Identity
2. Institutional Purpose
3. Evidence Provenance
4. Evidence Scope
5. Verification
6. Claim Findings
7. Trust Intelligence
8. Analytics
9. Governance
10. Relationships
11. Public Trust
12. Governance History

These chapters organize the information held for a claim. They are not twelve additional claim types or separate navigation domains.

A newly created draft can therefore have a complete definition while its materialized state is still pending. Use the materialization action in the Internal Claim View when the claim needs its current downstream state assembled or refreshed.

Materialization does not mean the claim has passed verification. It makes the current evidence and analytical state available for review. The page shows processing progress and reports when an output is unavailable; it does not fill gaps with invented values.

Historical snapshots and claim versions are preserved. When the claim's requirements, source evidence or governed inputs change, the relevant materialized state may need to be refreshed before a later lifecycle decision can be assessed.

## 6. Review claim evidence and verification

Use **Evidence Review** to inspect the canonical evidence context for a single claim version. It presents the persisted claim contract and the materialized state that is available for that version.

The page can show:

- the claim identity, type, version, pillar and snapshot reference;
- evidence state, required coverage and sufficiency;
- the TVS verification state, band, score and certificate information when available;
- the claim's evidence readiness and relevant source context; and
- blockers, limitations, staleness or revalidation information that the canonical state exposes.

Evidence Review loads the canonical claim first and then hydrates the materialized state. This allows the claim definition to remain visible even when a downstream snapshot is slow or unavailable.

Evidence Review does not independently query the Evidence Registry, recalculate TVS or create missing evidence. Missing fields remain unavailable rather than being inferred. Use the Evidence Registry to inspect registered source records; use Evidence Review to understand how the claim-specific evidence context is presented against the claim's requirements.

**TVS owns claim verification.** Its assessment separates evidence state, authority, coverage, independence, reconciliation, freshness and integrity. A record count alone is not a verification result. A numeric score or band must be read with the component states, warnings and limitations that accompany it.

TPS or other analytical outputs may contribute where the claim contract permits them. An analytical value is not automatically a substitute for a required evidence class. Any approved alternative must satisfy the claim's explicit mapping and eligibility conditions.

## 7. Record governance and independent review

Use **Claim Governance** to record structured governance inputs against a particular claim and version.

The workspace supports four governance record categories:

- **Independent Review** — records a reviewer's identity, professional context, assessment and confidence. Assessments distinguish support, partial support, inconclusive findings, partial contradiction and contradiction.
- **Claim Approval** — records an explicit governance approval decision and its basis.
- **Claim Challenge** — records a formal challenge and its status.
- **Claim Dispute** — records a formal dispute and its status or resolution.

Governance records require a summary and can include a title, reason, outcome and structured supporting details. Independent reviews require an explicit assessment, a confidence value and reviewer identity details.

These records are not free-form comments. They are persisted as governance inputs associated with the claim and version. After a governance change is recorded, the affected materialized state is refreshed so that TVS can consume the updated governed context.

TVS uses the resulting governance state in its relevant components. For example, active challenges and unresolved disputes can affect the governance or dispute-resolution assessment. An approval is a bounded governance input; it is not a standalone verification certificate.

The browser records and presents governance actions. It does not calculate the TVS score itself.

## 8. Understand the claim lifecycle

The canonical claim lifecycle has four states:

| State | Meaning |
|---|---|
| **DRAFT** | A private, mutable claim definition. User-authored fields may be edited while the claim remains a draft. |
| **VERIFIED** | TVS verification has been issued for the claim version after the verification gate has passed. |
| **PUBLISHED** | The verified claim has passed the publication gate and its publication event has been recorded. |
| **LOCKED** | The published claim has a canonical verification path and artifact identity, and its lifecycle is locked. |

The supported transitions are sequential:

1. **Verify** — from DRAFT to VERIFIED.
2. **Publish** — from VERIFIED to PUBLISHED.
3. **Lock** — from PUBLISHED to LOCKED.

Each transition has its own gate. Verification requires a current materialized snapshot, a valid claim definition and satisfaction of the relevant evidence, authority, sufficiency, TVS and currentness checks. Unresolved mandatory requirements, conflicts or stale state can block the transition. Conditional requirements whose applicability is unresolved remain unresolved rather than being silently counted as satisfied.

Publication requires a recorded verification event and a canonical TVS certificate, together with the required disclosure context and publication visibility policy.

Locking requires a recorded publication event and an addressable public verification path or certificate identity.

The action can be unavailable because the claim is in the wrong state, the required workspace authority is absent, or one or more gate conditions have not passed. Review the returned blockers and required actions, address the underlying issue and refresh the claim state before trying again.

The sequence is not a set of interchangeable labels. A claim cannot be published directly from DRAFT or locked directly from VERIFIED.

## 9. Use Claim Templates and the Schema Registry

**Claim Templates** are reusable institutional blueprints. A builder-ready template stores the claim type, institutional question, decision supported, context, consumers, reliance limitations, temporal scope and account scope. Templates may be supplied by the system or created in the workspace.

To reuse a template:

1. Complete its required fields and save the blueprint.
2. Find the active, builder-ready template in the Template Registry.
3. Select **Use Template**.
4. Continue in Claim Builder with the saved specification populated.
5. Review the claim-specific details before creating the new draft.

A template does not create or verify a claim on its own. It provides a reusable starting specification for a new draft.

The **Schema Registry** presents the twelve canonical claim types and the workspace's claim usage, claim capacity, effective plan and verification posture. Its purpose is to explain which claim capabilities the workspace can use. It does not replace the Claim Builder or change the requirements of an existing claim.

## 10. Access, publication and safe use

Claim Operations is a workspace-scoped internal domain. What you can read or change depends on your membership, role, assigned permissions, elevated action authority and the workspace's active plan.

Claim creation, review, verification, publication, locking, templates and public verification may be subject to different permissions or entitlements. Being able to open a claim does not necessarily mean that you can perform every action on it.

A published claim is not the same as a publicly verifiable, locked claim. Public verification becomes available through the locked claim's TVS verification artifact and public verification route. The Public Trust Layer governs the external presentation and disclosure of claims; Claim Operations records the claim and its internal lifecycle.

For reliable use:

- Confirm the workspace, claim type, claim identity and version before reviewing or recording an action.
- Define the institutional question, observation period and account scope precisely.
- Use the Evidence Registry to inspect source records and Evidence Review to inspect the claim-specific evidence context.
- Treat unavailable or unmaterialized values as unavailable; do not fill them in by assumption.
- Read TVS component states and limitations alongside the overall result.
- Record approvals, challenges, disputes and reviews against the correct claim version.
- Review lifecycle blockers before requesting verification, publication or locking.
- Do not describe a draft as verified or a published claim as publicly verifiable until the required lifecycle states and artifact are present.
- Share only the claim information and public disclosures that your workspace has authorized.

Claim Operations provides a governed way to establish what an institutional claim asserts, what evidence is required, what the current systems report and which lifecycle decisions have been recorded. The final assessment remains bounded by the defined scope, the actual source information, current materialized state and authorized governance decisions.