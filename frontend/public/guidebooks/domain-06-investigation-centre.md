# Domain 06 — Investigation Centre

The Investigation Centre is Trading Truth Layer's governed case-management and investigative workflow. It helps authorized teams receive concerns, decide whether a matter should become an investigation, establish the authority and permitted scope, coordinate evidence, reconstruct relevant events, document analysis, review findings and conclusions, manage corrective actions, and control reporting and closure.

The Centre is designed to preserve the basis and history of investigative work. A case record is not, by itself, permission to investigate; an evidence link is not a finding; and a generated report is not automatically approved for external release.

## 1. What the Investigation Centre does

The Investigation Centre implements the Institutional Investigation System (IIS). IIS organizes investigative work around a controlled case record, with defined authority, approved scope, assigned responsibilities, evidence lineage, temporal context, analysis, independent review, action management and reporting controls.

Use it when an institution needs to examine a referred concern or a possible discrepancy through a traceable process. The Centre records what was referred, what was accepted for investigation, who was authorized to act, which questions and activities were approved, what records were considered, how conclusions were reached, what remains unresolved, and what actions or reports followed.

IIS does not replace the systems that own the underlying records. Evidence Registry remains the owner of canonical evidence records; Claim Operations and its verification and intelligence services remain the owners of claim lifecycle and verification outcomes; specialist analytics and performance systems remain the owners of their calculations; Market Environment remains the owner of market observations and market-context snapshots. IIS consumes exact references and governed context from those systems.

The Investigation Centre is a workflow and governance system. It is not a universal source of truth, an automatic verification engine, a substitute for legal or professional judgment, or an automatic determination of misconduct or causation.

## 2. How IIS fits into Trading Truth Layer

IIS coordinates work across the other TTL domains while keeping their responsibilities distinct.

| Product area or system | Relationship to an investigation |
|---|---|
| Evidence Acquisition and Institutional Evidence Connectivity | Provide approved source connections and acquisition workflows. IIS can prepare an acquisition request through the owning connectivity workflow; it does not replace that workflow's source and execution controls. |
| Evidence Registry | Owns canonical evidence identity, version, lifecycle and integrity references. IIS links to exact registered records rather than creating a second evidence store. |
| Claim Operations and Claim Intelligence | Own canonical claims, versions, evidence questions, verification and claim-intelligence projections. IIS may consume a specific claim snapshot as investigative context, but it does not recalculate or replace those determinations. |
| Market Environment | Owns market observations and market-context snapshots. IIS may reference eligible source versions and snapshots in an investigation's analysis and temporal reconstruction. |
| Trust Intelligence | May supply an institutional signal or referral context. That signal does not automatically create a case, finding or conclusion. |
| Public Trust Layer | Owns the separate authority for public-facing publication. IIS report approval or a disclosure projection does not itself authorize public publication. |
| Investigation Centre (IIS) | Owns the investigation case workflow, its mandate and scope records, assignments, case events, investigative workpapers, findings, actions, report lifecycle and closure records. |

The owning source system remains authoritative for its own data. IIS records the exact references and context needed to explain how those sources were used in a particular investigation.

## 3. Understand the case lifecycle

An investigation follows a sequence of distinct gates. The precise status shown on a case depends on its recorded decisions and current workflow state.

1. **Referral and intake.** A concern is submitted with its source context, known limitations and relevant subject references.
2. **Triage.** An authorized person assesses the referral and records whether it should be accepted, declined, deferred or handled through another governed route. Intake registration alone does not create an investigation case.
3. **Case registration.** An accepted matter becomes a case record. Registration records the matter; it does not authorize investigative activity.
4. **Authority and jurisdiction.** The case's mandate, jurisdiction and permitted activities are established and independently decided.
5. **Scope and planning.** The team defines the included subjects, time period, investigative objectives, questions, hypotheses, assessment criteria and workplan.
6. **Governance and assignment.** Eligible personnel receive case-specific roles, action permissions and clearance. Conflicts are declared and reviewed.
7. **Controlled investigation.** Evidence requirements and preservation, temporal reconstruction, analysis, findings and conclusions proceed within the currently approved scope and authorized assignments.
8. **Independent review, reporting and closure.** Findings, conclusions, actions and reports pass their respective review gates. Closure requires a readiness assessment, an independent decision and a preserved final snapshot. A closed case can only be reopened through a separate governed trigger and decision.

A status such as AUTHORIZED or ACTIVE_INVESTIGATION must be read alongside the authority package, approved scope, current workplan, assignment and action permissions. No single status substitutes for those records.

## 4. IIS-01 — Intake & Triage

Intake records a concern before the organization decides whether to open a formal investigation. A referral may relate to an institution, manager, fund, strategy, account, portfolio, claim, provider, market or another supported canonical subject.

The intake record can capture the concern category, reason for referral, subject reference, reporting context, initial questions, known evidence limitations and any available source or connection context. Where a subject belongs to another TTL domain, IIS uses that domain's authoritative resolution rather than treating a syntactically valid identifier as proof that the subject exists.

Triage is a separate, authorized decision. The triage record preserves the rationale and outcome. An accepted matter can create an investigation case and retain the originating intake and referral references. A declined, deferred or returned matter remains an intake outcome; it is not silently converted into an investigation.

When preparing a referral or intake, describe what is known, what is alleged or observed, the relevant period, the affected subject and what remains uncertain. Distinguish a reported concern from an established fact.

## 5. IIS-02 — Authority, Scope & Planning

Authority Planning establishes why the investigation may proceed and what it may do. The authority package records the mandate, jurisdiction assessments and permitted activities. A jurisdiction included in the case scope must be explicitly determined to be in scope, and the proposed activities must remain within the mandate.

Scope is a controlled, versioned boundary. It identifies the included subjects, jurisdictions and investigation time window, together with the limitations and permitted activities. An amendment must remain within the authority mandate and passes its own submission and decision process. Work performed under an earlier approved version should not be silently treated as authorized under a later scope.

Planning translates the approved mandate and scope into investigative objectives, questions, hypotheses, assessment criteria, methodology procedures and a workplan. Assessment criteria and workplans have their own review and decision stages. The current approved workplan is the operative plan for governed analysis and investigative activity.

An authority package, scope amendment or workplan in draft or under review is not an approval. Case registration, creation of questions or preparation of a plan does not authorize the team to commence investigative work. Follow the recorded decision and commencement controls before acting.

## 6. IIS-03 — Case Governance & Access

Case governance controls who may see and act on a particular investigation. Access is evaluated against the authenticated principal, current case assignment, role, permitted action, case classification and clearance, the subject or claim boundary, conflict status and the stated purpose for accessing the case.

Workspace membership alone does not grant access to every investigation. A user may be able to enter a workspace but still be denied access to a specific case or action. Access decisions are enforced at the service boundary and recorded for audit; a button or page being visible is not proof that an operation is authorized.

Assignments define the case role and permitted actions, with applicable scope and effective dates. Conflict declarations are separately reviewed. A conflict may require recusal or another governed decision. Elevated approval, administration and export actions have their own permission requirements.

The Investigation Centre also asks the user to state an access purpose. This explains the reason for the current case access; it does not create an assignment, increase clearance, resolve a conflict or grant a capability.

Respect the case classification and use case-specific assignments. Do not share case records outside the authorized group or try to reach a restricted operation by bypassing the page or workflow gate.

## 7. IIS-04 — Evidence Coordination & Preservation

Evidence Coordination converts approved investigative questions and hypotheses into bounded evidence requirements. A requirement identifies the requested record types, purpose, relevance and permitted subjects, jurisdictions and time window. Its scope must remain a subset of the currently approved investigation scope.

Evidence is linked through canonical Evidence Registry references. IIS records the exact evidence identifier and version, relationship to the requirement or investigative record, relevance rationale and available source and independence context. Relationships can explain whether a record supports, contradicts, derives from or limits a proposition. A link does not, on its own, establish the truth of the proposition.

Where additional records must be acquired, IIS can prepare a request through the owning Institutional Evidence Connectivity workflow. The connectivity system remains responsible for its source authorization, acquisition route and execution. Preparing a request is not proof that acquisition completed or that resulting evidence has been registered.

Preservation records capture the relevant preservation request and its recorded or verified state. A request, a recorded action and verified preservation are distinct outcomes. Where preservation was not applied, released or cannot be verified, retain that limitation in the case record.

Derived investigative artifacts have a separate approval and registration process. They should not be treated as canonical Registry evidence until the required registration workflow confirms the resulting record. Keep raw source material and canonical evidence in their owning systems; IIS retains the governed links and investigative context.

## 8. IIS-05 — Temporal Reconstruction

Temporal Reconstruction helps investigators understand what happened, when it happened, what information was available, and what the institution could have known at a defined point in time.

Keep distinct time concepts separate: event occurrence, source publication or release, institutional acquisition, evidence registration and the time a record was linked or used in the investigation. A source statement that an event occurred on a date does not prove that the information was publicly available or known to the institution at that same time.

The temporal registers can organize event chronology, evidence availability and lifecycle, strategy lifecycle phases, episode windows, reconstruction records and historical replays. Date-only information is not silently converted into a precise intraday timestamp. Timezone and time precision remain part of the recorded basis.

A reconstruction should identify whether it is observed, inferred, estimated, reconstructed or unresolved. Inference requires its assumptions and limitations to be recorded. A historical replay must use the selected cutoff, time granularity, timezone and knowledge basis; records that were not yet available or whose timing cannot be established must remain excluded or unresolved as appropriate.

Chronological association does not establish causation. A reconstructed timeline is an evidence-based temporal view, not proof that one event caused another or that every event in the period has been observed.

## 9. IIS-06 — Investigative Analysis

Investigative Analysis organizes workpapers, source discrepancies, hypothesis examinations and references to specialist analytical outputs. The available analytical views cover market environment, strategy and portfolio exposures, financing and liquidity, observed events, outcomes, and evidence and claim context.

A workpaper records its objective, exact approved methodology and version, relevant evidence links, scope and source references. The methodology must match a procedure in the current approved workplan. Workpapers progress through their own lifecycle, including draft, submission, review, return or supersession.

A discrepancy record identifies the difference under examination, its source references, materiality context and alternative explanations where relevant. Hypothesis examination records whether the available material supports, contradicts, mixes or leaves the hypothesis inconclusive or not tested. These analytical assessment states are not substitutes for formal findings.

When IIS references results from Trading Performance, Data Analytics, the Trading Verification System, Market Environment, the Evidence Registry or a governed claim snapshot, it preserves the owning source and version lineage. The reference is not an instruction to recalculate the source result or copy an unrestricted metric or raw provider payload into the workpaper.

Claim Intelligence is also a source-owned projection. IIS may review or pin the exact claim snapshot and explicitly assess relevant handoff signals. Those signals do not automatically create an investigation, evidence acquisition request, hypothesis, finding or conclusion.

## 10. IIS-07 — Findings, Conclusions & Actions

A finding records an evidence-supported proposition within the approved investigation scope. It identifies the subject, statement, criteria, exact scope version, supporting or contradicting evidence relationships, evidence condition, epistemic support, outcome and materiality assessment.

Finding outcomes include established within scope, partially established, not established, inconclusive and unable to assess. These describe what the investigation established within its scope. They are not Claim Operations lifecycle states and are not TVS verification verdicts.

A conclusion is a separate reasoned assessment that refers to exact finding versions and explains its basis. Findings and conclusions have their own version history and workflow status. Draft, under-review, approved, superseded or withdrawn describes workflow state; it must not be confused with the substantive outcome.

Independent review and decision controls allow eligible reviewers to challenge, return, recommend or approve records under the applicable separation-of-duties rules. The author or requester cannot bypass an independent review requirement. A finding or conclusion is not treated as approved merely because it has been submitted.

Recommendations translate approved investigative results or an approved workplan objective into proposed management action. A recommendation identifies its rationale, priority, responsible party and required outcome. Management records a separate response such as accept, reject, modify, defer or refer.

Corrective actions are tracked through accountable ownership, due dates, milestones and progress. A status reported by an action owner is not independent validation that the action is complete or that the underlying issue is resolved. The designated internal action owner submits completion evidence; an eligible independent validator assesses that submission, and issue resolution is recorded through its own assessment. Completion, validation and resolution remain separate states.

## 11. IIS-08 — Reporting, Disclosure & Closure

Reporting assembles an investigation report from the governed case record and exact source versions. Report versions, contracts, source snapshots, assembled documents and rendered PDF artifacts retain their own identities and integrity references. A new report version is a new controlled version, not an overwrite of a previously approved report.

The current report-generation workflow produces internal reviewer or management reports. It binds the generated document and PDF to the exact report version and source snapshot, records the artifact hash and size, and supports an artifact-verification operation. Verification checks the stored artifact against its recorded identity and integrity information; it does not grant permission to distribute the report.

Disclosure is a separate, immutable audience projection created from an internally approved report version. It records the selected audience, disclosure layer, redaction manifest and governing policy. A disclosure projection is not a public report and does not carry publication authority.

Distribution has its own recipient identity, purpose, channel, approval and handoff controls. The governed process requires distinct approvers. A handoff receipt is evidence of a recorded handoff, not necessarily independent confirmation of the receiving system's actions. A Public Trust Layer publication handoff remains subject to PTL's independent review; IIS does not publish the report or declare it publicly released.

Closure begins with a readiness assessment. It checks the case state, authority and scope, findings and conclusions, report approval and generation, outstanding actions and other required records. A closure request is reviewed independently; the requester cannot approve their own closure. An approved closure preserves a final snapshot of the case and its governed records.

Closure dispositions include resolved, closed with outstanding actions, referred, deferred or cancelled. Where actions remain open, the case must retain explicit ownership and due-date treatment. Reopening is a separate request and decision that must cite a governed trigger, such as material new evidence, corrected records, changed scope or a failed action. A previously closed case is not reopened merely by changing its status field.

## 12. Access, provenance and responsible use

The Investigation Centre is a governed workspace capability. The parent IIS feature, specialist page entitlements, API capabilities, case assignments and elevated permissions may all apply. A user may therefore see a page but lack permission to inspect a case, or be able to read a register but not perform an approval, export or administration action.

Use the following practices:

- Confirm that the workspace, case reference and canonical subject are the ones intended.
- Read the referral and intake context before relying on a case summary.
- Confirm the current approved mandate, jurisdiction, scope version and workplan before investigative activity.
- Check your case assignment, permitted action, clearance, conflicts and access purpose.
- Link evidence by exact Registry identity and version; preserve relevance, independence and preservation limitations.
- Distinguish event time from source availability and institutional acquisition time.
- Use the approved workplan methodology and retain its exact version in each workpaper.
- Distinguish analytical hypotheses, investigative findings, conclusions, management responses, action completion evidence and independent resolution decisions.
- Verify the exact report artifact and follow the separate disclosure and distribution approvals before sharing it.
- Treat missing, stale, partial, inferred or unresolved records as limitations, not as positive findings.
- Use the source-owning domain for evidence corrections, claim verification, specialist analytics and public publication.

The Investigation Centre supports a defensible investigative process by preserving scope, source lineage, decisions, review and outcome history. The strength of any conclusion still depends on the evidence available, the approved scope, the methodology applied, the independence of review and the limitations recorded in the case.