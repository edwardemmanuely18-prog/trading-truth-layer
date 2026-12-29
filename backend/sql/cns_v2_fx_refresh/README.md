# CNS V2 — ECB publication refresh and monitoring

## Scope
Additive operational layer for the existing ECB historical-reference architecture.
It does not replace the normalization engine, rewrite source evidence or expand
currency coverage. TZS, KES, NGN, AED and SAR remain excluded from this task.

## Database rollout
1. Verify the Neon project is `trading-truth-layer`.
2. Select `cns-fx-refresh-acceptance-20261229`.
3. Run `00_preflight_read_only.sql` and preserve its output.
4. Run `01_apply.sql` only on the acceptance branch.
5. Run `02_postcheck_read_only.sql`; compare currency_rates grants and RLS
   policies against preflight.
6. Production remains unchanged during acceptance.

The migration adds only `currency_sync_runs`, indexes, RLS policies and narrow
grants. It does not alter existing `currency_rates` data.

## Worker
Run from `backend` using:
`python -m app.services.currency.currency_sync_worker`

Required secret: `CURRENCY_SYNC_DATABASE_URL`, using a synchronous PostgreSQL
driver and dedicated `ttl_currency_writer` login. The worker verifies
`current_user` before writes. It never uses the API `DATABASE_URL` for FX writes.

The worker commits a RUNNING row before external I/O. Rate upserts and SUCCESS
are committed together. On failure, rate changes roll back and the existing run
row is changed to FAILED in a separate transaction. Only exception class/code
is persisted; traceback, credentials and raw provider response bodies are not.

## Publication policy
The worker reads the official ECB 90-day history XML feed and idempotently
repairs missed publications in that rolling window. It requires the latest
publication expected by the TARGET calendar; a missing expected publication
fails the run instead of persisting an older snapshot as current.

Historical observation lookup resolves the publication date applicable at the
observation timestamp, including weekends and TARGET closing days. It does not
silently substitute an older weekday rate where a publication is missing.
Effective publication date and freshness policy are retained in CNS provenance.

## Schedule
The GitHub Actions workflow is scheduled Monday–Friday at 15:30 UTC, which is
16:30 Frankfurt in winter and 17:30 Frankfurt in summer. This is after the
normal publication window and avoids racing the ECB daily release. It runs the
rolling history sync, so a missed job can recover on a subsequent run.
The schedule requires repository secret `CURRENCY_SYNC_DATABASE_URL`; absent
secret configuration causes a visible safe skip. Manual dispatch is supported.

## Application access
`ttl_app_runtime` remains SELECT-only on `currency_rates` and receives SELECT
only on the operational ledger. Only `ttl_currency_writer` can update ECB rates
and write its synchronization-run ledger. No broad grants or production
environment-variable changes are included.


## Acceptance and production cutover
The acceptance migration has been applied and postchecked on the Neon acceptance
branch only. The production branch has not been changed.

Before enabling the scheduled production job:
1. Configure the protected GitHub Actions repository secret
   `CURRENCY_SYNC_DATABASE_URL` with the dedicated synchronous
   `ttl_currency_writer` connection string for the production Neon branch.
2. Run the worker manually against the acceptance branch using its own
   writer connection and inspect the resulting `currency_sync_runs` record.
3. Verify that the latest expected publication is complete, missed dates in
   the feed window have been recovered, repeat execution is idempotent, and a
   simulated fetch/publication failure leaves rates unchanged while recording
   FAILED.
4. Compare the accepted schema and data against production. Apply only the
   missing additive ledger schema and any genuinely missing ECB publication
   rows through a reviewed preflight/apply/postcheck sequence.

The scheduled job runs only from the default `main` branch. Running
workflow_dispatch from a feature branch runs regressions only; it cannot write
to production. Do not merge or deploy a branch with failing focused checks.


## Triggering the isolated acceptance run
After the repository Actions secret `CURRENCY_SYNC_ACCEPTANCE_DATABASE_URL`
has been configured for the dedicated `ttl_currency_writer` connection to
`cns-fx-refresh-acceptance-20261229`, trigger the acceptance job with a
small documentation-only push to this implementation branch whose commit
message contains `[cns-acceptance]`. The acceptance job only runs for that
exact branch and only reads the acceptance secret. Do not use the production
`CURRENCY_SYNC_DATABASE_URL` secret for this test.


## Acceptance execution trigger
Acceptance secret presence was confirmed by the repository owner on 2026-12-29.
This documentation-only commit opts into the acceptance-only worker job. The
workflow condition restricts that job to this implementation branch and the
`CURRENCY_SYNC_ACCEPTANCE_DATABASE_URL` secret. The production scheduler
remains restricted to the default `main` branch.


Second acceptance execution (idempotency verification): this opt-in documentation
commit triggers another acceptance-only worker execution. Expected result after
the successful first history repair: zero inserts, zero updates, and all
1,890 rows reported unchanged, with the latest expected publication still
2026-12-28.


## Production activation
The production Actions secret `CURRENCY_SYNC_DATABASE_URL` has been configured
for the Neon production branch using the dedicated `ttl_currency_writer`
role. The guarded `[cns-production-activation]` main-branch push runs one
immediate production synchronization. The normal weekday schedule remains
enabled and production-only. Verify the resulting `currency_sync_runs`
success record and current ECB publication freshness after the run.
