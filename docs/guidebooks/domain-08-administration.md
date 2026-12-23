# Domain 08 — Administration: Working Source

**Internal source-audit record — not part of the public guidebook.**  
**Source audit snapshot:** main at ed2aed5800ba1997b118ba35da188a1a665a1455.  
**Prepared:** 23 December 2026  
**Scope:** Administration V2 route inventory, Members V2 lifecycle, invitations and access assignments, nine-domain access catalogue, resource scopes, Roles & Permissions profile/version governance, elevated permission decisions, protected Workspace Owner and customer pre-subscription baselines, founder-authority bootstrap, Institutional Workspace Settings, settings audit/change history, notification policy, Data Governance maturity, workspace lifecycle controls, IEAN external participants, evidence requests, invitation sessions, submission assurance and canonical handoff boundary.

> **Internal audit qualification.** This guide is based on repository code and product contracts at the stated source snapshot. It does not establish that every feature is commercially entitled for every workspace, that every actor has every capability, or that a particular workspace is fully configured. Authorization is evaluated for the authenticated actor, workspace, action, source, resource scope and applicable commercial entitlement. Implementation maturity and workspace readiness are distinct.

<!-- CUSTOMER_GUIDEBOOK_START -->

# Domain 08 — Administration

Administration provides the workspace control plane for the people who participate in a TTL workspace, the domain access they receive, the resource scope within which they can act, and the configuration that governs the workspace itself. It also coordinates selected external evidence-participation workflows.

Administration is not a universal override over the other TTL domains. A member assignment, access profile, administrative action or workspace setting cannot replace the source authority, workflow approvals, commercial entitlements, confidentiality restrictions or verification decisions owned elsewhere in Trading Truth Layer.

## 1. What Administration governs

Administration helps a workspace establish and maintain a controlled operating structure. It brings together member identity and lifecycle, invitations, domain access, resource scopes, access-profile templates, elevated permissions, institutional workspace settings and governed external participation.

The central question is not simply whether a person belongs to a workspace. It is whether that person's membership is active, what base access has been assigned, which workspace or resource scope applies, whether a separate elevated action has been granted, whether the relevant feature is commercially available, and whether the source domain's own workflow permits the requested action.

These checks remain distinct. A visible page is not proof of permission to change a record. An assigned profile is not a direct grant of every capability. An active member is not automatically an authorized reviewer, approver, publisher or administrator in every domain.

## 2. The Administration work areas

The current workspace experience is organized around several related control surfaces:

| Work area | Purpose |
|---|---|
| **Workspace identity & membership** | Maintain member records, invitations, membership status and each member's access assignment. |
| **Roles & Permissions** | Inspect the permission architecture, manage access-profile templates and versions, review member assignments, and decide eligible elevated-permission requests. |
| **Institutional Settings** | Manage workspace identity, institutional profile, regional and reporting preferences, notification policy, data-governance controls and workspace-lifecycle requests. |
| **External evidence participation** | Register external participants, prepare claim-scoped evidence requests, issue controlled invitations and review submitted material before any Registry handoff. |
| **Audit and integrity views** | Inspect the audit, evidence-integrity, custody and verification records made available by their respective source services. |

The surfaces have different access gates. Members, Roles & Permissions, Institutional Settings and external evidence participation do not share one blanket permission. Page access, capability checks, elevated action grants, resource scope and plan entitlement can all apply independently.

## 3. Workspace membership and identity

A workspace membership identifies a person within one workspace and carries its own lifecycle. Member identity fields, organizational designation and membership description help administrators distinguish the person's working relationship; they do not determine what that person is authorized to do.

Membership states include active, suspended and revoked. An active membership is required for the member to exercise the associated workspace access assignment. Suspension or revocation changes the membership lifecycle and can make the assignment unusable; it does not erase the historical membership or its audit record.

A member cannot suspend or revoke their own membership through the ordinary lifecycle controls. The system also protects the last eligible workspace owner, so a routine member change cannot leave the workspace without its required owner authority.

Membership administration is workspace-scoped. An administrator in one workspace does not thereby gain authority over another workspace, a different customer, an account or every resource linked to the same organization.

## 4. Invitations and controlled onboarding

An invitation is a proposal to join a workspace with a proposed access configuration. It is not an active membership or proof that the invited person has accepted the invitation.

The invitation register distinguishes draft or proposed invitations, issued or sent invitations, accepted invitations, and invitations that have expired or been revoked. A delivered message is not the same as an accepted invitation. A proposed profile or permission matrix is not active authorization before the governed acceptance and membership transition have completed.

Invitation setup can include a published access-profile version, member-specific base-access selections, resource scopes and optional elevated-permission requests. Without a selected profile, the base-access default is No Access across the TTL domains. Invitation validity is time-limited, and invitation state can be superseded or revoked under the applicable lifecycle rules.

The invitation interface does not continue to display the raw invitation token after creation. Administrators should use the invitation's governed status and acceptance workflow rather than copying or reusing invitation secrets.

Commercial membership capacity and the applicable invitation entitlement can affect whether an invitation, activation or reactivation may proceed. A capacity denial is not a reason to bypass the seat or authorization controls.

## 5. Base access across the nine TTL domains

Administration uses one consistent base-access vocabulary across the nine operational domains:

- **No Access** — no base access to the domain.
- **Read-only** — inspect records and pages that are within the member's permitted scope; it does not provide create, edit, submit, approve, publish or administer authority.
- **Operating** — perform the operational actions explicitly supported by the domain, within the assigned scope and the domain's own workflow controls.

The nine domains in the access catalogue are Dashboard, Evidence Acquisition, Evidence Registry, Claim Operations, Market Environment, Trust Intelligence, Institutional Investigation Centre, Public Trust Layer and Administration.

Base access is not an unrestricted action list. Operating access does not silently grant Approve, Publish, Lock, Export or Administer. For example, operating in Claim Operations does not override TVS verification or claim-lifecycle rules; operating in Trust Intelligence cannot rewrite a computed assessment; operating in the Investigation Centre remains case-scoped; and operating in Public Trust Layer permits controlled preparation rather than automatically publishing a disclosure.

Dashboard is a cross-domain overview, not an additional domain. The Trading Verification System is a verification system owned by Claim Operations, not a separate access domain.

## 6. Resource scopes and assignment history

A base-access assignment can apply at workspace level or be restricted to a resource scope. Supported scope categories include workspace, institution, fund, strategy, account, claim, investigation and record. A non-workspace scope must identify the relevant resource; an optional domain can further restrict the assignment.

Scopes can have an effective time and an expiry. An assignment whose scope is not yet effective, has expired, or does not match the resource being accessed must not be treated as authorization for that resource.

When an ordinary member's access is replaced, Administration creates a new assignment version and retires the prior active assignment. The assignment history preserves which configuration was in effect, its scope and the reason recorded for the change. The history is important when reviewing an earlier action: current access must not be projected backward onto a past event.

Canonical system baselines are protected from ordinary replacement. Workspace Owner and customer pre-subscription baselines cannot be edited or removed through the ordinary member-access replacement route. They use their designated governed transition or ownership-transfer controls.

## 7. Access profiles and role templates

An access profile is a reusable starting template for the nine-domain base-access matrix. The profile helps administrators apply a consistent configuration; it does not independently grant a member access or embed elevated action permissions.

The eight active system templates are Workspace Owner, Workspace Administrator, Domain Operator, Reviewer, Approver, Auditor, Billing Administrator and Read-only Viewer. Their names are descriptive starting points, not substitutes for the actual domain matrix, member assignment, resource scope or approval record. The former combined Reviewer / Approver profile is archived for new assignments; its published version and historic assignments remain retained for reconstruction.

A profile version records a particular base-access matrix. Custom profiles can be created only where the workspace's role model and commercial entitlement permit them. Versions move through draft, published and retired states; a published version is the version eligible for assignment. Existing versions are not rewritten when a successor version is created.

A workspace administrator should review the full nine-domain matrix and intended scope before assigning a published version. Reviewer and Approver are separate active profiles: Reviewer examines evidence and records findings; Approver assesses a completed review package. Both use read-only base matrices. Neither profile name grants the elevated Approve action. A profile called Workspace Administrator does not transfer workspace ownership or override source-domain governance.

## 8. Elevated permissions and separation of duties

Elevated actions are separate grants attached to a member assignment. The supported action vocabulary is Approve, Publish, Lock, Export and Administer. Only explicitly supported domain-and-action combinations can be requested or granted; an action that is not in the domain's allowlist is rejected rather than inferred from the member's title or base access.

An elevated grant is tied to a domain, a resource scope and, where configured, an effective period and expiry. It also requires a matching active Read-only or Operating base grant in the same domain and scope. An elevated permission cannot be used to bypass the underlying base-access assignment.

Requests and decisions are separately recorded. Approval or rejection requires a reason, and an actor cannot approve or reject their own elevated-permission request. Active grants can be revoked through the governed decision path. Expired, inactive or scope-mismatched grants do not remain effective simply because their earlier approval is visible in history.

The meaning of an action remains constrained by its source domain. Approve authorizes only a supported workflow transition; Publish remains subject to publication and disclosure policy; Lock is available only where the canonical domain supports that transition; Export remains subject to data classification and export controls; and Administer is limited to the named domain configuration delegated by the grant.

## 9. Workspace Owner and protected system baselines

Workspace Owner is a protected system baseline, not a label that can be created by naming a custom profile. The canonical owner baseline has workspace-wide scope across all nine domains, while the owner's effective authority remains subject to purchased-plan entitlements, resource scope, domain controls and mandatory workflow governance.

The member-management screens protect system baselines against ordinary lifecycle and access-replacement operations. Member identity metadata may still be maintained where the member rules allow it. The last eligible owner must be preserved, and an owner cannot use the ordinary lifecycle endpoint to suspend or revoke themselves.

A one-time founder-authority bootstrap is available only for the designated active Workspace Owner baseline and its eligibility conditions. It is not a general promotion feature and does not allow an ordinary member, invitation or similarly named custom profile to acquire owner-only authority.

The customer pre-subscription baseline is a separate protected system assignment. It is not a Workspace Owner profile, even where some of its base-access values look similar. Ordinary membership edits must preserve that distinction and the history attached to each baseline.

## 10. Institutional Settings and workspace configuration

Institutional Settings provides the workspace's own configuration surface. It includes a configuration overview, workspace identity, institutional profile, regional and reporting preferences, public-trust preferences, notifications, data governance and workspace lifecycle.

Workspace identity covers the canonical workspace name and description. Changes require a reason and are checked against the version that was loaded, so a stale edit does not silently overwrite a newer change.

The institutional profile stores supported organization-level information such as legal identity, registration context, institution type, organization details and brand identity. Read and update rights are separate. Saving a profile update is a workspace-configuration action; it does not itself publish a Public Trust Layer profile or attest that each field has been independently verified.

Regional and reporting preferences include timezone, language, date format and currency display preference. These settings help TTL format timestamps and workspace reporting consistently. They do not change canonical event timestamps, create market-data values, convert portfolio returns or replace the source domain's calculation methodology.

## 11. Notifications, data governance, lifecycle and auditability

The Settings overview reports implementation status separately from the current configuration state of a particular workspace. The current implementation register marks workspace identity, institutional profile, regional reporting, notifications and workspace lifecycle as operational; data governance as partially implemented; and public-trust preferences as planned. A workspace can still have incomplete settings or a lifecycle request that is blocked or awaiting review even when the underlying control surface is operational.

Notifications & Alerts governs workspace notification policy and permitted delivery channels. It is not a replacement for membership authorization, source-domain approval or a guarantee that an external recipient has been reached.

Data Governance currently exposes selected classification and retention-policy controls. Eligible record classifications can be assigned with a recorded rationale. Retention policy versions are append-only; a version can be submitted, decided through an independent review and explicitly activated. Activation establishes the governing policy version only. Record-level expiry evaluation, preservation-hold integration, archival execution and disposition are not enabled by this control surface, and some record families are governed at a narrower scope than the workspace.

Workspace Lifecycle provides controlled requests for supported transitions such as suspension, restoration, quarantine and logical decommission review. Requests are assessed, approved or rejected, and executed only when the required evidence and safety gates are satisfied. A logical decommission operation changes the workspace's lifecycle state; it does not hard-delete the workspace or cascade-delete memberships, evidence, claims, investigation records, audit history or provider relationships. Billing and commercial account management remain outside this control surface.

Administrative changes can create audit events. The Settings page provides a bounded workspace-configuration change register to users with the appropriate audit-read capability. Member lifecycle, access-profile decisions, elevated-permission decisions, IEAN activity and lifecycle operations also have their own event records. Separate Audit & Integrity views present source-backed audit events, integrity records, chain-of-custody information and verification events. Their coverage depends on the source records and the viewer's authorization; no single settings panel should be treated as a complete ledger of every activity in TTL. The separate legacy Audit Logs route remains a reserved/future implementation route; it is not a complete audit ledger. The Audit & Integrity view includes a Digital Signatures tab, but no dedicated digital-signature registry is exposed there.

## 12. Institutional Evidence Attestation Network (IEAN)

IEAN is Administration's governed external-participation boundary. It allows an institution to register external participants, create claim-scoped evidence requests, issue time-limited invitations and receive submissions through a controlled external session.

Participant categories include External Reviewer, Reference Provider, Counterparty Representative and External Validator. A participant has a recorded status and identity-assurance state. A request must identify the exact claim version, an evidence class, a purpose and any applicable observation period. The participant must be active and eligible for the requested evidence class.

An invitation is specific to its request and participant, has a limited validity period and can be accepted, declined, revoked or expired. A participant's access to an invitation is not general workspace membership and does not grant permission to browse the originating workspace or unrelated claims.

Submitted material passes through preservation and deterministic pre-canonicalization assurance checks. Assurance may pass, fail or require review. A successful pre-canonicalization check does not itself create canonical evidence registration, claim verification, TVS approval or a finding that the submitted statement is true.

Administration owns the external participant, request, invitation and scoped-participation records. The Evidence Registry remains the authority for canonical evidence, and Claim Operations/TVS remains the authority for claim lifecycle and verification. Where the downstream canonical evidence contract does not support a submission class, IEAN must retain the handoff as pending or unavailable rather than fabricate a Registry record.

## 13. Commercial boundaries and responsible administration

Administration uses capability checks and, where applicable, commercial entitlements. These answer different questions. A capability determines whether the authenticated actor may perform a kind of action; an entitlement determines whether the workspace has access to the purchased feature or capacity. Neither removes the other requirement.

Billing, subscriptions, plan changes, invoices and commercial entitlement definitions remain owned by the Billing and Entitlements domains. Administration can enforce an entitlement for a membership, role-profile or IEAN operation, but it does not become the source of the commercial decision.

For reliable administration:

- Confirm the workspace and member identity before changing access.
- Keep base domain access, resource scope, elevated permissions and commercial entitlement separate.
- Review the exact published profile version and all nine domain values before assignment.
- Record a reason for privileged changes and verify who decided each elevated request.
- Preserve protected system baselines and the last eligible workspace owner.
- Treat invitation delivery, invitation acceptance and active membership as different states.
- Read the Settings implementation status before relying on a control surface.
- Treat unavailable, planned, partial, expired, blocked and pending states as distinct; do not infer success from a page being visible.
- Follow the source-owning domain when an underlying claim, evidence record, investigation, market observation or assessment needs correction.
- Never describe administrative access as a verification result, evidence substantiation, publication approval, investment recommendation or permission to override a canonical TTL workflow.

Administration is the workspace control plane for people, delegated access and configuration. Its reliability comes from narrow authority, explicit scope, protected baselines, independent decisions, capacity controls and an auditable history—not from a single administrator role that bypasses the rest of TTL.

<!-- CUSTOMER_GUIDEBOOK_END -->

## 14. Internal reviewer appendix — implementation findings and source register

<em>Internal review material — exclude this section from the public reader.</em>

### Audit findings

**ADM-01 — Administration is a workspace control plane, not an authorization override**

- Canonical route catalogue: `backend/app/api/routes/administration_v2.py`, `members_v2.py`, `roles_v2.py`, `workspace_settings_v2.py`.
- Access vocabulary: `backend/app/services/administration_v2/access_catalog.py`.
- The domain catalogue contains nine TTL domains. The dashboard is cross-domain; TVS is a Claim Operations-owned verification system.
- Administrative API surfaces combine workspace capabilities, explicit elevated-permission dependencies and optional mapped commercial entitlements. Page presence is not action authority.

**ADM-02 — Member lifecycle and invitation state are separate**

- Members API: `backend/app/api/routes/members_v2.py`.
- Membership services: `backend/app/services/administration_v2/membership_lifecycle.py`.
- UI: `frontend/src/app/workspace/[workspaceId]/members/page.tsx`.
- Membership lifecycle is active/suspended/revoked. The member route prevents self-suspension/self-revocation and preserves the last eligible owner.
- Invitation configuration is proposal state until governed acceptance. The UI avoids displaying raw invitation tokens after initial creation.
- Seat reservations and invitation/operation entitlement gates can reject otherwise structurally valid actions.

**ADM-03 — Base domain access and resource scopes**

- Members V2 default matrix uses all nine domains with No Access unless a profile or explicit grant configures otherwise.
- Base levels are NO_ACCESS, READ_ONLY and OPERATING.
- Scope categories include workspace, institution, fund, strategy, account, claim, investigation and record; non-workspace scopes require resource identity and may have effective/expiry times.
- Access replacement appends a new assignment version and retires the old assignment. Historical grants and decisions are preserved.

**ADM-04 — Access profiles are templates and immutable versions, not direct grants**

- Profile service: `backend/app/services/administration_v2/access_profiles.py`.
- Roles API: `backend/app/api/routes/roles_v2.py`.
- Eight active system templates: Workspace Owner, Workspace Administrator, Domain Operator, Reviewer, Approver, Auditor, Billing Administrator and Read-only Viewer.
- The former Reviewer / Approver identity is archived for new assignments; published version 1 and historical assignments are retained.
- The profile version stores a nine-domain base-access matrix. Elevated permissions are excluded from profile versions and require member-assignment grants.
- Custom profiles and profile versions are gated by the workspace role model and Entitlements V2. Published versions, not drafts, are eligible for assignment; profile-version lifecycle supports publish, retire and profile archive.

**ADM-05 — Elevated permissions are independent and fail closed**

- Action vocabulary: approve, publish, lock, export and administer.
- Domain/action pairs are restricted by `ELEVATED_PERMISSION_DOMAIN_ACTIONS`; unsupported pairs fail closed.
- A grant must match an active base grant in the same domain and scope. It is bound to resource scope and active period/expiry.
- Requests require a reason; approver/rejector cannot decide their own request; approval/rejection/revocation decisions write audit evidence. The action remains bounded by source-domain workflow policies.

**ADM-06 — Protected system baselines and founder bootstrap**

- Workspace Owner V1/V2 and customer pre-subscription baselines are registered protected system identities.
- Ordinary Members access replacement and lifecycle controls reject replacement/revocation of active protected baselines. A governed baseline-transition or ownership-transfer workflow is the intended path.
- Founder bootstrap eligibility is restricted to the active designated Workspace Owner V2 baseline; it is not inferred from role/profile naming.
- Customer pre-subscription is a distinct baseline and must not be conflated with owner authority.

**ADM-07 — Institutional Settings implementation maturity**

- API/service: `backend/app/api/routes/workspace_settings_v2.py`, `backend/app/services/workspace_settings_v2/service.py`.
- UI: `frontend/src/components/settings-v2/WorkspaceSettingsV2Page.tsx`.
- Source status map:
  - Operational: workspace identity, institutional profile, regional reporting, notifications, workspace lifecycle.
  - Partial: data governance.
  - Planned: public trust preferences.
- Workspace identity updates use a reason and expected current version (optimistic concurrency).
- Regional preferences cover timezone, language, date format and currency preference.
- Settings audit page returns a bounded page of workspace settings events and requires the audit-read capability. It is not a universal audit ledger.
- Billing/commercial settings remain outside Institutional Settings.

**ADM-08 — Data Governance controls have explicit limitations**

- UI: `frontend/src/components/settings-v2/DataGovernancePanel.tsx`.
- Classification changes are manual and reasoned; catalogue families can be controlled at account-security/platform scope, so a workspace administrator cannot classify or set retention for every record family.
- Retention policy versions are append-only and pass through submit, independent decision and explicit activation.
- Activation selects a governing policy version only. Record-level expiry evaluation, preservation-hold integration, archival execution and disposition remain disabled.

**ADM-09 — Workspace lifecycle is controlled, not destructive deletion**

- UI: `frontend/src/components/settings-v2/WorkspaceLifecyclePanel.tsx`.
- Supported request families depend on current state: suspend, quarantine, restore, release quarantine and logical decommission disposition.
- Assessment and approval are separate; execution requires approved status and safety evidence.
- Logical decommission changes the workspace state without hard delete, archive execution, cascade deletion or mutation of Billing V2/Entitlements V2. Workspace records and linked institutional history are preserved.

**ADM-10 — Audit surfaces are distinct and bounded**

- Settings service: `get_workspace_settings_audit_page` queries workspace-scoped setting events only.
- Audit & Integrity page: `frontend/src/app/workspace/[workspaceId]/audit-integrity/page.tsx` presents audit timeline, integrity registry, chain of custody and verification events using source services.
- The Digital Signatures tab explicitly states that no dedicated digital-signature registry is exposed.
- `frontend/src/app/workspace/[workspaceId]/audit-logs/page.tsx` remains a reserved/future implementation route. Do not advertise it as a complete audit log product.
- Audit coverage depends on actual emitted source events, available records and access policy.

**ADM-11 — IEAN owns the external participation boundary, not canonical evidence**

- README/contracts: `backend/app/services/administration_v2/iean/README.md`, `contracts.py`.
- Services: participant, invitation, request, submission, assurance, attestation and lifecycle services in `backend/app/services/administration_v2/iean/`.
- UI: `frontend/src/app/workspace/[workspaceId]/administration/page.tsx`.
- Participant types: REVIEWER, REFERENCE_PROVIDER, COUNTERPARTY_REPRESENTATIVE and EXTERNAL_VALIDATOR.
- Requests are exact claim-version-scoped and include evidence class, purpose, period and expiry. Invitations are request- and participant-scoped.
- Raw submission preservation and deterministic pre-canonicalization assurance do not themselves create Registry evidence or a TVS result.
- The IEAN-to-UEA bridge remains fail-closed when downstream canonical evidence support does not exist. Do not claim that IEAN always registers every submission class.

**ADM-12 — Billing and Entitlements remain independent owners**

- Administration entitlement policy: `backend/app/services/administration_v2/commercial_entitlements.py`.
- Membership capacity and commercial operation enforcement remain owned by Entitlements V2 and Billing V2.
- Administration reads/enforces the relevant entitlement gates but does not define subscriptions, commercial plans, invoice state or entitlement materialization.

### Focused source register

- `backend/app/api/routes/administration_v2.py`
- `backend/app/api/routes/members_v2.py`
- `backend/app/api/routes/roles_v2.py`
- `backend/app/api/routes/workspace_settings_v2.py`
- `backend/app/services/administration_v2/access_catalog.py`
- `backend/app/services/administration_v2/access_profiles.py`
- `backend/app/services/administration_v2/membership_lifecycle.py`
- `backend/app/services/administration_v2/commercial_entitlements.py`
- `backend/app/services/administration_v2/iean/README.md`
- `backend/app/services/administration_v2/iean/contracts.py`
- `backend/app/services/administration_v2/iean/participant_service.py`
- `backend/app/services/administration_v2/iean/request_service.py`
- `backend/app/services/administration_v2/iean/invitation_service.py`
- `backend/app/services/administration_v2/iean/submission_service.py`
- `backend/app/services/administration_v2/iean/assurance_service.py`
- `backend/app/services/administration_v2/iean/uea_bridge.py`
- `backend/app/services/workspace_settings_v2/service.py`
- `backend/app/services/workspace_settings_v2/sql`
- `frontend/src/app/workspace/[workspaceId]/members/page.tsx`
- `frontend/src/app/workspace/[workspaceId]/roles/page.tsx`
- `frontend/src/app/workspace/[workspaceId]/administration/page.tsx`
- `frontend/src/components/settings-v2/WorkspaceSettingsV2Page.tsx`
- `frontend/src/components/settings-v2/DataGovernancePanel.tsx`
- `frontend/src/components/settings-v2/WorkspaceLifecyclePanel.tsx`
- `frontend/src/app/workspace/[workspaceId]/audit-integrity/page.tsx`
- `frontend/src/app/workspace/[workspaceId]/audit-timeline/page.tsx`
- `frontend/src/app/workspace/[workspaceId]/audit-logs/page.tsx`
- `frontend/tests/administrationDomainStateAndActorContext.regression.mjs`
- `backend/tests/test_administration_v2_foundation_contracts.py`
- `backend/tests/test_administration_v2_members.py`
- `backend/tests/test_administration_v2_roles.py`
- `backend/tests/test_workspace_settings_v2_contract.py`
- `backend/tests/test_administration_v2_batch4_integration.py`
- `backend/app/services/administration_v2/iean/tests`

### Publication acceptance checklist

- [ ] Public asset contains only the marked customer article.
- [ ] The public asset exactly matches the customer section in this master source.
- [ ] The shared server-rendered reader loads the exact public asset at the canonical route.
- [ ] Domain 08 is the eighth and final public preview; Domains 01–07 remain unchanged.
- [ ] The article distinguishes membership, base access, resource scope, role-profile template and elevated action grant.
- [ ] The article explains protected owner/customer baselines and founder-bootstrap eligibility without overstating powers.
- [ ] Workspace Settings status labels match the server-owned maturity map.
- [ ] The article clearly states data-governance and public-trust-preference limitations.
- [ ] Workspace lifecycle is described as controlled state transition, not hard delete or cascade.
- [ ] Audit surfaces are not conflated; absence of a digital-signature registry and reserved Audit Logs route are accurately represented.
- [ ] IEAN is separated from canonical Evidence Registry, Claim Operations and TVS authority.
- [ ] Commercial plans, subscriptions and entitlement ownership remain distinct from member permissions.
- [ ] Guidebook regression, TypeScript, focused ESLint and production build pass before merge.
- [ ] Production deployment is verified before the final live review handoff.