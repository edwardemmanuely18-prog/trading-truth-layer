<!-- CUSTOMER_GUIDEBOOK_START -->

# Role 05 — Approver

A formal decision-readiness profile. The Approver examines a completed review package and the conditions required by its owning workflow before making a separately authorized institutional decision. The base profile is read-only; it does not itself grant Approve.

## 1. Purpose and use

The Approver considers whether an item is ready for a formal institutional decision. The function begins after the source-owning operator has assembled the item and the required independent review has been completed. The Approver checks the decision criteria, review findings, unresolved exceptions and supporting evidence, then uses the designated workflow only when a separate effective decision grant authorizes the exact action.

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

- Confirm the exact item, version, workspace, resource scope and decision being requested.
- Check that the required independent review has been completed and that the review record is linked to the submitted version.
- Assess whether mandatory evidence, eligibility conditions, policy gates and unresolved exceptions satisfy the owning workflow's decision criteria.
- Distinguish a decision-ready item from an item that is complete only in a clerical or submission sense.
- Where the workflow permits, record an approval, rejection or return decision with its rationale only after verifying the separate elevated grant.
- Preserve decision provenance, effective period, scope and required audit context.

## 4. Authority and elevated actions

Base domain access and elevated permission are separate. The actions **Approve**, **Publish**, **Lock**, **Export** and **Administer** are not embedded in this nine-domain profile matrix. Each requires a separate valid grant for a supported domain/action combination, together with the applicable resource scope and effective period.

A valid grant does not remove the owning domain's workflow requirements. Independent review, recipient and disclosure rules, canonical record controls, data classification and export rules continue to apply. Unsupported domain/action combinations must be denied.

The Approver profile supplies decision-readiness visibility, not automatic decision authority. **Approve** is a separate member-assignment grant for a supported domain/action pair and resource scope. **Publish** and **Lock** are also separate grants and are not implied by approval. The workflow may require different authorized people for review, approval and publication. An Approver must not decide their own elevated-permission request or bypass mandatory independent review.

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

If the package does not satisfy the required conditions, the Approver returns it through the owning workflow with the reason and outstanding conditions. If the conditions are satisfied and the separate grant is effective, the Approver records the authorized decision. Subsequent publication, disclosure, canonical locking or other controlled transitions remain with their separately authorized workflow actors.

Do not substitute one domain's visibility for another domain's authority. Collection does not establish evidence validity, registration does not establish verification, Operating access does not override computed assessments, and preparation of a public-trust draft does not publish it.

## 7. Escalation when the baseline is insufficient

When a task is blocked, stop at the authorization boundary. Identify the workspace, record or resource, requested action, current assignment and missing access level. Submit a scoped access request through the approved workspace process. Do not broaden the request beyond the operational need, and do not work around a denial.

Where a reviewer, owner or administrator must make a decision, use the designated workflow and preserve the evidence and reason for the handoff. Submitting an access request does not mean that the request has been approved.

## 8. Operational completion checklist

- Confirm the exact submitted version and the assigned decision scope.
- Verify the independent review and all mandatory workflow gates.
- Inspect unresolved exceptions and confirm the evidence supports the requested decision.
- Verify the separate, effective Approve grant for the exact domain, action and resource.
- Record the decision rationale in the authorized workflow; do not treat approval as publication or locking.

## 9. Important limitations

This profile does not widen base domain access or seed an Approve grant. The actual decision capability is derived from a separate effective grant and the owning workflow's controls. An assigned Approver profile without that grant remains read-only for the purposes of formal approval. A successful approval does not automatically authorize publication, export or canonical record locking.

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

- Profile code: `approver`.
- Display name: **Approver**.
- The published profile version contains only the source-defined nine-domain base matrix. It contains no elevated permission grant.
- This active profile is dedicated to decision-readiness; a separate effective Approve grant and the owning workflow are required for any approval decision.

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
