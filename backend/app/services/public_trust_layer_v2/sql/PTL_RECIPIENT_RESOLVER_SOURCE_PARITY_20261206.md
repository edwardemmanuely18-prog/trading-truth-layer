# PTL recipient resolver source parity — 2026-12-06

**Status:** Source-only reconciliation record. This file is documentation, not executable SQL.

## Scope and accepted target

This record concerns PTL recipient-grant issuance and recipient-content resolution only. The isolated acceptance target previously inspected read-only was Neon project `delicate-cake-62865462`, branch `br-round-dust-al1pfdjf`, database `neondb`, with application runtime role `ttl_app_runtime`.

No database objects, rows, privileges, RLS policies, grants, publications, subscriptions, or Paddle state are changed by this record.

## Source distinction

- `024_ptl_recipient_registry_authoritative_resolution_apply.sql` is retained as historical migration source. Its resolver implementation uses the earlier external-recipient join path and does not contain the later internal-user active-membership resolution branch. It must not be replayed over the already-validated acceptance-branch resolver.
- `recipient_registry_phase2_integration_1_0_0/002_phase2_apply.sql` contains the later recipient-registry integration source. It has a distinct `INTERNAL_USER` path that requires `INTERNAL_OVERSIGHT`, a NULL external registration ID, and a current active workspace-membership row bound through the deterministic `TTL-INTERNAL-USER:{workspace_id}:{user_id}` reference hash. The external-recipient path remains separately bound to a verified registration and canonical reference hash.
- The acceptance-branch catalog inspection previously recorded the live resolver as a `SECURITY DEFINER` function with restricted execution and both internal-membership and external-registration branches. The live database function, not the older SQL 024 file, remains the evidence for the deployed object.

## Required preservation

1. Do not rerun or edit SQL 024 as a shortcut to source synchronization.
2. Do not overwrite the deployed resolver or alter historical grants, access events, tokens, hashes, or lineage.
3. Any future database correction must be a separately reviewed, forward-only, versioned migration with a fresh branch/role preflight, explicit approval, and independent postcheck.
4. Keep the external recipient registration model external-only. `INTERNAL_USER` is supported as a disclosure audience and as a workspace-membership-bound grant recipient; it is not an external registry registration class.

## Current local source contract

The application schema now permits `INTERNAL_USER` on disclosure snapshots and accepts exactly one grant selector: a canonical external `recipient_reference` or an internal `recipient_user_id`. The UI resolves internal recipients from active members of the current workspace; backend/database membership checks remain authoritative at grant issuance and recipient access time.
