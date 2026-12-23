# Role 07 — Read-only Viewer

<!-- CUSTOMER_GUIDEBOOK_START -->

A workspace-wide read-only starting point across all nine domains. Resource-level and confidentiality restrictions still apply. No create, edit, submit, approve, publish, lock, export or administer authority is implied.

## 1. Purpose and use

The Read-only Viewer can inspect authorized information made available within the member's assigned scope. The profile supports awareness and read-only visibility without authorizing changes to source records, operational workflows or institutional decisions.

This guide explains the system profile's starting access baseline. It is not an individual member authorization certificate, and it does not replace the workspace's current assignment, resource scope or the operating rules of the domain that owns a record.

## 2. Nine-domain access baseline

The profile template starts with the following base-access matrix:

| TTL domain | Base access |
| --- | --- |
| Dashboard | Read-only |
| Evidence Acquisition | Read-only |
| Evidence Registry | Read-only |
| Claim Operations | Read-only |
| Market Environment | Read-only |
| Trust Intelligence | Read-only |
| Institutional Investigation Centre (IIS) | Read-only |
| Public Trust Layer | Read-only |
| Administration | Read-only |

The three base levels have distinct meanings:

- **No Access** — the profile does not provide base access to that domain.
- **Read-only** — the member may inspect eligible information within the effective assignment and permitted scope.
- **Operating** — the member may perform supported operational steps where the owning domain workflow and separate authorization checks allow them.

The matrix is a starting template. A member's effective access depends on the exact published profile version assigned to that member, any permitted member-specific overrides, the applicable scope and effective period, and the owning domain's controls.

## 3. Practical responsibilities

The following practices describe the intended use of this profile:

- Select the correct workspace and inspect only records made available under the effective assignment and scope.
- Read source, status and lineage information before relying on a record.
- Treat unavailable or redacted information as outside the current access boundary, not as evidence that the underlying record does not exist.
- Route correction requests, submissions and operational tasks to the source-owning domain or an appropriately assigned operator.
- Request a formal profile or scope review when additional access is required; never share credentials or use another member's session.

## 4. Authority and elevated actions

Base domain access and elevated permission are separate. The actions **Approve**, **Publish**, **Lock**, **Export** and **Administer** are not embedded in this nine-domain profile matrix. Each requires a separate valid grant for a supported domain/action combination, together with the applicable resource scope and effective period.

A valid grant does not remove the owning domain's workflow requirements. Independent review, recipient and disclosure rules, canonical record controls, data classification and export rules continue to apply. Unsupported domain/action combinations must be denied.

Read-only permits inspection only. It does not authorize record creation or modification, workflow submission or decision, canonical locking, public publication, export or administration. Confidentiality and resource-level controls may further restrict the information visible to the member.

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

The viewer sends questions or correction requests to the appropriate operator, reviewer or workspace administrator. The member should identify the relevant record and issue without changing the record or treating a request as authorization.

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

- Profile code: `read_only_viewer`.
- Display name: **Read-only Viewer**.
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
