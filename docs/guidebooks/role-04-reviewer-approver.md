<!-- CUSTOMER_GUIDEBOOK_START -->

# Legacy Role — Reviewer / Approver

This is a historical combined system access profile. It is archived for new assignments. The separate Reviewer and Approver profiles now describe the two functions independently. The former published version and any member assignments made against it are retained for historical reconstruction.

## 1. Purpose and historical status

The combined Reviewer / Approver profile was a shared read-only starting point. It supported visibility for members performing review or preparing to make a separately authorized decision. The single profile name did not establish which responsibility a member performed, and it never granted the elevated Approve action by itself.

New assignments must use the separate Reviewer or Approver profile according to the member's actual institutional responsibility. The archived combined identity is retained only so that existing assignments and published version history remain understandable.

## 2. Retained nine-domain baseline

The historical published profile version has the following starting matrix:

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

This matrix belongs to the old published profile version. It must not be silently rewritten, relabelled as a Reviewer profile or treated as the current Approver profile.

## 3. Existing assignment records

Existing member assignments retain their original profile-version reference, scope, effective period and assignment history. Archiving the profile identity prevents new assignments through the active profile selector; it does not delete or rewrite existing assignment records.

Any transition from a legacy assignment to Reviewer or Approver must be performed through the governed profile-assignment process, with the member's actual duties, resource scope, reason and effective date reviewed and recorded. Do not assume that every historic combined-profile holder should become an Approver.

## 4. Elevated actions remain separate

The combined profile never embedded **Approve**, **Publish**, **Lock**, **Export** or **Administer** grants. Such actions remain separate member-assignment grants with domain, resource scope, effective period and workflow controls. An historic assignment must not be interpreted as evidence that one of these actions was granted.

## 5. New operating model

- **Reviewer** performs independent examination, traces evidence and lineage, documents exceptions and hands findings back to the source-owning operator.
- **Approver** examines a completed review package and decision conditions. A formal approval requires a separate effective Approve grant for the relevant domain/action and scope.
- Neither profile title alone grants a privileged action, and approval does not automatically authorize publication or locking.

## 6. Scope and reconstruction

When examining historic work, use the exact published profile version and member assignment that were effective at the time. Preserve original source, scope and decision records. A current active profile must not be substituted into a historic record merely because its responsibilities resemble the old combined role.

## 7. Handoffs

Historic work should be routed to the current source-owning operator, Reviewer or separately authorized Approver according to the outstanding task. Record the original combined-profile assignment as the historical access context and document any new assignment as a separate event.

## 8. Escalation

When a legacy member needs continued or changed access, review the actual duties and requested action. Assign the narrowest appropriate active profile and, where necessary, request a separate elevated permission through the approved workflow. Do not reactivate the combined profile for convenience.

## 9. Important limitations

This page explains the retained historical profile only. It is not an active assignment option, does not authorize new assignments, and does not override the current authorization model.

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

- Legacy profile code: `reviewer_approver`.
- Historical display name: **Reviewer / Approver**.
- Current status: archived for new assignments. The original published version and any historic member assignments remain retained. New assignments use `reviewer` or `approver`.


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
