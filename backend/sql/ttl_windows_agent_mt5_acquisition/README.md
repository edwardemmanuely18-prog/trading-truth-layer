# Windows Agent MT5 native acquisition command contract

This additive package installs a workspace-scoped, token-authenticated command queue for **MT5 only**. It does not alter the existing Agent identity, pairing, inventory, Provider Connection, or evidence-registry tables.

## Execution order

1. Run `00_preflight_read_only.sql` as `neondb_owner` against the intended database. Stop if any guard fails.
2. Review the returned database, role, and prerequisite-table identities.
3. Apply `01_apply.sql` as `neondb_owner` only after the preflight is accepted.
4. Run `02_postcheck_read_only.sql` and retain the results with the release evidence.
5. Keep `03_guarded_rollback.sql` for a controlled rollback. It refuses to run while a command remains pending or claimed.

## Contract boundaries

- Commands are restricted to `mt5.verify` and `mt5.acquire`.
- Payloads contain only `provider_key`, opaque installation/account references, an inventory SHA-256, Demo/Live environment, canonical evidence categories, and a bounded history window.
- No login, password, token, terminal path, executable path, process ID, or raw account identifier is accepted in the command payload.
- The Agent claims commands only with its existing bearer-token hash and active device identity.
- Command results are hash-bound, size-bounded, and stored through security-definer functions. The runtime role has no direct table privileges.
- Commands expire after at most ten minutes and can be claimed at most three times.

The package is additive. It does not create a new provider credential store or alter production data in existing tables.
