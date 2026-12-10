# TTL A0.3.4 — Explicit V1 Legacy Duplicate Exemptions

## Decision

The four duplicate method/path groups below are designated as known V1 legacy compatibility collisions. They remain visible in the complete live route inventory; this patch does not delete handlers, change URLs, change response contracts, or claim that V1 routes are V2-secured.

| Method/path | V1 legacy handlers | Canonical V2 handler |
|---|---|---|
| `GET /api/public/claims` | `claim_schemas.list_public_claims`, `public.get_public_claims` | None in this path group; both are tracked as legacy compatibility |
| `GET /api/workspaces/{workspace_id}/dashboard` | `dashboard.workspace_dashboard` | `workspaces.get_workspace_dashboard` |
| `GET /api/workspaces/{workspace_id}/governance` | `governance.workspace_governance_snapshot` | `workspaces.get_workspace_governance` |
| `GET /health` | `health.health_check`, `main.health` | None in this path group; both are tracked as legacy compatibility |

## Important mixed-route distinction

The source snapshot shows `workspaces.get_workspace_dashboard` and `workspaces.get_workspace_governance` are policy-bound V2 handlers. The `dashboard.py` and `governance.py` handlers are the V1 duplicates. The V2 `workspaces` router is registered before the V1 dashboard/governance routers. The validator therefore permits only these exact mixed pairs when the canonical V2 route is mounted first.

The public-claims and health pairs are treated as V1 legacy collision groups per the owner's instruction. They remain in the inventory for future V1 compatibility retirement and are not silently removed from the application.

## Validator behavior

- `duplicate_method_paths` continues to report all four physical duplicate groups.
- `legacy_duplicate_exemptions` reports the four exact source-controlled exemptions.
- `unresolved_duplicate_method_paths` contains only unknown, changed, or incorrectly ordered duplicate groups.
- An unexpected route ID added to an exempted method/path makes that group unresolved.
- A mixed V1/V2 group becomes unresolved if the V1 route registers before the V2 canonical handler.
- `coverage_complete` still requires every mounted route to be present and every inventory record to be live.
- `legacy_compatibility_route_count` reports six V1 handlers separately; those records remain in the 527-route inventory and must be retired in a later V1 lifecycle stage.
- `security_review_required_count` excludes those six explicitly designated V1 handlers, but still includes every other unreviewed route and the IIS case-scope review. The expected count in this source baseline is 346.
- `authorization_ready` still requires zero unresolved duplicates, zero missing policy bindings, and zero outstanding V2 security review. This patch does not assert whole-application release readiness or authorize removal of V1 routes.

## Non-goals

No route source file is removed or moved. No frontend URL changes are made. No SQL, migration, environment, membership, assignment, package dependency, Git, or deployment changes are included. Physical V1 retirement remains a later, separately verified work package.
