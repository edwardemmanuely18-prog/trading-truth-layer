# Domain 06 — Investigation Centre: Working Source

**Internal source-audit record — not part of the public guidebook.**  
**Source audit snapshot:** main at 0923b804b724d7761b482491a3b6cf7b37c56c43.  
**Prepared:** 21 December 2026  
**Scope:** Institutional Investigation System (IIS), eight-module workflow, intake and triage, authority and scope, case governance and access, evidence coordination and preservation, temporal reconstruction, investigative analysis, findings and conclusions, recommendations and corrective actions, report generation and verification, disclosure and distribution, case closure and reopening, authorization and entitlements, and public guidebook publication.

> **Internal audit qualification.** This is a source-code, user-interface and regression-contract review of the repository snapshot. It does not certify that every workspace has every IIS entitlement, that every case has a complete authority package or evidence record, that every investigative conclusion is correct, or that every report is approved for external distribution. Case visibility and permitted operations remain specific to the authenticated principal, current case assignment, action, purpose, classification, clearance, conflict state and applicable entitlements.

<!-- CUSTOMER_GUIDEBOOK_START -->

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

<!-- CUSTOMER_GUIDEBOOK_END -->

## 13. Internal reviewer appendix — implementation observations and acceptance

<em>Internal review material — exclude this section from the public reader.</em>

### Audit findings

**IIS-01 — Domain ownership and route architecture**

- Canonical API route module: backend/app/api/routes/investigation_center_v2.py. The repository architecture uses one IIS V2 route file for this domain.
- Service, domain, contract, policy, integration, repository and projection layers are separated under backend/app/services/investigation_center_v2/.
- The parent workspace layout enforces the parent IIS access entitlement and applies the IIS page entitlement gate. API operations have additional capability, case-access and commercial-entitlement dependencies.
- The case portfolio reports only accessible cases; an empty authorized result does not establish that no other cases exist.

**IIS-02 — Intake and triage do not automatically create a case**

- UI: frontend/src/components/institutional-investigation-v2/intake/InvestigationIntakeForm.tsx, IntakeRegister.tsx and TriageAssessment.tsx.
- Service: backend/app/services/investigation_center_v2/services/intake_triage.py.
- Routes: intake/referrals, intake, and intake/{intake_id}/triage in backend/app/api/routes/investigation_center_v2.py.
- Intake records typed concern, subject reference, source context and limitations. A typed identifier remains a candidate until its canonical owner resolves it. The service does not accept a case merely because an identifier is syntactically valid.
- Authorized triage is the separate decision which may create a case. The public copy expressly preserves this distinction.
- Focused tests: test_iis01_contracts.py, test_iis01_event_ledger.py, test_iis01_intake_source_context_repository.py, test_iis01_intake_subject_resolution.py and test_iis01_route_contract.py.

**IIS-03 — Authority, jurisdiction, scope and workplan are separate approval gates**

- UI: frontend/src/components/institutional-investigation-v2/authority/AuthorityPlanningWorkbench.tsx and AssessmentCriteriaWorkbench.tsx.
- Contracts: backend/app/services/investigation_center_v2/contracts/authority.py and scope.py; services: authority_scope_planning.py and case_governance_planning.py.
- Authority packages require at least one jurisdiction explicitly determined IN_SCOPE; scope jurisdictions must be a subset of those in-scope determinations; permitted activities must be a subset of the authority mandate.
- Scope amendments are versioned and must not exceed the approved mandate. Planning contains questions, hypotheses, criteria revisions and workplans, each subject to its own workflow.
- Workplan review/decision and commencement are separate operations. Draft creation or case registration must not be described as authorization.
- Focused tests: test_iis02_authority_scope.py, test_iis02_route_contract.py, test_iis03_planning_contracts.py, test_iis03_scope_question_materialization.py and test_iis03_route_contract.py.

**IIS-04 — Case access, assignment, clearance and conflict policy**

- Policy: backend/app/services/investigation_center_v2/policies/access_policy.py.
- UI: frontend/src/components/institutional-investigation-v2/governance/CaseGovernanceWorkbench.tsx and IISDomainShell.tsx.
- Each case action is checked against the authenticated principal, current assignment, case role, permitted action, classification/clearance, subject and claim boundaries, conflicts and supplied access purpose. Access decisions are audited. Workspace membership alone does not grant case access.
- API route dependencies combine Authorization V2 capability checks, case access and applicable IIS feature entitlements. Some operations additionally require elevated approve, administer or export permissions.
- The IIS access-purpose context explains the purpose of the operation; it does not confer a role, assignment, clearance or entitlement.
- Focused tests: test_iis03_case_scoped_approval.py, test_iis03_member_capability.py, test_iis03_member_lookup_rls.py, test_iis_assignment_manage_authorization_contract.py and test_iis_authorization_revalidation.py.

**IIS-05 — Evidence Registry and IEC remain source owners**

- UI: frontend/src/components/institutional-investigation-v2/governance/EvidenceCoordinationWorkbench.tsx.
- Contracts and services: backend/app/services/investigation_center_v2/contracts/evidence.py and services/evidence_coordination.py, evidence_relevance.py and action_completion_evidence.py.
- Registry adapter: backend/app/services/investigation_center_v2/integrations/evidence_registry.py. Exact canonical evidence ID, version, lifecycle and SHA-256 identity are checked against workspace-scoped Registry records.
- Evidence requirement scope is constrained to the exact approved investigation scope, including included subjects, jurisdictions and time window.
- IEC adapter: backend/app/services/investigation_center_v2/integrations/institutional_evidence_connectivity.py. It prepares a narrowly scoped intent for the IEC general acquisition route; IIS does not dispatch an acquisition engine or bypass the source contract, grants or capabilities owned by IEC.
- Preservation, derived-artifact approval and Registry registration are separate states. A link or acquisition request is not evidence that acquisition or preservation completed.
- Focused tests: test_iis04_evidence_contracts.py, test_iis04_evidence_integrations.py, test_iis04_registry_search_projection.py, test_iis04_route_contract.py and test_iis04DerivedArtifactProducerResolution.regression.mjs.

**IIS-06 — Temporal reconstruction preserves knowledge-time distinctions**

- UI: frontend/src/components/institutional-investigation-v2/temporal/TemporalReconstructionRegisters.tsx and the case temporal-reconstruction route.
- Services: temporal_reconstruction.py and integration adapters for the Evidence Registry and Market Environment.
- The temporal contract retains explicit time zones and distinct event, publication, acquisition and registration availability concepts. Naive timestamps are rejected rather than assigned a server-local timezone.
- Replay eligibility is assessed against the supplied cutoff, cutoff granularity, timezone and knowledge basis. Future publication or unresolved source timing is not treated as eligible.
- Reconstruction types distinguish OBSERVED, INFERRED, ESTIMATED, RECONSTRUCTED and UNRESOLVED. Inference requires assumptions and limitations. Chronological association does not prove causation.
- Focused tests: test_iis05_temporal_contracts.py, test_iis05_temporal_integrations.py and test_iis05_route_contract.py.

**IIS-07 — Analysis is constrained by the approved plan and source lineage**

- UI: frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/investigative-analysis/page.tsx and ClaimIntelligenceContextPanel.tsx.
- Contracts/services: contracts/analysis.py, services/investigative_analysis.py and integrations/claim_intelligence_handoff.py and market_environment_temporal.py.
- Six views are registered: market environment, strategy and portfolio exposures, financing and liquidity, observed events, outcomes, and evidence and claim context.
- A workpaper methodology name/version must match exactly one procedure in the current approved workplan. A claim-linked workpaper must use the exact claim version and composite snapshot.
- A discrepancy requires at least two source references. Hypothesis examination uses its own support assessments; those cannot be substituted for findings outcomes.
- Output references accept only a supported owner/output-type pairing and safe lineage metadata. Raw metrics, provider payloads and verification scores are not copied into IIS output-reference metadata.
- Claim Intelligence consumes an exact UCS claim/version/snapshot. Claim Operations remains owner of that projection; IIS does not recalculate claim assessment or automatically convert a signal into an investigative finding.
- Focused tests: test_iis06_analysis_contracts.py, test_iis06_route_contract.py, test_iis06_workpaper_register_metadata.py and frontend/tests/iisInvestigativeAnalysisRegistersDisclosure.regression.mjs.

**IIS-08 — Findings, conclusions, review and corrective actions**

- UI: frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/findings-conclusions/page.tsx and recommendations-actions/page.tsx.
- Contracts/services: contracts/findings.py, contracts/finding_review.py, contracts/recommendation_actions.py, services/findings_conclusions.py, finding_review.py, recommendations_actions.py and action_completion_evidence.py.
- Findings and conclusions are versioned, tied to the exact scope version, canonical evidence references and materiality basis. Workflow state is distinct from substantive outcome. IIS-07 does not write a TVS verification verdict.
- Independent review/decision is subject to separation-of-duties and record-level authorization. Review history and record payload hashes are preserved.
- Recommendations must link to an exact finding version or exact approved workplan objective. Internal responsible parties require a valid owner assignment. Management response is separate from recommendation submission.
- Completion evidence is submitted by the designated internal action owner through the exact owner assignment; a separate eligible validator checks the submission. Issue-resolution assessment remains a further distinct state.
- Focused tests: test_iis07_finding_contracts.py, test_iis07_finding_review.py, test_iis07_recommendation_action_contracts.py, test_iis07_recommendation_action_lifecycle.py, test_iis07_action_completion_access_policy.py, test_iis07_action_completion_services.py and test_iis07_release_gate.py.

**IIS-09 — Reporting, integrity, disclosure and distribution are separate gates**

- UI: frontend/src/components/institutional-investigation-v2/reporting/ReportingClosureWorkbench.tsx.
- Services: report_generation.py, report_assembly.py, report_disclosure.py and report_distribution.py.
- IIS-08-04 report generation currently supports internal reviewer or management reports only. It binds the exact immutable report version, contract and source snapshot to the PDF artifact; it records artifact content SHA-256, byte length, renderer/layout and generation-event lineage.
- The artifact verification endpoint returns an integrity result without returning the PDF bytes; download/export has separate authorization. The public article must not imply that generation or verification is distribution approval.
- Disclosure creates an immutable, integrity-checked audience projection from an internally approved report and exact assembled document/PDF. The projection carries redaction and policy hashes and explicitly has no publication authority.
- Distribution requires a separately governed recipient, purpose, channel, handoff and approval. The service enforces a two-distinct-approver business quorum and does not assert publication authorization or perform external delivery. PTL handoff remains pending PTL independent review and is not publication.
- Focused tests: test_iis0803_immutable_document_lock_contract.py, test_iis08_report_generation_contracts.py, test_iis08_report_verification_route_contract.py, test_iis08_report_verification_service_contract.py, test_iis08_report_distribution_contracts.py, test_iis08_report_distribution_domain.py and test_iis08_report_route_contract.py.

**IIS-10 — Closure and reopening preserve final state**

- Contracts/service: backend/app/services/investigation_center_v2/contracts/case_closure.py and services/case_closure.py.
- Closure readiness checks the authority, scope, current workplan, findings, conclusions, actions, approved report and completed generation run. Closure cannot be approved by its requester.
- An approved closure preserves a final snapshot with source versions and integrity hashes. CLOSED_WITH_OUTSTANDING_ACTIONS requires explicit owned action treatment with due dates.
- Reopening requires a permitted reason and at least one opaque canonical trigger reference; a separate decision is required. The service verifies the preserved final snapshot before reopening.
- Focused tests: test_iis08_case_closure_contracts.py, test_iis08_case_closure_domain.py and test_iis08_case_closure_route_contract.py.

**IIS-11 — Navigation availability is not equivalent to route or permission availability**

- The standalone frontend/src/components/institutional-investigation-v2/domain/IISModuleNavigation.tsx catalog currently marks IIS-01 as Available and IIS-02 through IIS-08 as Planned.
- The inspected active layout, IISDomainShell, case portfolio and CaseWorkspaceShell do not render this component. It should therefore not be used as the sole evidence that a case subpage is or is not implemented or accessible.
- Case subpage routes and their workbench components exist for authority/scope planning, governance/access, evidence coordination, temporal reconstruction, investigative analysis, findings/conclusions, recommendations/actions and reporting/closure. They still have their own page entitlements and API/case-operation controls.
- The customer guide explains the eight logical modules and tells readers to rely on the available workspace entry points and authorization result. It does not claim that this standalone navigation component enables all modules.

### Focused source register

- backend/app/api/routes/investigation_center_v2.py
- backend/app/services/investigation_center_v2/service.py
- backend/app/services/investigation_center_v2/commercial_access.py
- backend/app/services/investigation_center_v2/domain/case.py
- backend/app/services/investigation_center_v2/policies/access_policy.py
- backend/app/services/investigation_center_v2/policies/authority_policy.py
- backend/app/services/investigation_center_v2/policies/scope_policy.py
- backend/app/services/investigation_center_v2/policies/analysis_policy.py
- backend/app/services/investigation_center_v2/contracts/authority.py
- backend/app/services/investigation_center_v2/contracts/scope.py
- backend/app/services/investigation_center_v2/contracts/evidence.py
- backend/app/services/investigation_center_v2/contracts/analysis.py
- backend/app/services/investigation_center_v2/contracts/findings.py
- backend/app/services/investigation_center_v2/contracts/finding_review.py
- backend/app/services/investigation_center_v2/contracts/recommendation_actions.py
- backend/app/services/investigation_center_v2/contracts/report_generation.py
- backend/app/services/investigation_center_v2/contracts/report_disclosure.py
- backend/app/services/investigation_center_v2/contracts/report_distribution.py
- backend/app/services/investigation_center_v2/contracts/case_closure.py
- backend/app/services/investigation_center_v2/services/intake_triage.py
- backend/app/services/investigation_center_v2/services/authority_scope_planning.py
- backend/app/services/investigation_center_v2/services/case_governance_planning.py
- backend/app/services/investigation_center_v2/services/evidence_coordination.py
- backend/app/services/investigation_center_v2/services/temporal_reconstruction.py
- backend/app/services/investigation_center_v2/services/investigative_analysis.py
- backend/app/services/investigation_center_v2/services/findings_conclusions.py
- backend/app/services/investigation_center_v2/services/finding_review.py
- backend/app/services/investigation_center_v2/services/recommendations_actions.py
- backend/app/services/investigation_center_v2/services/action_completion_evidence.py
- backend/app/services/investigation_center_v2/services/report_generation.py
- backend/app/services/investigation_center_v2/services/report_assembly.py
- backend/app/services/investigation_center_v2/services/report_disclosure.py
- backend/app/services/investigation_center_v2/services/report_distribution.py
- backend/app/services/investigation_center_v2/services/case_closure.py
- backend/app/services/investigation_center_v2/integrations/evidence_registry.py
- backend/app/services/investigation_center_v2/integrations/institutional_evidence_connectivity.py
- backend/app/services/investigation_center_v2/integrations/claim_intelligence_handoff.py
- backend/app/services/investigation_center_v2/integrations/market_environment_temporal.py
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/layout.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/intake/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/scope-plan/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/governance-access/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/evidence-coordination/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/temporal-reconstruction/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/investigative-analysis/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/findings-conclusions/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/recommendations-actions/page.tsx
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/reporting-closure/page.tsx
- frontend/src/components/institutional-investigation-v2/domain/IISDomainShell.tsx
- frontend/src/components/institutional-investigation-v2/cases/CasePortfolioCommandCentre.tsx
- frontend/src/components/institutional-investigation-v2/cases/CaseWorkspaceShell.tsx
- frontend/src/components/institutional-investigation-v2/intake/InvestigationIntakeForm.tsx
- frontend/src/components/institutional-investigation-v2/intake/TriageAssessment.tsx
- frontend/src/components/institutional-investigation-v2/authority/AuthorityPlanningWorkbench.tsx
- frontend/src/components/institutional-investigation-v2/governance/CaseGovernanceWorkbench.tsx
- frontend/src/components/institutional-investigation-v2/governance/EvidenceCoordinationWorkbench.tsx
- frontend/src/components/institutional-investigation-v2/temporal/TemporalReconstructionRegisters.tsx
- frontend/src/components/institutional-investigation-v2/operations/IISOperationalWorkbench.tsx
- frontend/src/components/institutional-investigation-v2/reporting/ReportingClosureWorkbench.tsx
- frontend/src/components/institutional-investigation-v2/security/IISCommercialPageGate.tsx
- backend/app/services/investigation_center_v2/tests/test_iis01_contracts.py
- backend/app/services/investigation_center_v2/tests/test_iis02_authority_scope.py
- backend/app/services/investigation_center_v2/tests/test_iis03_case_scoped_approval.py
- backend/app/services/investigation_center_v2/tests/test_iis04_evidence_contracts.py
- backend/app/services/investigation_center_v2/tests/test_iis05_temporal_contracts.py
- backend/app/services/investigation_center_v2/tests/test_iis06_analysis_contracts.py
- backend/app/services/investigation_center_v2/tests/test_iis07_finding_contracts.py
- backend/app/services/investigation_center_v2/tests/test_iis08_report_generation_contracts.py
- backend/app/services/investigation_center_v2/tests/test_iis08_report_verification_route_contract.py
- backend/app/services/investigation_center_v2/tests/test_iis08_report_distribution_contracts.py
- backend/app/services/investigation_center_v2/tests/test_iis08_case_closure_contracts.py
- frontend/tests/iisInvestigativeAnalysisRegistersDisclosure.regression.mjs
- frontend/tests/iisFindingsConclusionsStructuredOperations.regression.mjs
- frontend/tests/iis04DerivedArtifactProducerResolution.regression.mjs

### Publication acceptance checklist

- [ ] Only the marked customer article is copied to the public Markdown asset.
- [ ] The public reader uses the shared guidebook renderer and server-loads its Markdown content.
- [ ] The Guidebook Centre exposes Domain 06 as a public preview and preserves Domains 01–05.
- [ ] The public article documents all eight IIS modules without implying that case creation authorizes investigation.
- [ ] Authority, jurisdiction, approved scope and workplan are described as separate gates.
- [ ] Case-level access, assignment, clearance, conflicts and access purpose are described accurately.
- [ ] Evidence Registry and IEC ownership boundaries are explicit.
- [ ] Temporal reconstruction preserves event-time and knowledge-time distinctions and does not imply causation.
- [ ] Workpaper methodology, source lineage and findings/conclusion distinctions are accurate.
- [ ] Completion evidence, independent validation and issue resolution remain distinct.
- [ ] Report integrity verification, disclosure projection, distribution approval and PTL publication are separate controls.
- [ ] Closure readiness, independent closure approval, final snapshots and reopening triggers are documented.
- [ ] Public asset exactly matches the marked customer content and excludes the internal reviewer appendix.
- [ ] Guidebook regression, TypeScript, focused ESLint and production build pass before merge.
- [ ] Production deployment is verified before the live review handoff.