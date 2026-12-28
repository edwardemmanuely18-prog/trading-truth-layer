# MT5 native Expert Advisor adapter certification

## Scope

This additive certification registers the native MetaTrader 5 Desktop Trading Engine adapter and its exact Desktop Trading Engine entitlement resource mapping.

It does **not** create, replace, rename, delete, or migrate any Provider Connection. It does not modify broker credentials, account bindings, pairing tokens, Provider Source Context bindings, workspace grants, engine validation, existing MT4/cTrader adapters, or evidence.

## Source attestation

- Source: `backend/app/services/evidence_acquisition/desktop_trading_engine/adapters/mt5_adapter.py`
- Pinned source commit: `83aa845f81af1468897fa5657246c9204fb63bb0`
- SHA-256: `a1137b8447020bd9c1a36f7bff0580088d9f91b1b60dfd4af985843cc577db74`
- Exact resource key: `desktop_trading:mt5_adapter`
- Provider code: `mt5`
- Adapter kind: `native_http_bridge`

## Validation evidence and acceptance boundary

The focused Provider Connections workflow includes deterministic tests for per-connection bridge authentication, MQL5 artifact rendering, terminal identity binding and the Desktop/UEA pipeline. The Desktop/UEA fixture uses a fake MT5 bridge and calls UEA with `persist=False`; it does not write synthetic evidence to a database.

The adapter registration therefore records a validated implementation path, while the capability metadata explicitly retains `live_domain_acceptance: pending`. Production acceptance is **not** complete until a real MetaTrader 5 terminal completes a successful Demo and Live workflow, with registered evidence, provenance, deduplication and workspace-isolation checks.

## Apply sequence

1. Run `00_preflight_read_only.sql`.
2. Run `backend/sql/mt5_connection_bridge_authentication/00_preflight_read_only.sql`.
3. Review the engine, entitlement, exact adapter and mapping state.
4. After the code is merged and deployed, run `backend/sql/mt5_connection_bridge_authentication/01_apply.sql` as `neondb_owner`.
5. Run this directory's `01_apply.sql` as `neondb_owner`.
6. Run `02_postcheck_read_only.sql` and the bridge-authentication postcheck.

Both apply scripts are additive. They refuse to overwrite conflicting rows. They do not use destructive DDL or delete statements.

## Rollback

`03_guarded_rollback.sql` retires only the exact adapter registration and mapping. It refuses to run if any MT5 Provider Connection exists or if stored source attestations differ. It does not delete records.

## Live-domain operational acceptance

After the code and SQL functions are deployed, create a Demo MT5 connection from the live Provider Connections UI, download its personalized `.mq5` file, allow the exact HTTPS origin in MetaTrader 5 WebRequest settings, attach the EA, verify the terminal, then synchronize. Repeat with a separately named Live connection and confirm its actual terminal account mode. Inspect UEA registry receipts, provenance, deduplication and workspace isolation before marking operational acceptance complete.
