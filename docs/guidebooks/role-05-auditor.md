# Role 05 — Auditor

<!-- CUSTOMER_GUIDEBOOK_START -->

A read-only inspection baseline across all nine TTL domains. It includes no operational modification or privilege-administration authority. Resource scope, confidentiality and audit-surface coverage continue to apply.

## 1. Purpose and use

The Auditor examines available records and histories across TTL to assess whether activity is traceable, appropriately controlled and supported by source evidence. The profile is observational: audit findings are documented through the institution's audit process and routed to the domain that owns the record or control.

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

- Confirm the audit mandate, review period, subject and permitted resource scope before inspecting records.
- Trace relevant records to their source, version, lineage, workflow decisions and available change history.
- Distinguish a missing record from one outside the auditor's scope or unavailable in the particular audit surface being viewed.
- Record exceptions and supporting evidence references without modifying canonical or operational records.
- Refer proposed corrections to the source-owning domain and preserve independence from the activity under examination.

## 4. Authority and elevated actions

Base domain access and elevated permission are separate. The actions **Approve**, **Publish**, **Lock**, **Export** and **Administer** are not embedded in this nine-domain profile matrix. Each requires a separate valid grant for a supported domain/action combination, together with the applicable resource scope and effective period.

A valid grant does not remove the owning domain's workflow requirements. Independent review, recipient and disclosure rules, canonical record controls, data classification and export rules continue to apply. Unsupported domain/action combinations must be denied.

Read-only access does not guarantee access to every confidential record, resource or audit event. Individual audit surfaces have bounded coverage; a settings panel or timeline must not be treated as a complete ledger of all TTL activity. This profile does not grant Export or Administer, and the existence of an audit view does not imply a dedicated digital-signature registry or universal event coverage.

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

Audit observations are sent to the accountable owner or source-owning domain with the exact record references and review context. Remediation is performed by an appropriately assigned operator and reviewed through the applicable control; the auditor does not silently amend the source record.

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

- Profile code: `auditor`.
- Display name: **Auditor**.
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
