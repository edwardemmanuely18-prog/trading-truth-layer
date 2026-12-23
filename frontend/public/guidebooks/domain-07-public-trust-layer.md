# Domain 07 — Public Trust Layer

The Public Trust Layer (PTL) governs how selected, source-owned institutional information is presented, disclosed, verified and made available to approved audiences outside its originating workflow. It connects public-facing representations to the canonical claims, evidence, verification outcomes, Trust Intelligence assessments, market context and investigation records maintained by their responsible TTL domains.

PTL is a controlled presentation and disclosure layer. It does not become the owner of the records it presents, and a workspace preview, generated artifact, disclosure snapshot or approval request is not automatically a public release.

## 1. What the Public Trust Layer does

PTL helps an institution prepare and govern external representations of its profile and supported records. It provides workspace tools for institutional and strategy profiles, public claim and verification records, bounded evidence transparency, Trust Intelligence disclosure review, historical profile intelligence, investigation disclosure handoffs, reports and artifacts, and publication and recipient governance.

The purpose is to make a representation traceable to an exact source, version, disclosure scope and decision history. A reader should be able to distinguish what the source system recorded, what PTL is presenting, which fields or sections were disclosed, which limitations remain, and whether a publication or access grant is currently authorized.

PTL does not independently verify a claim, create canonical evidence, recalculate Trust Intelligence, produce market observations, validate an investigation finding, or authorize its own publication. Those responsibilities remain with the source-owning TTL domain or the separate publication approval workflow.

The words “public”, “published”, “verified”, “approved” and “available” describe different states. Read each one in the context of the exact claim, artifact, publication version, audience and verification reference.

## 2. How PTL fits into Trading Truth Layer

PTL consumes governed references and projections from other TTL domains. The source owner remains authoritative for its record.

| Source domain or system | What it owns | PTL's relationship |
|---|---|---|
| Evidence Acquisition and Institutional Evidence Connectivity | Source connections, acquisition authorization and acquisition execution. | PTL can use eligible institutional profile and source context; it does not replace the acquisition workflow. |
| Evidence Registry | Canonical evidence identity, version, lifecycle, lineage and integrity references. | PTL presents a bounded provenance view and links to exact registered records; it does not store a second evidence copy or declare a fingerprint to prove truth. |
| Claim Operations and the Trading Verification System (TVS) | Canonical claim versions, lifecycle, visibility, verification decisions and certificates. | PTL reads eligible claim versions and the exact verification context. It does not create a second claim or replace a TVS result. |
| Trust Intelligence | Canonical institutional and claim-scoped assessment state, methodology, confidence, coverage, history and limitations. | PTL can present a permitted, exact-version disclosure projection; it does not calculate or approve the assessment. |
| Market Environment | Governed market sources, observations, analytics and market-context snapshots. | PTL may present claim-scoped historical market context from the source-owned projection. |
| Investigation Centre (IIS) | Case mandate, scope, evidence links, findings, conclusions, reports and case decisions. | PTL reviews eligible investigation disclosure handoffs and applies its own publication controls. |
| Public Trust Layer | External-facing projections, disclosure scope, recipient and audience governance, publication lifecycle and supported public verification entry points. | PTL governs the representation and access decision without taking ownership of the underlying source records. |

A source reference is not a new source determination. If an upstream record is unavailable, stale, mismatched or unresolved, PTL must preserve that limitation rather than filling the gap with an inferred result.

## 3. Where to work in PTL

The workspace has eight specialist areas. Each has its own page-access control, and the relevant operation can have additional actor, purpose, source, audience, approval, recipient and artifact requirements.

| Workspace | What it is for |
|---|---|
| **Fund / Institution & Strategy Profile** | Maintain supported institution, fund, strategy and account profile subjects, their eligible profile information and governed relationships. |
| **Public Claims & Verification Records** | Browse exact canonical claim versions eligible for the LOCKED/PUBLIC directory and inspect their claim, evidence and TVS verification context. |
| **Evidence Transparency & Provenance** | Review a bounded summary of evidence associated with an exact public claim version, including permitted source, lineage and integrity references. |
| **Trust Intelligence Disclosure** | Inspect the already-materialized canonical Trust Intelligence projection for an exact claim version and its limitations. |
| **Historical Profile Intelligence** | Review claim-scoped historical context and source-owned capital, drawdown and market-related observations where available. |
| **Investigation Disclosure Handoffs** | Review eligible IIS report handoffs, their redacted disclosure projection, approval quorum and integrity context before PTL's independent publication review. |
| **Institutional Reports, Certificates & Evidence Packages** | Generate and inspect supported internal artifacts from exact canonical sources, and assemble selected existing artifacts into a versioned package. |
| **Publication, Sharing & Disclosure Governance** | Review publication eligibility, disclosure snapshots, audience and purpose, approvals, lifecycle history, recipient registrations and time-bounded access grants. |

The home page is a navigation and portfolio overview, not a single permission grant. A page being visible does not authorize every action on that page. Some work areas can be unavailable because of role, plan entitlement, source availability or a separate action rule.

## 4. Build and maintain an institutional profile

A profile subject is a workspace record used to organize the identity and supported information for an institution, fund, strategy or account. The profile workspace supports draft preparation, subject status, configuration, relationships and selected ownership-structure information.

Profile sections are controlled by subject type. Institution and fund profiles can organize identity, ownership and structure, leadership and personnel, governance, operational arrangements, investment operations, claims and representations, institutional assessment and historical development. Strategy profiles have their own strategy, mandate, process, team, risk, performance and historical context sections. Account subjects have a separate account-identity scope.

Profile content is a working representation, not proof that every section is sourced, verified, approved or externally disclosable. Subject activation is a lifecycle change only. It does not create a publication, recipient grant, disclosure snapshot or external-access entitlement.

Relationships are directional and effective-dated. For example, an institution may manage a fund or strategy, and a fund may have a strategy. A relationship should be interpreted according to its recorded type and effective period; the existence of a profile link does not establish ownership, control or current authority beyond what its source supports.

The current profile publication contract is narrower than the full workspace profile model. External profile disclosure is limited to an allowlisted identity projection, such as display name, legal name, jurisdiction, website and description. It does not currently make the complete profile, its relationships, ownership structure, claims, verification, evidence, Trust Intelligence or internal artifacts externally available. Account-profile external disclosure is not supported by the current contract.

## 5. Read Public Claims & Verification Records

PTL's Public Claims area reads canonical Claim Operations records. The directory is restricted to an exact claim version whose lifecycle is LOCKED and whose visibility is PUBLIC. A different lifecycle state, visibility state, workspace or version is not substituted.

A claim record can present its identity, purpose, institutional question, lifecycle, version, observed evidence basis, verification state and available claim-intelligence context. The detail view should be read with the source snapshot identity and its current or historical status. If the exact source projection or verification record is unavailable, PTL reports that availability rather than fabricating a certificate or verification result.

The public verification gateway resolves a certificate reference against the canonical public-verification service. It presents the claim-specific verification record and supported public-safe context for that exact eligible record. Where a separate artifact-integrity proof is available, its verification state is shown separately from the TVS claim verification state. Absence of an artifact proof must not be presented as a verified document signature.

A QR code is a locator that helps a reader reach the canonical verification route. The QR image itself is not cryptographic proof. A verification result is also not a guarantee of future performance, a recommendation, an assurance that every underlying source is complete, or a substitute for examining the claim's scope, evidence basis, methodology and limitations.

An existing LOCKED/PUBLIC claim version does not automatically create an institutional profile publication, Trust Intelligence disclosure approval, audience grant or recipient entitlement. Those are separate PTL governance decisions.

## 6. Understand Evidence Transparency & Provenance

Evidence Transparency is a bounded read-only projection over the exact public claim snapshot and workspace-scoped Evidence Registry records. It is designed to show permitted evidence origin, registered type and version, source attribution, observed relationship, selected timestamps and available integrity references without exposing raw evidence payloads or unrestricted provider identifiers.

The projection may show an evidence count, coverage values, evidence types, source attribution, lineage context and a shortened integrity fingerprint when the canonical Registry record provides a supported hash. It withholds full evidence hashes and sensitive source identifiers in this view.

The semantic limits matter:

- Inclusion in a claim's observed evidence scope does not mean that the record proves or substantiates the claim.
- A provider attribution identifies recorded source context; it does not independently authenticate the issuer.
- A content or payload fingerprint identifies the defined registered representation; it does not establish issuer authenticity, evidence completeness, claim substantiation or factual truth.
- A record version does not create a complete predecessor/successor history where the Registry model has not supplied one.
- Missing provenance or integrity information remains unavailable; it must not be described as clean or verified.

Use the Evidence Registry for canonical evidence inspection, lifecycle and source corrections. PTL's transparency view is an audience-bounded presentation, not a new evidence adjudication or verification service.

## 7. Review Trust Intelligence Disclosure

The Trust Intelligence Disclosure workspace presents a selected projection of the already-materialized canonical Trust Intelligence assessment associated with an exact LOCKED/PUBLIC claim version.

The projection checks that the assessment belongs to the same workspace, claim and version. It can present canonical state, methodology and snapshot identity, selected pillar states, coverage context, history, material-change context, temporal limitations and the disclosure status returned by the source.

This workspace is an internal preview. It does not invoke Trust Intelligence synthesis, modify an assessment, create a disclosure approval, issue an audience grant, create a PTL publication snapshot or enable external access. Scores, bands, confidence dimensions and unapproved signals remain subject to the separate publication governance controls.

If the exact canonical Trust Intelligence snapshot is absent, mismatched or not established, PTL does not reconstruct the assessment from other fields or substitute a different claim version. The result remains unavailable or not established, with its limitation visible.

Trust Intelligence remains the assessment authority. PTL is responsible for the governed disclosure path and the precise audience-facing representation.

## 8. Review Historical Profile Intelligence

Historical Profile Intelligence provides claim-scoped historical context from supported source projections. Depending on the exact claim version and available data, the view may include historical market context, capital or equity series, drawdown observations, selected timestamps and related methodology or source limitations.

A historical view must retain its scope and time basis. Confirm which claim and version it refers to, the observation period, the applicable source snapshot, the meaning of each series and whether the values are observed, derived or unavailable. Do not assume that two series are comparable merely because they appear on the same page.

Historical context is not a new performance calculation or a prediction. PTL does not replace the source-owned market observations, trading performance calculations or canonical claim snapshot. A missing or incomplete history remains a limitation, not a zero value or evidence that no event occurred.

## 9. Review Investigation Disclosure Handoffs

The Investigation Disclosure Handoffs workspace receives selected report handoffs from IIS for a separate PTL review. The handoff is constrained to its governed recipient, purpose and delivery channel. PTL reviews the eligible redacted disclosure projection and its exact report version, source references, integrity information, approval quorum and handoff event history.

A handoff is not itself a publication. IIS does not publish the report; the investigation report may have been internally approved, assembled and disclosed for a permitted audience, but PTL still performs its own independent publication review. An integrity-verified preview confirms the defined artifact and disclosure references under the applicable checks; it does not mean that the report has been publicly released or that all underlying investigative statements are independently proven.

Do not copy a restricted investigation report into a public channel or treat an IIS delivery receipt as PTL publication approval. Follow the handoff record and the separate PTL decision before any further external representation.

## 10. Generate Reports, Certificates & Evidence Packages

The Reports, Certificates & Evidence Packages workspace creates supported artifacts from exact canonical claim versions, source snapshots or accepted investigation handoffs.

Supported artifact types include claim-specific verification certificates where an addressable canonical TVS certificate exists, institutional claim reports, allocator due-diligence reports, eligible investigation report projections and versioned evidence bundles assembled from selected existing artifacts.

Artifact generation binds the output to the source claim or report version and its relevant source snapshot. The resulting artifact has its own version, identity, provenance and integrity information. Verification checks the defined artifact representation against its recorded integrity reference. It does not re-run claim verification, establish the truth of every included statement or authorize distribution.

The current Reports workspace is an internal preview and artifact-management surface. It does not provide a publish action, public share link, recipient grant or external delivery action. A generated PDF, certificate or evidence package must not be described as published simply because it exists or its integrity check passed.

A certificate cannot be generated as a canonical TVS certificate when the selected claim version has no addressable TVS certificate. The workspace should block that operation rather than create a substitute certificate.

## 11. Govern Publication, Disclosure & Sharing

Publication Governance controls the separate lifecycle of an external profile representation. The workflow begins with an internal draft and a current source snapshot. PTL evaluates eligibility, constructs a bounded disclosure projection, records its permitted and redacted fields, and binds that projection to the exact publication version, source snapshot and policy.

The current profile-disclosure contract is deliberately narrow:

- The subject must be active and its source profile version must still be current.
- The current source snapshot must pass its integrity check and contain only the supported identity section.
- Only the allowlisted identity fields may be included; the display name is mandatory.
- Non-identity profile source projections must not be assumed to be externally materialized.
- Account-profile external disclosure is not supported by the current contract.
- The current profile policy does not support a generic PUBLIC or unrestricted external recipient class.

After a disclosure snapshot is prepared, the publication proceeds through submission, institutional attestation and TTL publication approval. The creator cannot approve their own publication, and one person cannot satisfy both independent approval stages. Approval is bound to the exact publication version and disclosure snapshot. A rejection is retained as an immutable decision and requires a new revision before approval is sought again.

A publication decision has a reason and validity period. Published representations can be suspended, withdrawn, expired or placed into revalidation through their governed lifecycle. A changed profile version can make an existing publication ineligible for a new recipient grant until its source is current again.

A published profile and its recipient access grants are separate controls. Publication approval does not automatically authorize every recipient, purpose or channel.

## 12. Recipient Registry, access grants and responsible use

The Recipient Registry is used by the governance workflow to identify and verify eligible recipients. A new workspace association begins in PENDING VERIFICATION. Verification requires an eligible independent actor and canonical Evidence Registry support for the recipient's legal identity; it is not completed merely by entering a name or creating a registration.

Recipient grants are issued only for a currently published, valid publication and the matching disclosure snapshot, audience and purpose. The recipient registration must be verified where the policy requires it. Grants are time-bounded, cannot outlast the publication's validity, and remain subject to the relevant access and revocation controls.

The current policy supports defined audience-and-purpose combinations, including allocator due diligence, regulatory request, independent audit, management response and internal oversight. A recipient identity or purpose outside the supported policy is not accepted by substituting a free-form name, URL or unverified reference.

For reliable use:

- Confirm the exact subject, claim, report or artifact version before reviewing its representation.
- Follow the source-owning domain when an underlying record needs correction or verification.
- Distinguish claim visibility from profile publication, TI disclosure approval, recipient authorization and artifact-integrity status.
- Read the audience, purpose, permitted fields, redactions, source references and limitations before relying on a disclosure.
- Treat previews, pending approvals, unverified recipients and unavailable projections as non-published or not established.
- Use only authorized recipients and the purpose recorded in the grant.
- Recheck publication validity, suspension, withdrawal, expiry and source-version currency before relying on access.
- Do not describe a PTL representation as a guarantee, investment recommendation, legal opinion or proof beyond the exact source and integrity checks it reports.

PTL is the controlled boundary between source-owned institutional records and approved external representations. Its reliability depends on preserving exact source identity, disclosure scope, independent decisions, recipient identity, purpose, validity and the limitations visible to the reader.