# Workflow 01 — Evidence-to-Claim Governance: Working Source

**Internal source-audit record — not part of the public guidebook.**  
**Source audit snapshot:** main at ada00f5e901f9c36cee7a6f4940c20f9e9d31d12.  
**Prepared:** 23 December 2026  
**Scope:** cross-domain workflow mapping for the institutional workflow guidebook family.

> **Internal audit qualification.** The article maps the repository's published domain-guidebook contracts and the implementation inventory at the stated source snapshot. It is not a live acceptance test of every workspace, source connection, entitlement, case, claim, event or recipient. The sequence describes a governed operating path and may contain optional branches. It does not guarantee that every step is available to every actor or customer workspace.

<!-- CUSTOMER_GUIDEBOOK_START -->

# Workflow 01 — Evidence-to-Claim Governance

This workflow shows how an institution moves from a defined question and source information to a governed, version-specific claim that has passed the applicable verification and lifecycle gates. It connects Evidence Acquisition, the Evidence Registry and Claim Operations while keeping each domain's authority intact.

The expected outcome is a claim whose definition, evidence context, governance history and verification decision can be traced to the exact claim version and source records. The workflow may also end with an explicit blocker or an unresolved requirement. A blocked claim is a valid workflow outcome; it must not be made to look complete by filling missing information.

## 1. Purpose, scope and completion

Use this workflow when an institution needs to establish a specific proposition from source records and governed analysis. Examples include a claim about account identity, trading activity, risk, financial position or another supported institutional claim type.

The workflow covers the path from source access and collection through canonical record registration, claim-specific evidence review, governance and Trading Verification System (TVS) assessment. It ends at the appropriate claim lifecycle state. Public representation and external recipient access belong to the separate External Verification and Disclosure workflow.

A completed evidence-to-claim process should make it possible to answer:

- What exactly is the claim asserting, for which subject, account or institution, and over what period?
- Which sources and registered records were considered, and what is their lineage?
- Which evidence requirements are satisfied, missing, partial, stale or not applicable?
- Which review and governance decisions were recorded for this claim version?
- What did TVS determine, and which lifecycle transitions were actually completed?

## 2. Entry conditions and the two valid starting points

The work can start with a claim question or with source information that has already been collected. There is no requirement to create a claim before every source is connected, nor does an existing evidence set remove the need to define the claim that it is intended to support.

**Claim-first start.** Define the institutional question, purpose, subject, supported claim type, observation window, account scope and any relevant institutional source scope in Claim Operations. Saving the definition creates a private DRAFT. It does not establish the proposition.

**Evidence-first start.** Review the available source connections and registered records. When a suitable institutional question is identified, create a claim whose scope and requirements accurately match the evidence that can be considered. Do not widen or rewrite the claim merely to make an existing record appear sufficient.

In either case, confirm that the intended claim type is supported and that the required account and parent-connection scope can be resolved. If a required scope list cannot be established, claim creation pauses rather than treating an uncertain selection as valid.

## 3. Define the canonical claim

Claim Operations owns the claim definition. The Claim Builder captures the institutional question, decision supported, context, intended consumers, reliance limitations, evidence observation window and account scope. The canonical claim contract also supplies governed evidence, authority, verification, sufficiency and freshness requirements for its claim type.

The claim has a canonical identity and version. Keep the subject, period, account allowlist, source scope and other boundaries precise. These fields determine which evidence and analytical context can be considered later.

A saved DRAFT is the claim definition, not its assessed state. Claim materialization is a separate step that assembles the current source-owned outputs for the selected claim version. A complete definition can therefore exist while its materialized evidence state is still pending or incomplete.

## 4. Authorize sources and acquire information

Evidence Acquisition owns connection setup and collection. For each source, confirm the source or provider, the intended account or organizational scope, the authorization route, any required sign-in or approval, and the permitted collection period.

Use the available connection process and complete any required source authorization before requesting collection. Interpret connection states carefully:

| State or event | What it establishes |
|---|---|
| Configured | Connection details have been saved. |
| Connected or healthy | The reported connection state is available; it does not prove records have been collected. |
| Connection test | A reachability or access check; it does not collect records. |
| Collection submitted or queued | A collection request exists; the source call may not yet have completed. |
| Evidence registered | Records were added to the Evidence Registry; the related claim still requires its own review and verification. |

Select only the accounts, sources and periods authorized for the task. If access is missing, the source is unavailable, the account identity is uncertain or the collection result is ambiguous, resolve that condition before relying on the data. Do not switch to a different account or broaden scope to force a successful run.

For an eligible external reviewer or evidence provider, Administration's Institutional Evidence Attestation Network (IEAN) can support a claim-version-scoped request and controlled submission. A submitted IEAN item is not automatically a canonical Registry record. The supported downstream handoff must be confirmed before treating it as registered evidence.

## 5. Register and inspect canonical evidence

Evidence Registry owns canonical evidence records. Inspect the returned record identity, version, evidence type, source attribution, collection details, timestamps, scope and available integrity references. Use the appropriate record view to examine the record and its source lineage.

Compare received records with the approved collection scope and expected source output. A batch count does not prove that every expected source item was received. A registered record or content fingerprint does not, by itself, authenticate the issuer, establish source accuracy or prove the claim.

Where a record is missing, partial, mismatched or stale, keep that limitation visible. Corrections to source information and canonical record history must be made through the responsible source and Registry workflow; Claim Operations is not a general-purpose evidence editor.

Institutional Assurance is a separate case-based review process for findings about evidence. It can record independent review and case closure. It does not rewrite the source record or automatically approve a claim.

## 6. Materialize and review the exact claim version

Use the Internal Claim View to materialize or refresh the current state for the claim version. Materialization can bring together the claim definition, Registry evidence, permitted analytical outputs, TVS context, Trust Intelligence and other governed source-owned projections. Only outputs actually supplied by those systems are included.

Use Evidence Review to inspect the result against the claim's canonical requirements. Review coverage, sufficiency, required evidence classes, authority, reconciliation, freshness, integrity, currentness and the blockers or limitations reported for the selected version.

Evidence Review does not create missing records, independently query the Registry to repair gaps or recalculate TVS in the browser. Open the source-owning area when a source record needs investigation or correction. If a material input changes, refresh the affected claim snapshot and confirm that it still belongs to the intended claim version.

## 7. Record governance and independent review

Claim Governance records structured governance inputs against a specific claim and version. Depending on the supported operation, these include an Independent Review, Claim Approval, Claim Challenge or Claim Dispute.

An Independent Review records the reviewer's identity and context, an assessment, confidence and rationale. The available assessments distinguish support, partial support, inconclusive findings, partial contradiction and contradiction. Claim Approval records a separate governance decision and its basis. Challenges and disputes remain visible until their governed status or resolution is recorded.

These records are not free-form comments and are not interchangeable with TVS verification. After a governance change, the affected claim state is refreshed so that TVS can consume the updated context. The browser records and presents governance actions; it does not calculate the TVS result.

## 8. Apply the verification gate

TVS owns claim verification. The verification decision is evaluated against the exact claim version and its current materialized snapshot, including the relevant evidence, authority, coverage, sufficiency, independence, reconciliation, freshness, integrity and governance conditions.

The lifecycle transition from DRAFT to VERIFIED is sequential and gated. Unresolved mandatory requirements, stale state, invalid scope, conflicts, incomplete authority or unavailable required inputs can block verification. A pending or unavailable result is not a pass. Conditional requirements whose applicability is unresolved remain unresolved rather than being treated as satisfied.

Read the reported TVS state, score or band together with its component states, warnings and limitations. A record count, governance approval or analytical output alone is not a TVS verification certificate.

## 9. Continue through publication and locking

Claim Operations separates verification, publication and locking:

| Transition | Required meaning |
|---|---|
| DRAFT → VERIFIED | TVS issued verification for the claim version after its verification gate passed. |
| VERIFIED → PUBLISHED | The publication gate passed and a publication event was recorded, with the required certificate, disclosure context and visibility policy. |
| PUBLISHED → LOCKED | A publication event and addressable public verification path or certificate identity are present. |

Do not skip a state or describe a DRAFT as verified. Publication in Claim Operations does not by itself mean that every profile, report, audience or recipient has received external disclosure approval. The separate PTL workflow controls external representation and recipient access.

## 10. Exceptions, rework and safe completion

| Exception | Correct response |
|---|---|
| Source access or authorization is unavailable | Resolve access with the source owner; do not collect under a different identity or scope. |
| Connection test passes but no records arrive | Check whether a collection was actually submitted and completed. |
| Registry record is missing or incomplete | Review the collection result and expected source scope; correct the issue in the source/acquisition path. |
| Evidence is registered but claim coverage is partial | Compare the exact claim requirements with its registered records; do not infer sufficiency from volume. |
| Claim state is pending, stale or unavailable | Inspect the source snapshot and refresh the exact claim version when appropriate. |
| TVS verification is blocked | Address each reported blocker through its owning workflow and reassess; do not override the verification state. |
| Claim requirements change | Preserve the previous version and use the governed claim-version process; rematerialize the successor version. |

The durable output is the canonical claim version, its materialized source and evidence context, its governance history, the TVS decision and the actual lifecycle state. Preserve the identifiers and event history that connect those records.

## 11. Ownership and handoff boundaries

| Area | Owns | Does not take over |
|---|---|---|
| Evidence Acquisition | Source registration, authorized connectivity and collection runs | Claim truth, claim approval or publication |
| Evidence Registry | Canonical evidence records, versions and source/collection lineage | Claim verification or investment conclusions |
| Claim Operations | Claim definition, version, requirements, governance and lifecycle | Source acquisition, Registry corrections or TVS calculation |
| TVS | Claim verification for the exact claim version | Source acquisition or public recipient authorization |
| Trust Intelligence | Institutional posture synthesis from governed lower-pillar inputs | Claim verification or source-owned findings |
| PTL | Controlled external representation and disclosure | Claim definition, evidence ownership or verification |

Use the originating domain to correct a source or decision. Administration governs workspace membership and delegated access; it does not give an administrator authority to bypass another domain's evidence or verification gate.

## 12. Responsible use

Before treating the workflow as complete, confirm the claim identity and version, subject, period and account scope; inspect source provenance and Registry records; review all materialized limitations; confirm independent governance where required; and verify the recorded TVS and lifecycle states.

This workflow establishes a traceable process for assessing a defined institutional claim. It is not a guarantee that every source is complete, that every fact is true, that a published claim is suitable for an investment decision or that a third party has been authorized to receive the information.

<!-- CUSTOMER_GUIDEBOOK_END -->

## Internal reviewer appendix — source mapping and acceptance

### Source mapping findings

**WF01-01 — Source collection and claim assessment are separate.** Evidence Acquisition owns connectivity and collection. A connection test or connected state does not prove collection completion.

**WF01-02 — Registry registration is not claim verification.** Evidence Registry owns canonical records and their lineage. Claim Operations and TVS own claim-specific assessment and verification.

**WF01-03 — The canonical claim is version- and scope-specific.** The claim definition determines subject, observation period, account scope, requirements and downstream materialization.

**WF01-04 — Governance actions are inputs, not TVS certificates.** Independent review, approval, challenge and dispute records are associated with the exact claim version. TVS still owns verification.

**WF01-05 — Lifecycle gates are sequential.** The allowed claim lifecycle is DRAFT, VERIFIED, PUBLISHED, LOCKED. Publication and locking each have separate gates.

**WF01-06 — IEAN is an optional inbound branch.** External submissions remain in Administration's participant/request lifecycle until supported canonical Registry handoff is confirmed.

### Focused source register

- docs/guidebooks/domain-01-evidence-acquisition.md
- docs/guidebooks/domain-02-evidence-registry.md
- docs/guidebooks/domain-03-claim-operations.md
- docs/guidebooks/domain-08-administration.md
- backend/app/services/administration_v2/iean/README.md
- backend/app/services/administration_v2/iean/contracts.py

### Publication acceptance checklist

- [ ] Public asset contains only the marked customer article and matches the master exactly.
- [ ] Reader route is server-rendered and uses the shared guidebook article reader.
- [ ] Article distinguishes source connection, collection, Registry registration, claim materialization, governance, TVS verification and lifecycle.
- [ ] Evidence-first and claim-first entry paths are both described without implying a fixed mandatory ordering.
- [ ] TVS verification and claim lifecycle gates are described without inventing bypasses.
- [ ] IEAN submissions are not described as canonical Registry evidence until a supported handoff is confirmed.
