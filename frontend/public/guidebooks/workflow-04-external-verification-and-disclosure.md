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