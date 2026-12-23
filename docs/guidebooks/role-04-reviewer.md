<!-- CUSTOMER_GUIDEBOOK_START -->

# Role 04 — Reviewer

An independent examination profile. The Reviewer assesses assigned records, supporting evidence, lineage and control exceptions, then returns review findings to the source-owning operator. The base profile is read-only and does not grant decision-writing or elevated action authority.

## 1. Purpose and use

The Reviewer performs a structured and independent examination of work submitted for review. The function is to assess whether the record is complete, internally consistent, traceable to its source and supported by the evidence required by the owning workflow. The Reviewer records observations and findings; the source-owning operator remains responsible for corrections.

This guide explains the system profile's starting access baseline. It is not an individual member authorization certificate and does not replace the member's current assignment, resource scope, effective period or the operating rules of the domain that owns a record.

## 2. Nine-domain access baseline

| TTL domain | Base access |
| --- | --- |
| Dashboard | Read-only |
| Evidence Acquisition | No Access |
| Evidence Registry | Read-only |
| Claim Operations | Read-only |
| Market Environment | No Access |
| Trust Intelligence | Read-only |
| Institutional Investigation Centre (IIS) | Read-only |
| Public Trust Layer | Read-only |
| Administration | No Access |

The three base levels have distinct meanings:

- **No Access** — the profile does not provide base access to that domain.
- **Read-only** — the member may inspect eligible information within the effective assignment and permitted scope.
- **Operating** — the member may perform supported operational steps where the owning domain workflow and separate authorization checks allow them.

The matrix is a starting template. A member's effective access depends on the exact published profile version assigned to that member, any permitted member-specific overrides, the applicable scope and effective period, and the owning domain's controls.

## 3. Practical responsibilities

- Confirm that the exact workspace, claim version, case or public-trust record is within the assigned review scope.
- Trace the item to its source evidence, collection metadata, version, lineage and relevant prior decisions.
- Assess completeness, consistency, freshness and compliance with the criteria that apply to the current review step.
- Document missing evidence, conflicting information, control exceptions and unresolved conditions with precise record references.
- Return incomplete or deficient work to the source-owning operator with findings and the evidence needed to resolve each issue.
- Preserve independence from the preparation or modification of the item under review.

## 4. Authority and elevated actions

Base domain access and elevated permission are separate. The actions **Approve**, **Publish**, **Lock**, **Export** and **Administer** are not embedded in this nine-domain profile matrix. Each requires a separate valid grant for a supported domain/action combination, together with the applicable resource scope and effective period.

A valid grant does not remove the owning domain's workflow requirements. Independent review, recipient and disclosure rules, canonical record controls, data classification and export rules continue to apply. Unsupported domain/action combinations must be denied.

The Reviewer profile is intentionally Read-only in its accessible domains. It does not authorize changes to canonical evidence, modifications to computed Trust Intelligence results, case-state changes, formal approval, publication or locking. Review findings are not approval decisions. The Reviewer must not approve their own elevated-permission request.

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

The Reviewer sends the review result and supporting references to the source-owning operator. The operator resolves identified gaps and resubmits the item through the applicable workflow. Only after the required review is complete may a separate decision-maker assess approval readiness. A Reviewer does not convert a completed examination into an approval.

Do not substitute one domain's visibility for another domain's authority. Collection does not establish evidence validity, registration does not establish verification, Operating access does not override computed assessments, and preparation of a public-trust draft does not publish it.

## 7. Escalation when the baseline is insufficient

When a task is blocked, stop at the authorization boundary. Identify the workspace, record or resource, requested action, current assignment and missing access level. Submit a scoped access request through the approved workspace process. Do not broaden the request beyond the operational need, and do not work around a denial.

Where a reviewer, owner or administrator must make a decision, use the designated workflow and preserve the evidence and reason for the handoff. Submitting an access request does not mean that the request has been approved.

## 8. Operational completion checklist

- Confirm the member assignment, published profile version and exact resource scope.
- Verify the review criteria and version applicable to the item.
- Trace material findings to source records and preserve supporting references.
- Record deficiencies and route them to the source-owning operator.
- Do not modify the source record or record a formal approval through read-only access.

## 9. Important limitations

This profile documents the review function and its read-only starting matrix. It does not create a universal reviewer credential, a new review event type or a direct capability mapping. A page-level review action, where supported, remains subject to the owning domain's workflow and separate authorization. The actual member assignment and effective scope remain decisive.

<!-- CUSTOMER_GUIDEBOOK_END -->

## 10. Internal reviewer appendix — source mapping

This appendix is maintained in the master source and is not part of the public reader.

### Canonical profile source

- System profile definition: `backend/app/services/administration_v2/access_profiles.py`.
- Domain and access vocabulary: `backend/app/services/administration_v2/access_catalog.py`.
- Assignment resolution: `backend/app/services/authorization_v2/member_access_resolver.py` and `backend/app/api/authorization_v2_deps.py`.
- Roles API: `backend/app/api/routes/roles_v2.py`.
- Member lifecycle: `backend/app/services/administration_v2/membership_lifecycle.py`.

### Source identity and baseline

- Profile code: `reviewer`.
- Display name: **Reviewer**.
- The published profile version contains only the source-defined nine-domain base matrix. It contains no elevated permission grant.
- This active profile is dedicated to independent examination and finding handoff; review does not imply a formal approval decision.

### Authorization controls to retain

- Active membership, exact workspace match and exactly one active, time-effective assignment are required.
- Only active, time-effective domain grants with matching scope contribute to effective access.
- Resource-scoped access stays resource-scoped; it cannot be widened to workspace scope by the profile title.
- Commercial entitlements, source-domain workflow policy, canonical integrity and mandatory review remain independent controls.
- Elevated actions are separate member-assignment grants. Unsupported domain/action combinations fail closed.
- Published profile versions and historic assignments must remain reconstructable.

### Source verification record

- [ ] Public matrix matches the canonical system profile definition.
- [ ] Public article excludes source paths and internal implementation details.
- [ ] Public article exactly matches the marked customer section.
- [ ] Dedicated reader loads only the public article asset.
- [ ] Guidebook Centre links to the reader.
- [ ] Regression, TypeScript, focused ESLint and production build pass before merge.
