# CNS V2 — ECB publication refresh and monitoring

## Scope
This is the additive operational layer for the existing ECB historical-reference
rate architecture. It does not replace the normalization engine, rewrite source
evidence, or change currency coverage. TZS, KES, NGN, AED and SAR remain outside
this work.

## Database rollout
1. Verify the project is `trading-truth-layer`.
2. Select Neon branch `cns-fx-refresh-acceptance-20261229`.
3. Run `00_preflight_read_only.sql` and preserve its output.
4. Run `01_apply.sql` only on that acceptance branch.
5. Run `02_postcheck_read_only.sql` and compare the existing `currency_rates`
   grants/policies with preflight.
6. Never apply the SQL to production as part of acceptance testing.

The migration adds only `currency_sync_runs`, its indexes, RLS policies and
narrow grants. It never updates the existing FX table.

## Worker
Run from `backend` with:
`python -m app.services.currency.currency_sync_worker`

Required secret: `CURRENCY_SYNC_DATABASE_URL`, using a synchronous PostgreSQL
driver and the dedicated `ttl_currency_writer` login. The worker verifies
`current_user` before it writes. It never reads or substitutes the API
`DATABASE_URL` for the writer connection.

The worker persists a RUNNING row before fetching ECB. It applies all rate
upserts and the SUCCESS outcome in one database transaction. If a fetch,
parse, expected-publication or persistence step fails, rate changes roll back
and the already-committed run row is transitioned to FAILED in a separate
transaction. Only exception class/code is retained; credentials, tracebacks and
raw provider response bodies are not stored.

## Publication policy
The worker retrieves the official 90-day ECB XML history feed. It recovers
missed daily publications inside the feed window and upserts idempotently.
Before persisting, it requires the latest publication expected by the TARGET
calendar. A missing expected publication fails the run; it does not write an
older snapshot as current.

Historical observation lookup accepts the publication date applicable to the
observation timestamp (including weekends and TARGET closing days). It does not
silently substitute a stale earlier weekday when the expected publication is
missing. The effective publication date remains in CNS provenance.

## Schedule
The GitHub Actions schedule runs Monday–Friday at 15:30 UTC, after ECB reference
rates are normally published in Frankfurt time with a safety buffer. It runs
the rolling history sync, so one missed execution is recovered by the next run.
It is not enabled until the repository secret `CURRENCY_SYNC_DATABASE_URL`
is configured. The workflow can also be started manually.

## Application access
`ttl_app_runtime` remains SELECT-only on `currency_rates` and receives only
SELECT on the new operational ledger. Only `ttl_currency_writer` can update
ECB rates and mark its own synchronization runs. No new app role, broad grant,
or production environment-variable change is introduced.
