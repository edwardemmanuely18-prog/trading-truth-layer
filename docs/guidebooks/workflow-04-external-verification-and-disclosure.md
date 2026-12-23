# Workflow 04 — External Verification and Disclosure: Working Source

**Internal source-audit record — not part of the public guidebook.**  
**Source audit snapshot:** main at ada00f5e901f9c36cee7a6f4940c20f9e9d31d12.  
**Prepared:** 23 December 2026  
**Scope:** cross-domain workflow mapping for the institutional workflow guidebook family.

> **Internal audit qualification.** The article maps the repository's published domain-guidebook contracts and the implementation inventory at the stated source snapshot. It is not a live acceptance test of every workspace, source connection, entitlement, case, claim, event or recipient. The sequence describes a governed operating path and may contain optional branches. It does not guarantee that every step is available to every actor or customer workspace.

<!-- CUSTOMER_GUIDEBOOK_START -->

# Workflow 04 — External Verification and Disclosure

This workflow governs how selected institutional information moves from internal, source-owned TTL records to an external representation or an approved recipient. It connects Claim Operations, the Evidence Registry, Trust Intelligence, the Investigation Centre, Administration and the Public Trust Layer (PTL).

External verification, artifact integrity, publication approval and recipient authorization are different controls. A successful check in one area does not silently satisfy the others.

## 1. Purpose and choose the correct external path

Begin by deciding what the external audience needs to inspect and why. TTL supports several related but distinct paths:

| External use | Primary path | Key condition |
|---|---|---|
| Verify a public institutional claim | Claim Operations → TVS → PTL public verification | Exact claim version is LOCKED and visibility is PUBLIC, with its canonical verification record. |
| Inspect permitted claim evidence provenance | Evidence Registry → bounded PTL Evidence Transparency projection | The projection is limited to the exact eligible claim snapshot and allowed fields. |
| Review institutional trust context | Trust Intelligence → PTL Trust Intelligence Disclosure | The exact materialized assessment can be shown as an internal preview; disclosure approval remains separate. |
| Publish a supported institutional profile representation | Administration/source profile → PTL Publication Governance | Current policy is narrow and identity-only, with independent approvals and a valid publication decision. |
| Review an investigation report for external release | IIS report/disclosure handoff → PTL independent review | An IIS handoff or integrity check is not PTL publication. |
| Request information from an external reviewer or provider | Administration IEAN → supported canonical Registry handoff, where available | This is inbound evidence participation, not an external publication or public verification grant. |

Do not combine these paths into a generic “share” action. Confirm the source record, exact version, audience, purpose, permitted fields, approval requirements and intended channel.

## 2. Confirm claim verification and public eligibility

For a public claim verification path, Claim Operations remains the owner of the canonical claim and its lifecycle. The required sequence is DRAFT → VERIFIED → PUBLISHED → LOCKED. TVS owns the verification outcome for the exact claim version.

PTL's Public Claims directory reads only an exact claim version whose lifecycle is LOCKED and whose visibility is PUBLIC. It does not substitute another version, workspace or lifecycle state. The public verification gateway resolves the certificate reference through the canonical verification service and presents the supported public-safe information for that record.

A QR code is a locator for the canonical verification route. The QR image itself is not cryptographic proof. The verification result must be read with the claim's question, scope, evidence basis, methodology and limitations. It is not a guarantee of future performance, a recommendation or proof beyond the defined verification record.

A claim being visible internally, VERIFIED or PUBLISHED does not make it eligible for the public directory until the exact LOCKED/PUBLIC condition is satisfied.

## 3. Prepare a bounded evidence-transparency view

PTL Evidence Transparency is a read-only projection over the exact public claim snapshot and workspace-scoped Evidence Registry records. It can present permitted source attribution, registered type and version, observed relationship, selected timestamps, coverage context and available integrity references.

The projection is bounded. It does not expose raw evidence payloads or unrestricted provider identifiers. Full hashes and sensitive source identifiers are not exposed in the public transparency view.

Read the semantics carefully:

- Inclusion in the observed evidence scope does not mean that a record substantiates the claim.
- A provider attribution is recorded source context, not independent issuer authentication.
- A fingerprint concerns the defined registered representation; it does not establish source authority, completeness, factual truth or claim substantiation.
- Missing provenance or integrity information remains unavailable and must not be described as clean or verified.

Use the Evidence Registry when the underlying record needs inspection or correction. PTL does not become a second evidence-adjudication service.

## 4. Review Trust Intelligence disclosure separately

The Trust Intelligence Disclosure workspace presents a selected projection of an already-materialized canonical assessment associated with an exact LOCKED/PUBLIC claim version. The projected assessment must match the same workspace, claim and version.

This surface is an internal preview. It does not run Trust Intelligence synthesis, modify a canonical assessment, create publication approval, issue a recipient grant, create a PTL publication snapshot or enable external access.

If the exact canonical assessment is absent, mismatched or not established, PTL preserves that state. It does not reconstruct a new assessment from unrelated fields or substitute a different claim version. Trust Intelligence remains the assessment authority; PTL controls the disclosure path and audience-facing representation.

## 5. Prepare a profile publication under the current policy

Profile publication is a distinct governance workflow. The current profile-disclosure contract is deliberately narrow. It requires an active subject, a current source profile version and an integrity-valid source snapshot containing only the supported identity section. The display name is mandatory; only the allowlisted identity fields can be included.

The current policy does not support external disclosure of Account profiles or a generic PUBLIC or unrestricted external recipient class. It does not mean that the broader profile model or every relationship, ownership record, claim, verification, evidence item, Trust Intelligence state or internal artifact can be published.

PTL evaluates eligibility, constructs the bounded disclosure projection, records permitted and redacted fields, and binds the projection to the exact publication version, source snapshot and policy. A profile draft or disclosure preview is not a publication decision.

## 6. Record independent publication approvals

After a valid disclosure snapshot is prepared, the profile publication proceeds through submission, institutional attestation and TTL publication approval. The creator cannot approve their own publication, and one person cannot satisfy both independent approval stages.

Approval is bound to the exact publication version and disclosure snapshot. Each decision requires its governed rationale. A rejection is retained as an immutable decision; a new revision is required before approval is requested again.

A publication decision also has a validity period. A published representation can later be suspended, withdrawn, expire or enter revalidation. A changed source profile can make an earlier publication ineligible for a new grant until the source is current and the required checks have passed.

## 7. Review investigation-report handoffs

IIS can assemble an internal report from the governed case record and exact source versions, verify the artifact against its recorded identity and integrity information, and prepare a disclosure projection for a permitted audience. The handoff to PTL is a distinct governance event.

PTL reviews the eligible redacted disclosure projection, exact report version, source references, integrity information, approval quorum and handoff history. An IIS handoff does not itself publish the report. IIS does not publish the report or declare it publicly released.

A generated PDF or integrity-verified artifact is not distribution authority. Follow the PTL decision and recipient controls before treating the report as an externally approved representation.

## 8. Verify recipients and issue time-bounded access

The Recipient Registry identifies and verifies eligible recipients. A new workspace association begins in PENDING VERIFICATION. Verification requires an eligible independent actor and canonical Evidence Registry support for the recipient's legal identity where the policy requires it. Entering a name or creating a registration is not verification.

Recipient grants can be issued only for a currently published and valid publication and the matching disclosure snapshot, audience and purpose. The recipient registration must be verified when required. Grants are time-bounded and cannot outlast the publication's validity; they remain subject to access and revocation controls.

The current policy supports defined audience-and-purpose combinations. Do not substitute a free-form identity, URL or unverified recipient reference for an eligible recipient and purpose. Publication approval does not authorize every recipient, purpose or channel.

## 9. Suspend, withdraw, expire and revalidate

Publication and recipient access have separate states. Review publication validity, source-version currency, suspension, withdrawal, expiry and any revalidation requirement before relying on a representation.

A publication may be withdrawn or suspended through its governed process. A recipient grant may be revoked or expire under its own controls. Ending one grant does not automatically rewrite the source claim or evidence record. Correct the source in its owner domain and use the relevant PTL governance route to update or withdraw the external representation.

If a source version changes, do not continue to rely on an old disclosure snapshot as though it represented the current source. Re-evaluate eligibility and create a new version or snapshot through the supported process.

## 10. Keep inbound external evidence participation separate

IEAN is an inbound participation workflow owned by Administration. It registers external participants, creates claim-version-scoped evidence requests, issues short-lived invitations and receives submissions through a controlled external session.

An invitation is specific to its participant and request; it is not general workspace membership and does not grant browsing access to unrelated claims. Submissions pass through preservation and pre-canonicalization assurance, which can pass, fail or require review.

A successful IEAN assurance check does not itself create canonical Registry evidence, a TVS verification result, a claim approval or an external disclosure. The Evidence Registry remains the canonical evidence authority. Where the downstream contract does not support a submission class, the handoff remains pending or unavailable rather than fabricating a record.

## 11. Status interpretation and exception handling

| Status or condition | Correct interpretation |
|---|---|
| Internal preview | Prepared for review; not published or externally accessible. |
| Claim not LOCKED/PUBLIC | Not eligible for the public claim directory. |
| Canonical verification unavailable | Do not fabricate or substitute a certificate or result. |
| Trust Intelligence snapshot missing or mismatched | Not established for this exact claim version. |
| Profile source not current or integrity-valid | Publication eligibility is not established. |
| Publication awaiting either independent approval | Not approved for release. |
| Recipient PENDING VERIFICATION | Not yet an eligible verified recipient. |
| Publication expired, suspended or withdrawn | Do not treat earlier approval as current access authority. |
| IIS report handoff received | PTL review remains necessary; it is not publication. |
| IEAN submission assured but downstream class unsupported | Retain the handoff as pending or unavailable; do not claim canonical registration. |

## 12. Ownership, evidence rights and responsible external use

Claim Operations owns claim definition and lifecycle; TVS owns claim verification; Evidence Registry owns canonical evidence and provenance; Trust Intelligence owns institutional synthesis; IIS owns investigation records and report generation; Administration owns IEAN external-participant records; and PTL owns the controlled external representation, publication governance and recipient grants.

Before an external representation is relied upon, confirm the exact source version, claim or report identity, permitted disclosure fields, audience, purpose, independent approvals, recipient verification, publication validity and revocation status. Preserve unavailable and redacted information as a limitation. Never present a preview, artifact-integrity check, internal approval or submitted handoff as a completed public release.

External verification and disclosure is a controlled boundary between source-owned institutional records and an authorized audience. It is not a blanket export, a shortcut around source ownership or a guarantee that every underlying statement is true.

<!-- CUSTOMER_GUIDEBOOK_END -->

## Internal reviewer appendix — source mapping and acceptance

### Source mapping findings

**WF04-01 — External paths are not one generic sharing workflow.** Public claim verification, evidence transparency, TI disclosure, profile publication, IIS report handoff and recipient grants have separate source identities and gates.

**WF04-02 — Public claim eligibility is exact.** PTL's public claim directory requires the exact claim version to be LOCKED and visibility PUBLIC; canonical TVS verification remains source-owned.

**WF04-03 — Evidence transparency is bounded and read-only.** It exposes permitted provenance projection fields, not raw evidence payloads or unrestricted identifiers; inclusion does not mean substantiation.

**WF04-04 — TI disclosure is an internal preview.** It reads an already-materialized assessment for the exact claim version and does not create synthesis or publication approval.

**WF04-05 — Profile publication is identity-only under current policy.** Active/current/integrity-valid source and exact allowlisted identity fields are required; account profiles and generic PUBLIC recipients are not supported by the current contract.

**WF04-06 — Publication approvals are independent and version-bound.** Institutional attestation and TTL publication approval are separate; one actor cannot fulfil both stages and the creator cannot approve their own publication.

**WF04-07 — Recipient verification and grants are separate.** Recipient identity begins PENDING VERIFICATION. Grants are bound to published version, snapshot, audience, purpose and validity.

**WF04-08 — IIS handoff is not PTL publication.** PTL performs its own independent review of report disclosure.

**WF04-09 — IEAN is inbound, not outbound disclosure.** External participants submit within a claim-scoped request; unsupported canonical evidence handoffs remain pending or unavailable.

### Focused source register

- docs/guidebooks/domain-02-evidence-registry.md
- docs/guidebooks/domain-03-claim-operations.md
- docs/guidebooks/domain-05-trust-intelligence.md
- docs/guidebooks/domain-06-investigation-centre.md
- docs/guidebooks/domain-07-public-trust-layer.md
- docs/guidebooks/domain-08-administration.md
- backend/app/services/public_trust_layer_v2/services/public_claims_service.py
- backend/app/services/public_trust_layer_v2/services/publication_governance_service.py
- backend/app/services/public_trust_layer_v2/services/evidence_transparency_service.py
- backend/app/services/public_trust_layer_v2/services/trust_intelligence_disclosure_service.py
- backend/app/services/public_trust_layer_v2/services/investigation_disclosure_handoff_service.py

### Publication acceptance checklist

- [ ] Public asset contains only the marked customer article and matches the master exactly.
- [ ] Article separates public claim verification, evidence transparency, TI disclosure, profile publication, IIS report handoff, recipient grants and inbound IEAN.
- [ ] Exact LOCKED/PUBLIC claim eligibility and canonical TVS verification are stated.
- [ ] Current identity-only profile disclosure limits and two-stage independent approval are stated.
- [ ] Recipient verification, time-bounded grants, withdrawal and source-version currency are stated.
- [ ] IEAN is explicitly separated from external publication and unsupported Registry handoff is fail-closed.
