# TTL A0.3 — Route Policy Registry and Coverage Validator

**Status:** Source patch prepared against the A0.3 snapshot collected 16 November 2026, after A0.2.2 installation.

## Scope

A0.3 introduces the central API route-policy registry, an enforcement dependency, a page-to-domain registry and a route coverage validator. It moves 40 existing workspace-scoped domain checks in `workspaces.py`, `trades.py` and `imports.py` from inline `require_v2_domain_access(domain, level)` declarations to named central policy IDs.

It does not modify the Administration V2 assignment schema, create assignments, modify RLS, change plan entitlements, delete V1 code, register a middleware-wide policy, or deploy the application.

## Architecture

- `services/authorization_v2/route_policy_registry.py` is the policy catalogue. Each policy defines the required TTL domain and minimum level. It binds to a stable route ID (`METHOD|path|module.endpoint`).
- `api/route_policy_dependencies.py` supplies `require_route_policy(policy_id)` to FastAPI routes. It delegates principal, active-membership, email verification, MFA/session and effective-assignment resolution to the existing V2 boundary, then enforces the registry policy. It never reads `WorkspaceMembership.role`.
- `services/authorization_v2/route_policy_inventory.json` inventories all API endpoints registered through `main.py` in the source snapshot, including router prefixes and direct app routes.
- `services/authorization_v2/route_coverage_validator.py` compares actual FastAPI `APIRoute` registrations with that inventory. It distinguishes complete inventory coverage from complete authorization enforcement.
- `services/authorization_v2/page_access_registry.py` maps the 155 Next.js `page.tsx` route templates to public/authentication/external/platform/workspace access classes and TTL domains. It is a navigation contract; it does not replace backend enforcement.

## Source-derived coverage

The combined source snapshot, including the separately verified Market Environment supplement, contains:

| Measure | Count |
|---|---:|
| Router registrations in `main.py` | 57 |
| API endpoint registrations | 516 |
| Unique method/path combinations | 512 |
| Frontend `page.tsx` routes | 155 |
| Canonical V2 route policies introduced in A0.3 | 40 |
| Existing V2 guarded routes not changed in A0.3 | 126 |
| Routes with a security review/migration still required | 350 |

The 350 remaining routes are split into 120 legacy-authenticated, 184 with no explicit route-level authentication dependency identified, 19 authentication-flow, 17 public-contract, 6 external-participant and 4 provider-webhook review entries. The status is deliberately conservative: absence of an explicit route dependency is a review flag, not proof that a handler has no other middleware or token check.

## Duplicate method/path conflicts

Four duplicate method/path registrations are present in the supplied snapshot:

- `GET /health`
- `GET /api/workspaces/{workspace_id}/dashboard`
- `GET /api/workspaces/{workspace_id}/governance`
- `GET /api/public/claims`

A0.3 records these conflicts but does not choose or delete a route. They need explicit owner/canonical-route decisions before release.

## Page policy

The inventory identifies 112 current workspace pages with a domain and read-only base page requirement, plus 9 legacy workspace pages whose domain is mapped but whose migration status remains explicit. Resource pages (for example claim and investigation-case pages) record an additional resource-scope requirement. Public, auth, external participant and platform-admin routes remain separate access classes. The legacy page registry remains untouched for compatibility. `entitlement_key` is intentionally unset; B — Entitlements V2 will supply the authoritative page/feature entitlement mapping.

## Enforcement contract

A route policy is not a grant. Administration V2 assignments remain the dynamic source of what an individual member may do. The route registry states what the endpoint requires. `require_route_policy` composes the two decisions through the existing V2 workspace authorization boundary.

Only workspace-scoped policies are registered in this batch. A resource- or case-scoped policy must retain an owning domain's explicit resource/case access guard; a workspace-level domain grant must never be elevated into resource-wide permission.

## Coverage semantics

`coverage_complete` means all mounted API routes match the checked-in inventory and no inventory route is stale. It does **not** mean the application is authorization-ready. `authorization_ready` additionally requires zero duplicate registrations and zero route entries requiring security review. For this source snapshot, expected state is `coverage_complete = true`, `duplicate_method_path_count = 4`, `security_review_required_count = 350`, `authorization_ready = false`.

The strict validator intentionally fails while those known gaps remain. It should become a release gate only after all route families have migrated and explicit public/external/webhook contracts have been reviewed.

## Verification

Run the A0.3 tests with a temporary SQLite environment override. The live route graph test imports `app.main` to register routes but does not start the server or call startup handlers. It does not connect to Neon.

The expected A0.3 regression suite contains 11 tests. Run these alongside the previous 68 A0.1/A0.2 regression tests, for 79 expected collected tests in total. The live route-graph test imports `app.main` using the user's real backend virtual environment; the build container did not contain all application dependencies, so that final runtime graph check must be confirmed locally.
