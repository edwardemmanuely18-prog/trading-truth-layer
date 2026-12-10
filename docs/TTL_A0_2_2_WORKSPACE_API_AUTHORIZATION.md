# TTL A0.2.2 — Workspace API Authorization

**Package:** `TTL_A0_2_2_WORKSPACE_API_AUTHORIZATION_PATCH_1.0.0`  
**Roadmap:** A0.2 — legacy API authorization migration  
**Install mode:** local source only; do not deploy independently

## Purpose

Move the remaining active workspace-scoped handlers in `workspaces.py` from the legacy workspace context/capability checks to the canonical Administration V2 member-assignment resolver. Use the domain access matrix as the authorization boundary and verify that resource identifiers cannot cross workspace boundaries.

## Authorization matrix

| API area | Read operations | Mutations |
|---|---|---|
| Workspace dashboard and snapshot | `dashboard: read_only` | — |
| Workspace settings, usage, entitlements and governance | `administration: read_only` | Settings and plan simulation require `administration: operating` |
| Broker connections, discovered accounts, adapters | `evidence_acquisition: read_only` | Create, verify and discover require `evidence_acquisition: operating` |
| Import jobs and sync jobs | `evidence_acquisition: read_only` | Create/execute sync and upload import require `evidence_acquisition: operating` |

Plan simulation remains separately restricted to `ENABLE_PLAN_SIMULATION=true` and an internal workspace. Because it is an internal-only control, its API dependency requires Administration Operating access.

For internal workspaces, broker connection listing/creation/verification/discovery and import upload also require Administration Operating access. This replaces the legacy role-based internal-workspace check.

## Changes

1. All workspace-ID routes retained in `workspaces.py` now receive a `V2WorkspaceAuthorization` dependency through `require_v2_domain_access`.
2. Read-only routes and mutation routes use separate domain access levels.
3. Workspace listing filters out inactive memberships. The returned `workspace_role` value remains only as a display-compatibility field; it is not used to authorize an operation.
4. Workspace creation continues to provision an explicit V2 owner-baseline assignment using `ensure_initial_membership_assignment`; it does not use the legacy role as the permission source.
5. Internal-workspace checks use effective Administration Operating access rather than `WorkspaceMembership.role`.
6. Broker connection lookups for verify/discover/accounts and sync-job creation/execution bind the resource ID to the path `workspace_id`. Foreign-workspace identifiers return 404.
7. Duplicate legacy member and invitation handlers were removed from `workspaces.py`. `members_v2_router` and `workspace_invites_router` already own those paths and are registered before `workspaces_router` in `app/main.py`; the V2 handlers remain authoritative.
8. The authenticated `/api/debug/whoami` compatibility endpoint remains for later route retirement review.

## Existing-member assignment prerequisite

This patch does not create, infer, backfill, or modify membership assignments. The V2 authorization dependency intentionally denies a membership without one effective active V2 assignment.

The previously inspected coverage was 19 active memberships, with 18 lacking an effective assignment. Franc's workspace 13 contains one active owner membership and no other recorded members, but that owner membership also has no V2 assignment. The user's instruction not to backfill existing members is respected by this patch. Consequently, Franc and all other existing memberships without an effective assignment will receive HTTP 403 from these V2-protected APIs until an explicit assignment is separately provisioned and approved. This is a coordinated-release blocker, not a reason to infer access from the legacy role.

## Validation

The package includes 14 static contract tests covering:

- read-only versus operating domain dependencies;
- complete V2 dependency coverage for workspace-ID routes;
- removal of legacy membership/owner authorization helpers;
- Administration Operating checks for internal workspace controls;
- workspace-scoped broker connection and sync job lookups;
- removal of duplicate legacy member/invite handlers; and
- preservation of canonical V2 router registration.

Python compilation was successful in the package build environment. The local project should run these tests together with the 33 A0.1 member-assignment tests, 12 existing authorization contract tests and 9 A0.2.1 trade/import tests.

## Safety boundaries

- No `.env` files are read, copied or changed.
- No database migration or SQL is included or executed.
- No membership records or access assignments are created, changed or deleted.
- No Git files are staged or committed.
- No application process is started.
- No production deployment is performed.

The local backend shares the production Neon database. Run tests with a temporary SQLite `DATABASE_URL` override and restore the prior environment variable afterward. Do not start the application against the current local `.env` during this authorization work.
