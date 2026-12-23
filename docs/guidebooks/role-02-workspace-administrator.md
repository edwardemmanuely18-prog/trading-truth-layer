# Role 02 — Workspace Administrator

<!-- CUSTOMER_GUIDEBOOK_START -->

A delegated workspace administration baseline. Dashboard is Read-only and Administration is Operating; the other seven operational domains are No Access. It does not confer ownership, verification authority or unrestricted domain access.

## 1. Purpose and use

The Workspace Administrator supports the controlled operation of workspace membership, access configuration and permitted institutional settings. The profile intentionally limits operational access to Administration rather than granting broad authority over the business records administered by the workspace.

This guide explains the system profile's starting access baseline. It is not an individual member authorization certificate, and it does not replace the workspace's current assignment, resource scope or the operating rules of the domain that owns a record.

## 2. Nine-domain access baseline

The profile template starts with the following base-access matrix:

| TTL domain | Base access |
| --- | --- |
| Dashboard | Read-only |
| Evidence Acquisition | No Access |
| Evidence Registry | No Access |
| Claim Operations | No Access |
| Market Environment | No Access |
| Trust Intelligence | No Access |
| Institutional Investigation Centre (IIS) | No Access |
| Public Trust Layer | No Access |
| Administration | Operating |

The three base levels have distinct meanings:

- **No Access** — the profile does not provide base access to that domain.
- **Read-only** — the member may inspect eligible information within the effective assignment and permitted scope.
- **Operating** — the member may perform supported operational steps where the owning domain workflow and separate authorization checks allow them.

The matrix is a starting template. A member's effective access depends on the exact published profile version assigned to that member, any permitted member-specific overrides, the applicable scope and effective period, and the owning domain's controls.

## 3. Practical responsibilities

The following practices describe the intended use of this profile:

- Verify the selected workspace and member identity before processing membership, invitation or access work.
- Distinguish invitation proposal, acceptance and active membership; do not report an invitation as an active member.
- Inspect the exact published access-profile version, scope, effective period and any member-specific override before a change is treated as effective.
- Use only Administration operations permitted by the administrator's own effective capabilities and commercial entitlements.
- Refer evidence, claims, market observations, intelligence assessments, investigations and public disclosure work to members assigned to those domains.

## 4. Authority and elevated actions

Base domain access and elevated permission are separate. The actions **Approve**, **Publish**, **Lock**, **Export** and **Administer** are not embedded in this nine-domain profile matrix. Each requires a separate valid grant for a supported domain/action combination, together with the applicable resource scope and effective period.

A valid grant does not remove the owning domain's workflow requirements. Independent review, recipient and disclosure rules, canonical record controls, data classification and export rules continue to apply. Unsupported domain/action combinations must be denied.

Administration Operating is bounded by explicit delegated functions. It does not create ownership, universal access to Administration, or authority to approve every privileged request. Profile management, elevated-permission decisions, ownership transfer and protected lifecycle actions remain subject to their own capability, entitlement, scope and governance checks.

## 5. Assignment, scope and effective access

Before relying on an assignment, confirm all of the following:

- The member is active in the intended workspace.
- The assignment is active, time-effective and associated with that same member and workspace.
- The exact published profile version and any recorded override match the access being relied upon.
- The applicable scope is explicit. TTL scopes can be workspace, institution, fund, strategy, account, claim, investigation or record level; a narrower scope does not become workspace-wide access.
- The requested feature or operation is included in the workspace's applicable commercial entitlements and capacity.

A profile name alone is not proof that a member has access. A page being visible is not proof that every action on that page is authorized.

## 6. Handoffs and source ownership

Work should be handed to the domain that owns the record or decision. Evidence Acquisition owns collection and source operations; the Evidence Registry owns canonical evidence records and integrity; Claim Operations owns claim lifecycle and its verification process; Market Environment owns its observations and classifications; Trust Intelligence owns its computed assessment; IIS owns case-scoped investigation work; Public Trust Layer owns public representation and disclosure; Administration owns internal workspace access and delegated configuration.

Membership and profile changes stay within Administration. Any requested action on evidence, claims, market data, Trust Intelligence, IIS or PTL must be handed to the source-owning domain and an appropriately assigned operator or reviewer. Subscription, invoice and plan changes are handed to Billing and Entitlements.

Do not substitute one domain's visibility for another domain's authority. Collection does not establish evidence validity, registration does not establish verification, Operating access does not override computed assessments, and preparation of a public-trust draft does not publish it.

## 7. Escalation when the baseline is insufficient

When a task is blocked, stop at the authorization boundary. Identify the workspace, record or resource, requested action, current assignment and missing access level. Submit a scoped access request through the approved workspace process. Do not broaden the request beyond the operational need, and do not work around a denial.

Where a reviewer, owner or administrator must make a decision, use the designated workflow and preserve the evidence and reason for the handoff. Submitting an access request does not mean that the request has been approved.

## 8. Operational completion checklist

Before starting:
- Confirm active membership and the selected workspace.
- Read the exact published profile version and assigned resource scope.
- Check domain access, action-specific permission and commercial entitlement separately.

During work:
- Keep source records and decisions with their owning domains.
- Preserve required evidence, version and audit context.
- Stop when a workflow, scope or independent-review gate is not satisfied.

At handoff:
- Identify the receiving role or source-owning domain.
- State what was completed, what remains pending and which evidence supports the handoff.
- Do not mark a blocked or unapproved item as complete.

## 9. Important limitations

This guide explains a system profile baseline, not every possible custom assignment or every page-level control. A workspace may use a different published version, a narrower resource scope, a recorded member override or additional mandatory controls. The current member assignment and the authorization decision for the requested operation remain decisive.

<!-- CUSTOMER_GUIDEBOOK_END -->

## 10. Internal reviewer appendix — source mapping

This appendix belongs to the internal master source and is not part of the public reader.

### Canonical profile source

- System profile definition: `backend/app/services/administration_v2/access_profiles.py`.
- Domain and access vocabulary: `backend/app/services/administration_v2/access_catalog.py`.
- Member authorization and assignment resolution: `backend/app/services/authorization_v2/member_access_resolver.py` and `backend/app/api/authorization_v2_deps.py`.
- Roles and Permissions routes: `backend/app/api/routes/roles_v2.py`.
- Member lifecycle and assignment services: `backend/app/services/administration_v2/membership_lifecycle.py`.
- Foundational authorization explanation: `docs/TTL_A0_1_MEMBER_ASSIGNMENT_AUTHORIZATION_IMPLEMENTATION.md`.

### Source identity and baseline

- Profile code: `workspace_administrator`.
- Display name: **Workspace Administrator**.
- The customer article's matrix reflects the source-defined nine-domain starting template. Profiles are reusable templates, not member authorization decisions; elevated grants are excluded from the profile version.


### Authorization controls to retain

- Internal workspace authorization requires active membership, exact membership/workspace matching and exactly one active, time-effective assignment.
- Only active, time-effective domain grants with matching scope contribute to effective access.
- Only workspace-scoped base grants are projected as workspace-wide capabilities; resource-scoped access stays resource-scoped.
- Missing or conflicting base access fails closed.
- Commercial entitlements, quotas, source-domain workflow policy, canonical integrity and mandatory review remain independent checks.
- Elevated actions are separate member-assignment grants. Supported domain/action pairs are restricted; unsupported combinations fail closed.
- Published profile versions and historic assignments must remain reconstructable. Never treat the display name as the authorization key.

### Source verification record

- [ ] Public matrix compared with `SYSTEM_ACCESS_PROFILE_TEMPLATES`.
- [ ] Public article excludes source paths, internal identifiers and implementation appendix.
- [ ] Public article exactly matches the marked customer section.
- [ ] Dedicated reader loads only the public article asset.
- [ ] Role-based Guidebooks family links to the reader.
- [ ] Regression, TypeScript, focused ESLint and production build pass before merge.
