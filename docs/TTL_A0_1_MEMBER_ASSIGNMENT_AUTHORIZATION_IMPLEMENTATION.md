# TTL Authorization Consolidation - A0.1 Member Assignment Foundation

**Patch:** `TTL_A0_1_MEMBER_ASSIGNMENT_AUTHORIZATION_PATCH_1.0.0`  
**Status:** Local source patch only; not deployed  
**Database changes:** None  
**Production changes:** None

## 1. Purpose

A0.1 changes the shared V2 internal-workspace authorization context so that explicit Administration V2 member access assignments, rather than `WorkspaceMembership.role`, provide the workspace-level V2 capabilities.

The legacy role column remains in the schema as a compatibility field. The legacy authorization adapter is retained for any remaining non-member compatibility consumers; it is no longer used by `get_v2_workspace_authorization()` for internal workspace members.

## 2. Files changed

- `backend/app/api/authorization_v2_deps.py`
- `backend/app/api/routes/workspaces.py`
- `backend/app/services/administration_v2/access_catalog.py`
- `backend/app/services/administration_v2/access_profiles.py`
- `backend/app/services/administration_v2/membership_lifecycle.py`
- `backend/tests/test_g0_p0_a_authorization_contract.py`

## 3. New files

- `backend/app/services/authorization_v2/member_access_resolver.py`
- `backend/tests/test_authorization_v2_member_assignment_enforcement.py`
- `backend/sql/TTL_A0_1_MEMBER_ASSIGNMENT_COVERAGE_PREFLIGHT.sql`

## 4. Enforcement behavior

The resolver requires all of the following before producing an internal workspace authorization context:

1. Membership status is exactly `active`.
2. The membership and requested workspace IDs match.
3. Exactly one active, time-effective V2 assignment exists for that membership and workspace.
4. The assignment belongs to the same membership and workspace.
5. Only active, time-effective domain grants with valid, matching scope records contribute access.
6. Only workspace-scoped base grants are converted to workspace-wide capabilities.
7. Conflicting concurrent base levels for a domain fail closed for that domain.
8. Elevated approval capabilities require a separate active, approved, time-effective, workspace-scoped elevated grant with approval metadata. Other approved elevated action keys are preserved in the effective action set for route-specific handling; only currently registered fine-grained capabilities are projected into the capability set.

The RLS user/workspace context is set after membership has been verified and before the resolver reads RLS-protected assignment, grant and scope rows. Setting this database scope does not itself grant an application capability.

## 5. Domain-level guard

`require_v2_domain_access(domain, minimum_level)` is added for registered domains that do not yet have a fine-grained capability vocabulary. It checks the effective workspace-wide base assignment level:

- `read_only` satisfies a read requirement.
- `operating` satisfies both read and operating requirements.
- `no_access`, unknown values, missing values, resource-only grants, and insufficient levels are denied with HTTP 403.

`require_v2_workspace_access()` is explicitly documented as a membership-and-assignment presence guard only. It must not be used as the sole guard for a protected domain operation. A protected route must use a capability dependency or a domain-level dependency. Migrating all legacy routes to these guards is A0.2, not A0.1.

## 6. Initial assignment provisioning

The canonical workspace-owner domain baseline is now defined once in `administration_v2/access_catalog.py` and reused by the workspace-owner access profile.

New workspace creation explicitly requests that owner baseline. The provisioning helper no longer examines `WorkspaceMembership.role`; callers must pass `owner_baseline=True` when they are creating the initial owner assignment. Non-owner initial assignments default to `no_access` until an explicit access profile or assignment is applied.

No startup bootstrap routine was modified. This avoids adding automatic membership or assignment writes during application startup against the currently shared production Neon database.

## 7. Important limitations

A0.1 is not the complete read-only bypass fix. Legacy route guards remain for the next remediation batch, including the membership-only workspace helper and legacy imports/trades routes found in the supplied audit snapshot. Until those routes are migrated in A0.2, some legacy endpoints may still bypass V2 assignment enforcement.

The resolver fails closed when an existing active membership has no active V2 assignment. Therefore, existing memberships must be reviewed and covered by a deliberate assignment backfill before this code is deployed. This patch does not infer existing users' access from the legacy role column and does not include an automatic backfill.

Resource-scoped grants are not elevated to workspace-wide capabilities. A future resource-aware guard must check the target resource and exact scope before allowing resource-scoped operations.

## 8. Database preflight

`backend/sql/TTL_A0_1_MEMBER_ASSIGNMENT_COVERAGE_PREFLIGHT.sql` is SELECT-only. It aggregates memberships by workspace and membership status and reports how many have an effective active assignment. It does not reveal email addresses, tokens, or other personal data and does not modify records.

Do not run any backfill or data-changing SQL as part of A0.1. Existing membership assignment coverage must be reviewed before the final coordinated V2 deployment. No Alembic migration is included.

## 9. Test results

Validation performed against the supplied source snapshot:

- 33 focused member-assignment resolver, provisioning and domain-access tests passed.
- 12 existing/updated V2 authorization contract tests passed.
- Python compilation passed for all modified and new Python files.

The build container did not include `python-jose` and `passlib`; for the 12 router contract tests only, those unrelated import dependencies were stubbed at import time. No token, password-hashing, or cryptographic behavior was exercised by those stubs. The user's backend requirements declare those dependencies; run the supplied test commands in the project's `.venv` to validate against the installed packages.

## 10. Installation and test safety

The installer verifies the audited baseline hashes of every existing target file and verifies patch hashes before writing. It backs up modified files under Downloads and rolls back on installation verification failure. It stops on any baseline mismatch or if a new-file destination already exists.

For tests, temporarily override `DATABASE_URL` with `sqlite://` in the PowerShell process and restore it afterward. Do not start the API or run a write-capable integration test against the current local `.env`: local development and Render currently use the same production Neon database.

Do not deploy A0.1 alone. Complete A0.2 route enforcement, entitlement/workspace/billing consolidation, member and billing/settings UI, and integrated regression validation before the coordinated production V2 release.

## 11. Preserved areas

This batch does not delete or rewrite:

- `authorization_v2/legacy_adapter.py` (retained as a temporary compatibility bridge pending consumer migration)
- `services/billing/core/` or `models/billing/` (ownership remains unresolved)
- `TrustIntelligenceLegacyBridge.tsx` (retain until TI05 has a native V2 replacement)
- `main.py` startup/bootstrap behavior
- `services/entitlements.py`, `workspaces.py` legacy routes beyond the new-workspace owner initialization, or `billing.py` monoliths

All existing user modifications and untracked files outside the listed patch targets must remain untouched.
