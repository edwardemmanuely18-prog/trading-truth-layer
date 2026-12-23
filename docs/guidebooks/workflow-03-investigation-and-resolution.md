# Workflow 03 — Investigation and Resolution: Working Source

**Internal source-audit record — not part of the public guidebook.**  
**Source audit snapshot:** main at ada00f5e901f9c36cee7a6f4940c20f9e9d31d12.  
**Prepared:** 23 December 2026  
**Scope:** cross-domain workflow mapping for the institutional workflow guidebook family.

> **Internal audit qualification.** The article maps the repository's published domain-guidebook contracts and the implementation inventory at the stated source snapshot. It is not a live acceptance test of every workspace, source connection, entitlement, case, claim, event or recipient. The sequence describes a governed operating path and may contain optional branches. It does not guarantee that every step is available to every actor or customer workspace.

<!-- CUSTOMER_GUIDEBOOK_START -->

# Workflow 03 — Investigation and Resolution

This workflow describes how an institution receives and triages a concern, establishes the authority and permitted investigation scope, coordinates evidence, reconstructs events, develops findings, assigns corrective actions, controls reporting and records closure. It follows the eight-module Institutional Investigation System (IIS) lifecycle.

An investigation is a governed case, not an unrestricted search. A referral, an evidence link, a workpaper or a report does not independently authorize investigative action or establish a finding.

## 1. Purpose, trigger and expected outcome

Use this workflow when an authorized institutional function needs to examine a referred concern, suspected discrepancy, control failure or other matter that requires structured fact-finding and a traceable decision.

The expected output is a case record with its intake decision, authority, approved scope, responsible participants, evidence requirements and preserved source links, temporal reconstruction, analytical workpapers, reviewed findings and conclusions, recommendations and action outcomes, controlled reports, disclosure decisions and closure snapshot.

The process may also end in a documented non-investigation disposition, referral, deferral or cancellation. A concern that is not authorized for investigation must not be turned into investigative work merely because a user can open the intake page.

## 2. IIS-01 — Intake and triage

Register the matter through the Intake & Triage workflow. Preserve the referral source, concern, subject, initial facts, urgency, conflicts or restrictions, known evidence references and the reason for triage.

Triage determines whether the matter should be rejected, referred, deferred, returned for more information or progressed to an authority and scope assessment. Intake registration alone does not create an investigation case, authorize investigative activity or approve evidence collection.

Where the matter is outside the institution's authority or the available facts are insufficient, record that limitation and the disposition. Do not create a case simply to bypass a triage decision.

## 3. IIS-02 — Authority, scope and planning

Before investigative activity begins, establish the mandate, source of authority, objective, subject, applicable periods and jurisdictions, permitted questions, exclusions, evidence boundaries, reporting audience and accountable sponsor.

The investigation scope is versioned and approved through its governance path. Evidence requirements, requests, workplans and analytical procedures must remain within the current approved scope. A new question, subject, period or material expansion requires the appropriate scope amendment and decision; it must not be introduced informally through a workpaper.

An authorized plan sets the investigative objectives, workstreams, hypotheses, evidence requirements, methods, responsibilities and expected outputs. A workplan entry must use the approved procedure and methodology version relevant to the task.

## 4. IIS-03 — Case governance and access

Assign the case team, accountable roles, reviewers and permitted participants under the investigation's access model. Case access is separate from ordinary workspace membership and domain access. The authenticated actor, assigned case, current scope, purpose, classification, clearance, conflicts and applicable entitlement determine what the actor may inspect or do.

Review access restrictions, conflicts and separation-of-duties requirements before assigning a review or decision. A participant's ability to read a register does not mean that they can submit, approve, export or administer the case.

Preserve access and governance events with the case so that a later reviewer can understand who had authority at the time of each action. Current access must not be projected backward onto historical decisions.

## 5. IIS-04 — Evidence coordination and preservation

Translate approved investigative questions and hypotheses into bounded evidence requirements. Each requirement identifies the requested record types, purpose, relevance, permitted subject, jurisdiction and time window. Its scope must be a subset of the approved investigation scope.

Link evidence using canonical Evidence Registry identifiers and exact record versions. Record the relationship to the requirement or investigative record, its relevance rationale and available source and independence context. A relationship can describe support, contradiction, derivation or limitation; a link does not itself prove a proposition.

Where new records are required, prepare an acquisition request through the owning Evidence Acquisition or Institutional Evidence Connectivity route. The source owner remains responsible for authorization, collection and execution. A prepared request is not evidence that a collection completed or that the resulting records were registered.

Preservation is a separate control. Distinguish a preservation request, the action recorded and verified preservation. If preservation was not applied, was released or cannot be verified, retain that limitation. Derived investigative artifacts have their own approval and registration path; they must not be described as canonical Registry evidence until the Registry confirms the resulting record.

External reviewers and other participants may be invited through IEAN where the request, participant type and evidence class are supported. An IEAN submission remains in its external-participation and assurance lifecycle until the supported canonical Registry handoff is confirmed.

## 6. IIS-05 — Temporal reconstruction

Build a chronology that distinguishes event occurrence, source publication or release, institutional acquisition, evidence registration, and the time a record was linked or used in the investigation.

Preserve the time precision, timezone and knowledge basis supplied by the records. A date-only value must not be silently converted into an exact intraday timestamp. A source statement that an event occurred on a date does not prove that the information was publicly available or known to the institution on that same date.

The temporal workflow can organize evidence availability and lifecycle, event chronology, strategy lifecycle phases, episode windows, reconstruction records and historical replays. Each reconstruction should identify whether it is observed, inferred, estimated, reconstructed or unresolved. Inferences require assumptions and limitations.

A historical replay must use its selected cutoff, time granularity, timezone and knowledge basis. Records that were not yet available, or whose availability cannot be established, must remain excluded or unresolved as appropriate. Chronological association does not establish causation.

## 7. IIS-06 — Investigative analysis

Use workpapers, discrepancy records and hypothesis examinations to analyze the evidence within the approved scope. A workpaper records its objective, exact approved methodology and version, relevant evidence references and the source records used. It must match a procedure in the current approved workplan.

A discrepancy identifies the difference under examination, its source references, materiality context and plausible alternative explanations. A hypothesis examination can be supported, contradicted, mixed, inconclusive or not tested. These analytical states are not formal investigative findings.

Where a workpaper uses Market Environment, Trading Performance, Data Analytics, TVS, the Evidence Registry or a governed claim snapshot, preserve the owning source and version lineage. Do not recalculate or rewrite a specialist result in the workpaper, or copy an unrestricted source payload into the case.

Claim Intelligence and other source-owned projections can be reviewed or pinned where the workflow permits. A handoff signal does not automatically create a case, evidence request, hypothesis, finding or conclusion.

## 8. IIS-07 — Findings, conclusions and independent review

A finding records an evidence-supported proposition within the approved scope. It should identify the statement and criteria, exact scope version, supporting and contradicting evidence relationships, evidence condition, epistemic support, outcome and materiality assessment.

Finding outcomes distinguish established within scope, partially established, not established, inconclusive and unable to assess. These are investigation outcomes, not Claim Operations lifecycle states or TVS verification verdicts.

A conclusion is a separate reasoned assessment that refers to exact finding versions and explains its basis. Findings and conclusions have their own version history and workflow status. Submission does not mean approval.

Eligible independent reviewers can challenge, return, recommend or approve under the case's rules. The author or requester cannot bypass the independent review requirement. Preserve reviewer identity, rationale, conflicts and decision history.

## 9. IIS-07 — Recommendations and corrective actions

A recommendation translates an approved investigative result or approved workplan objective into a proposed management action. It identifies the rationale, priority, responsible party and required outcome. Management records a separate response such as accept, reject, modify, defer or refer.

A corrective action is tracked through accountable ownership, due dates, milestones, progress and completion evidence. A status entered by an action owner is not independent confirmation that the action has been completed or that the underlying issue is resolved.

The designated internal action owner submits completion evidence. An eligible independent validator assesses that submission. Completion, validation and issue resolution remain separate states; do not close the issue merely because the action owner marks the task complete.

## 10. IIS-08 — Reporting and disclosure

Generate a report from the governed case record and exact source versions. Report versions, source snapshots, assembled documents and rendered PDF artifacts retain their own identities and integrity references. A new report version does not overwrite an earlier approved version.

Artifact verification checks the document against its recorded identity and integrity information. It does not approve distribution. Disclosure is a separate audience projection with a defined disclosure layer, redaction manifest and governing policy. A disclosure projection is not a public report.

Distribution has its own recipient identity, purpose, channel, approval and handoff controls. The required approvers must be distinct. A handoff receipt establishes that a handoff was recorded; it does not necessarily confirm what the receiving system later did.

If a report is referred to Public Trust Layer, PTL performs its own independent review. IIS does not publish the report or declare it publicly released.

## 11. Closure, disposition and reopening

Closure begins with a readiness assessment of the case state, authority and scope, findings and conclusions, report approval and generation, outstanding actions and required records. A closure request is reviewed independently; the requester cannot approve their own closure.

The recorded disposition may be resolved, closed with outstanding actions, referred, deferred or cancelled. Where actions remain open, preserve explicit ownership and due-date treatment. An approved closure preserves a final snapshot of the case and its governed records.

Reopening is a separate request and decision. It must cite a governed trigger, such as material new evidence, corrected records, changed scope or a failed action. A closed case is not reopened merely by changing its status field.

## 12. Exceptions and rework

| Condition | Correct response |
|---|---|
| Authority or mandate not established | Hold the matter at triage or return it for the required decision. |
| Proposed work exceeds the approved scope | Use the governed scope-amendment process before proceeding. |
| Evidence request prepared but not executed | Keep the acquisition status pending; follow the owning source workflow. |
| Evidence linked but preservation unverified | Record the limitation and do not describe preservation as complete. |
| Source timing is uncertain | Preserve the uncertainty; do not convert it into precise knowledge time. |
| Workpaper method is not approved | Return to the workplan and use an approved method/version. |
| Finding or conclusion is under review | Do not present it as approved or final. |
| Action owner reports completion but validation is pending | Keep validation and issue resolution open. |
| Report artifact is integrity-verified | Continue to the separate disclosure, recipient and distribution approvals. |
| Closure prerequisites remain incomplete | Record the blockers; do not bypass the independent closure review. |

## 13. Ownership and responsible use

IIS owns the case, mandate, approved scope, workplan, evidence relationships, temporal reconstruction, workpapers, findings, conclusions, recommendations, action tracking, report versions and closure record.

Evidence Acquisition owns new source collection. The Evidence Registry owns canonical evidence records. Market Environment, TPS, DAS and TVS own their respective source observations, analytical results and verification decisions. Administration owns IEAN external participant and request records. PTL owns the independent external publication and disclosure controls.

The investigation's conclusions must remain within the approved scope and the evidence available. A timeline is not proof of causation; an analytical hypothesis is not a finding; a finding is not a claim verification result; an approved report is not a public release; and an action-owner update is not independent validation.

<!-- CUSTOMER_GUIDEBOOK_END -->

## Internal reviewer appendix — source mapping and acceptance

### Source mapping findings

**WF03-01 — Intake does not authorize an investigation.** Triage disposition, mandate and approved scope precede investigative activity.

**WF03-02 — Case access is separately governed.** Membership, case assignment, clearance, purpose, conflict and action permissions are independently relevant.

**WF03-03 — Evidence requests use the acquisition owner.** IIS prepares bounded requests; Evidence Acquisition/Institutional Evidence Connectivity executes source acquisition; Registry confirms canonical record registration.

**WF03-04 — Preservation states are distinct.** A request, recorded action and verified preservation are not interchangeable.

**WF03-05 — Temporal reconstruction preserves knowledge time.** Event occurrence, source release, acquisition, registration and investigative use are different time dimensions; chronology does not prove causation.

**WF03-06 — Analysis is not a finding.** Workpapers and hypothesis assessments use approved methodology and exact source lineage. Formal findings and conclusions are separately versioned and reviewed.

**WF03-07 — Action completion is not resolution.** The action owner submits completion evidence; independent validation and issue resolution remain separate states.

**WF03-08 — Report integrity is not publication.** Artifact verification, audience disclosure, distribution approval, PTL handoff and case closure are distinct controls.

### Focused source register

- docs/guidebooks/domain-01-evidence-acquisition.md
- docs/guidebooks/domain-02-evidence-registry.md
- docs/guidebooks/domain-05-trust-intelligence.md
- docs/guidebooks/domain-06-investigation-centre.md
- docs/guidebooks/domain-08-administration.md
- frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2

### Publication acceptance checklist

- [ ] Public asset contains only the marked customer article and matches the master exactly.
- [ ] Article follows all eight IIS modules in the source domain guidebook.
- [ ] Intake, mandate, approved scope, access, evidence requests, preservation and temporal reconstruction have separate gates.
- [ ] Finding outcomes, conclusion approval, action completion, independent validation and issue resolution remain distinct.
- [ ] Report generation, artifact verification, disclosure, distribution, PTL handoff and closure are not conflated.
- [ ] Reopening is documented as a governed request and decision.
