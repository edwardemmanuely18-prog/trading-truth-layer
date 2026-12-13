# TTL Windows Agent — Stage 3 completion migration

This migration adds the device-initiated activation flow and read-only Desktop inventory synchronization on top of the existing Stage 3 schema.

## Order

1. Run `00_preflight_read_only.sql` using the existing production database router against the intended Neon branch as `neondb_owner`.
2. Review the returned branch/database/role and object-absence checks.
3. Apply exactly `01_apply.sql` in one transaction using the same approved Neon workflow.
4. Run `02_postcheck_read_only.sql` as `neondb_owner`.
5. Preserve the postcheck output and migration checksum with the deployment acceptance evidence.

`03_guarded_rollback.sql` is recovery-only. It refuses to run after any activation, throttling, or inventory data has been recorded. It does not touch the existing Stage 3 Agent, pairing, challenge or event data outside the expanded event-type constraint.

## Security boundary

- Browser requests are workspace-authorized and must pass the existing Desktop Engine manage capability/entitlement.
- Agent start/poll uses high-entropy device-code secret material. The human-readable code is never a bearer token.
- Only SHA-256 code/token hashes and the public Ed25519 key are persisted.
- Private key and raw device bearer token remain on Windows and are protected by current-user DPAPI.
- Database functions are SECURITY DEFINER with fixed `search_path`, require the `ttl_app_runtime` session role, and are executable only by that role.
- All four new tables have RLS enabled. Authorization and throttle tables have no direct application table grants; the inventory table is read-only to the workspace-scoped application policy.
- Inventory is limited to the fixed ten-provider Desktop catalogue. File paths, process IDs, account identifiers, secrets and credentials are excluded.

This package is additive. Do not change the production database target or shared provider adapters/bridges as part of this migration.
