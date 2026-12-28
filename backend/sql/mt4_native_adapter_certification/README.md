# MT4 native adapter certification

## Scope

This additive migration registers the existing native MT4 Desktop Trading Engine adapter and its exact Desktop Trading Engine entitlement resource mapping.

It does **not** create, replace, rename, delete, or migrate any Provider Connection. It does not touch pairing credentials, broker account bindings, Provider Source Context bindings, workspace grants, existing cTrader records, or evidence.

## Source attestation

- Source: `backend/app/services/evidence_acquisition/desktop_trading_engine/adapters/mt4_adapter.py`
- Pinned source commit: `185b5c94c0610f4c7ef553f34bd200faa972879e`
- SHA-256: `78aed16c1a7ec124cac46691584c90f82ce4031d14c8fbff8adde64d32ffcc5f`
- Exact resource key: `desktop_trading:mt4_adapter`
- Provider code: `mt4`

## Validation evidence

The focused Provider Connections backend workflow includes `test_mt4_desktop_pipeline.py`, which exercises the real MT4 adapter, desktop package validation, RawEvidence adaptation, UEA registry, provenance, canonicalization, validation and publication. The deterministic fake terminal is used and UEA calls use `persist=False`.

The test also checks MT4 history-derived completed market trades, and excludes balance/deposit and pending-order history rows. No synthetic evidence is written to a database.

The successful CI run is recorded in the source-reference field in the migration.

## Apply sequence

1. Run `00_preflight_read_only.sql`.
2. Review the engine, entitlement and existing resource mapping state.
3. Run `01_apply.sql` once after the PR is merged and the CI checks pass.
4. Run `02_postcheck_read_only.sql`.

The apply script is additive and idempotent for an exact matching prior application. It refuses to overwrite conflicting rows; it does not use destructive DDL or delete statements.

## Operational acceptance boundary

The adapter mapping authorizes the certified MT4 adapter to pass the acquisition gate. It does not assert that a first live synchronization has succeeded. Live-domain acceptance remains pending until a user initiates synchronization on an authenticated, paired MT4 terminal and TTL confirms evidence acquisition and publication.
