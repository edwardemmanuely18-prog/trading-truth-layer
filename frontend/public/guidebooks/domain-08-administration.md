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