# UCS Materialization Reliability — Controlled Rollout Runbook

## Release contract

This upgrade is additive and preserves canonical claims, evidence, eligibility decisions, analytical values, verification results, immutable snapshots, report schemas and audit history.

Both cutover flags default to false:
- `TTL_UCS_MATERIALIZATION_EXTERNAL_WORKER_ENABLED=false`
- `TTL_UCS_MATERIALIZATION_WORKER_ENABLED=false`

Keep them disabled until the database identity, locator and worker acceptance steps pass.

## 1. Persistence and memory lifecycle

The background materializer releases Registry-backed detail collections only after their consumers finish. It preserves eligibility counts, requirements, matched/missing requirement keys, resolver metadata, canonical evidence summaries and immutable snapshot contents.

Memory telemetry covers bundle compaction, canonical JSON serialization, persistence projection assembly, immutable revision flush and TI history projection flush. Existing synchronous callers retain their original result payload; the compact return shape is only used by the isolated background path.

## 2. Dedicated database identity

The worker must not authenticate as the API's shared `ttl_app_runtime` login.

1. In Neon, provision a distinct LOGIN named `ttl_ucs_materialization_worker_login` on the intended production branch/database.
2. The login must be non-superuser, non-BYPASSRLS, non-CREATEDB, non-CREATEROLE, non-replication, and inherit privileges.
3. Put its connection string/password only in the dedicated worker service secret environment. Never store it in source code, SQL, the API environment or a shared `.env`.
4. Run SQL scripts 001, 002 and 003 as `neondb_owner`, reviewing each output.
5. Script 002 grants the worker login membership in `ttl_app_runtime`, so it inherits the application's normal RLS-enforced data permissions. The queue locator is granted only to the dedicated worker login; the shared API role and PUBLIC cannot execute it.

The locator is a minimal SECURITY DEFINER function with a fixed search path and short statement timeout. It returns only request/workspace/claim/version/requester IDs, filters unverified users and inactive memberships, and leases one QUEUED or expired RUNNING MATERIALIZE request using `FOR UPDATE SKIP LOCKED`.

Before processing, the worker re-resolves the requester through Authorization V2, checks current workspace authorization and `claims.manage`, rechecks materialization entitlement, validates the exact claim version/source hash, establishes verified workspace RLS context and acquires the existing durable request lease.

## 3. Dedicated Render worker

Create a separate Render Background Worker; do not repurpose or resize the API service.

- Root directory: `backend`
- Build command: `./render_build.sh`
- Start command: `python -m app.scripts.run_ucs_materialization_worker`
- `TTL_DATABASE_SERVICE=ucs_materialization_worker`
- `TTL_UCS_MATERIALIZATION_WORKER_ENABLED=true`
- `TTL_UCS_MATERIALIZATION_WORKER_POLL_SECONDS=5`
- `APP_ENV=production`
- Worker-only `DATABASE_URL` authenticated as `ttl_ucs_materialization_worker_login`.

The worker process is secret-only and must not read the shared API configuration file. Preserve the existing API database URL, service settings, start command and ports.

Start one worker process with concurrency one. A 2 GiB service is only an initial sizing hypothesis; measure real peak RSS with Claim 50 and maintain headroom. Do not add replicas until database capacity and multi-worker concurrency have been reviewed.

## 4. Controlled API cutover

After SQL postcheck and worker acceptance, enable only on the API:
`TTL_UCS_MATERIALIZATION_EXTERNAL_WORKER_ENABLED=true`

Keep the worker flag enabled only on the dedicated worker service. The frontend's existing asynchronous materialization request/status contract remains unchanged.

Run Claim 50, Version 1 first. Verify all 13 stages, Claim Intelligence, immutable revision append, TI history projection, committed request state, exact-version read-back and measured peak RSS below the worker limit with headroom. Then process Claims 51–61 sequentially, not concurrently.

## 5. Rollback

1. Disable `TTL_UCS_MATERIALIZATION_EXTERNAL_WORKER_ENABLED` on the API.
2. Stop the worker and disable its worker flag.
3. Existing API-local asynchronous execution becomes the active path. Authorized users can retry durable requests through the existing UI/API flow.
4. Run SQL script 004 only if the locator must be removed. It revokes the worker's locator grant, drops the locator function and revokes inherited runtime membership.

Rollback does not delete or modify durable requests, leases, progress/audit events, snapshots, evidence, claim hashes or report artifacts.

## Current release gate

This PR does not create the Neon login, set worker secrets, apply SQL, create a Render worker, resize services, enable production flags or rerun Claim 50. Those actions remain controlled post-merge deployment and acceptance steps.
