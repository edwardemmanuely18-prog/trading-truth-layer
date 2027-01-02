# Notifications V2 — Batch 3 Resend email delivery

## Scope

Batch 3 adds the signed Resend event callback and durable provider delivery metadata to the existing 01C email outbox. It does not change workspace notification policy, user email preferences, source-event routing, or recipient eligibility.

The dispatcher continues to use the dedicated `ttl_notifications_dispatcher_worker` database identity and the existing Resend transport. It attaches the `ttl_notification_delivery_id` tag to Notifications V2 messages only. Authentication and account emails retain their existing provider request shape.

## Provider callback

Configure a Resend webhook destination to:

`POST https://tradingtruthlayer.com/api/webhooks/resend/notifications-v2`

Copy the destination's signing secret into the API service as `RESEND_WEBHOOK_SECRET`. The API reads it as a `SecretStr`; it is never returned by the application or included in logs.

The route verifies the Svix v1 signature over the exact raw request bytes using `svix-id`, `svix-timestamp`, and `svix-signature`. It rejects stale signatures, empty or oversized payloads, and malformed event data. The browser CSRF middleware bypass is limited to this exact path; it does not bypass signature verification.

Only tagged Notifications V2 messages are processed. Other Resend traffic is acknowledged and ignored. Supported tagged event types are:

- `email.delivered`
- `email.delivery_delayed`
- `email.bounced`
- `email.complained`
- `email.suppressed`

The event ledger stores the provider event ID, delivery and message IDs, event type, timestamp, payload SHA-256, and normalized recipient SHA-256. It never stores the raw webhook body or the recipient email address.

Events are idempotent. Reuse of an event ID with different delivery, message, type, recipient hash, or payload hash is rejected. The database function binds the delivery tag and recipient hash to the actual queued inbox recipient before recording any suppression.

## Suppression semantics

- Permanent bounces are recorded as `HARD_BOUNCE`, except Resend's `bounce.subType = Suppressed`, which is recorded as `PROVIDER_SUPPRESSED`.
- Complaints are recorded as `COMPLAINT`.
- Resend `email.suppressed` events are recorded as `PROVIDER_SUPPRESSED`.
- Transient bounces do not create a recipient suppression.

A suppression blocks pending and retry-scheduled messages for the normalized email address. The outbox trigger also checks suppression on insert and when a retry transitions back to `RETRY_SCHEDULED`, covering a bounce/complaint that arrives while a delivery is in flight.

Suppression does not silently modify user preferences or workspace policy. An already in-flight provider call cannot be cancelled. If it later schedules a retry, the database trigger changes that retry to `SUPPRESSED`. Provider acceptance is never described as mailbox delivery.

## Database migration

Run the read-only SQL preflight first:

`backend/app/services/notifications_v2/sql/033_notifications_v2_resend_webhook_preflight_read_only.sql`

It checks PostgreSQL 17+, built-in SHA-256 support, the existing 01C tables and forced RLS, operator privileges, API runtime role safety, and absence of the Batch 3 objects.

Only after the preflight passes, apply:

`backend/app/services/notifications_v2/sql/034_notifications_v2_resend_webhook_apply.sql`

Run the read-only postcheck:

`backend/app/services/notifications_v2/sql/035_notifications_v2_resend_webhook_postcheck_read_only.sql`

The guarded rollback is:

`backend/app/services/notifications_v2/sql/036_notifications_v2_resend_webhook_rollback.sql`

Rollback requires the explicit transaction-local token `ttl.notifications_033_rollback_confirmation` with value `CONFIRM_DROP_NOTIFICATIONS_033_EVENT_AND_SUPPRESSION_DATA`. It refuses to drop the audit or suppression tables while either contains rows. Export and obtain approval before any rollback.

## Render worker

`.render/notifications-dispatcher.yaml` defines a separate worker; it does not alter the existing API service. The worker uses the dedicated database URL for `ttl_notifications_dispatcher_worker`, a Resend API key, and an approved sender identity.

The startup script runs `deployment_preflight` with the dispatcher disabled. Unless `TTL_NOTIFICATIONS_DISPATCHER_ACTIVATE=true` is deliberately set, it remains idle and does not claim deliveries.

Set `RESEND_WEBHOOK_SECRET` on the API service independently from the dispatcher's secrets. The dispatcher does not need the webhook signing secret.

## Rollout sequence

1. Review the Batch 3 pull request and wait for CI.
2. Verify the API service has `RESEND_WEBHOOK_SECRET` and the Resend webhook destination points to the exact callback path.
3. Run SQL 033, apply SQL 034 as `neondb_owner`, then run SQL 035. Do not run the apply unless every preflight row passes.
4. Create the Render worker from `.render/notifications-dispatcher.yaml` only after the dedicated worker DATABASE_URL, Resend API key, and verified sender are available.
5. Keep `TTL_NOTIFICATIONS_DISPATCHER_ACTIVATE=false` initially. Confirm preflight logs show role, TLS and privilege checks pass.
6. Enable `TTL_NOTIFICATIONS_DISPATCHER_ACTIVATE=true` only after a separate controlled-send acceptance is approved.
7. Send a test notification to a controlled, opted-in, verified recipient. Confirm provider acceptance followed by the matching webhook delivery event. Do not infer delivery from provider acceptance alone.

The email outbox is currently empty in the production database snapshot inspected for Batch 3. No production schema writes, emails, Render worker creation, or live activation are performed by this implementation branch.
