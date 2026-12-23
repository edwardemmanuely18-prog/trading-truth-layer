<!-- CUSTOMER_GUIDEBOOK_START -->

# Role 03 — Domain Operator

An illustrative fund-operations baseline. Operating is limited to Evidence Acquisition, Evidence Registry and Claim Operations. Dashboard, Market Environment, Trust Intelligence and IIS are Read-only; Public Trust Layer and Administration are No Access.

## 1. Purpose and use

The Domain Operator performs permitted preparation and processing within Evidence Acquisition, Evidence Registry and Claim Operations. The role supports the controlled movement from authorized source collection, through canonical record handling, to claim preparation and submission for the applicable review and verification process.

This guide explains the system profile's starting access baseline. It is not an individual member authorization certificate, and it does not replace the workspace's current assignment, resource scope or the operating rules of the domain that owns a record.

## 2. Nine-domain access baseline

The profile template starts with the following base-access matrix:

| TTL domain | Base access |
| --- | --- |
| Dashboard | Read-only |
| Evidence Acquisition | Operating |
| Evidence Registry | Operating |
| Claim Operations | Operating |
| Market Environment | Read-only |
| Trust Intelligence | Read-only |
| Institutional Investigation Centre (IIS) | Read-only |
| Public Trust Layer | No Access |
| Administration | No Access |

The three base levels have distinct meanings:

- **No Access** — the profile does not provide base access to that domain.
- **Read-only** — the member may inspect eligible information within the effective assignment and permitted scope.
- **Operating** — the member may perform supported operational steps where the owning domain workflow and separate authorization checks allow them.

The matrix is a starting template. A member's effective access depends on the exact published profile version assigned to that member, any permitted member-specific overrides, the applicable scope and effective period, and the owning domain's controls.

## 3. Practical responsibilities

The following practices describe the intended use of this profile:

- Confirm that the source, provider connection, purpose and relevant resource scope are authorized before acquisition.
- Record acquisition outcomes accurately, including incomplete, failed or unavailable collection; successful collection does not prove that the material is valid.
- Prepare evidence records with the required source, metadata and lineage context while preserving Registry integrity controls.
- Prepare and submit claims only within the supported claim type, subject, account and observation-period scope.
- Use read-only Market Environment, Trust Intelligence and IIS information as bounded context; do not rewrite their observations, computed assessments or case records.

## 4. Authority and elevated actions

Base domain access and elevated permission are separate. The actions **Approve**, **Publish**, **Lock**, **Export** and **Administer** are not embedded in this nine-domain profile matrix. Each requires a separate valid grant for a supported domain/action combination, together with the applicable resource scope and effective period.

A valid grant does not remove the owning domain's workflow requirements. Independent review, recipient and disclosure rules, canonical record controls, data classification and export rules continue to apply. Unsupported domain/action combinations must be denied.

Operating permits only supported operational steps in the owning domain, such as eligible create, edit or submit actions. It does not imply Approve, Publish, Lock, Export or Administer. The baseline has no Public Trust Layer or Administration access, so external disclosure and workspace access administration are not operator responsibilities.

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

Acquisition exceptions are routed to the source/provider owner. Canonical evidence questions go to Registry reviewers. Claim questions and verification state go through Claim Operations and TVS. Where an item requires an independent review or decision, the operator submits the complete record and waits for the designated decision rather than treating submission as approval.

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

- Profile code: `domain_operator`.
- Display name: **Domain Operator**.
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
