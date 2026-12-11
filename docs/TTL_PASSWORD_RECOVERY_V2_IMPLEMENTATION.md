# TTL Password Recovery V2 — implementation package

## Scope

This patch hardens TTL's existing email-based password recovery flow. It does not
change workspace authorization, invitation acceptance, trading-provider adapters,
login MFA policy, or password hashing algorithms.

### Backend changes

- The supplied email is used only to identify the account.
- A recovery message is issued only when the matching canonical account has
  `email_verified = TRUE`.
- Delivery uses `user.email` and `user.name` from the database record, never a
  second destination supplied by the requester.
- The matching user row and reset-token row are locked while issuing a request.
- An unexpired token is not replaced or resent by another request. This stops a
  person who merely knows the account email from invalidating a legitimate link.
- A per-account cooldown is added (default: 300 seconds) and the existing IP
  limiter remains in place (`3/hour` on the forgot-password route).
- Failed Resend submissions clear the newly generated active token but preserve
  the request timestamp and failure classification for cooldown/diagnostics.
- Resend acceptance is distinguished from actual recipient-mailbox delivery.
  The provider message ID is stored for correlation; it is not treated as proof
  that the message reached the inbox.
- Successful password changes notify the canonical account email.
- Password reset now requires confirmation, validated both by the frontend and
  the backend.
- Existing session revocation, authentication-version increment and pending-MFA
  challenge invalidation remain in place.

### Frontend changes

- The login email is carried to the forgot-password page using session storage,
  not a query string. The user must still explicitly submit the recovery request.
- The page explains that delivery is restricted to the verified email on file.
- The reset form includes password confirmation.
- The reset route sets a `no-referrer` meta policy to reduce token leakage.

## Database migration

Run `backend/sql/TTL_PASSWORD_RECOVERY_V2_NEON_MIGRATION.sql` in Neon SQL Editor
before deploying the patched backend. It adds four nullable columns to the existing
`public.user_password_reset_tokens` table:

- `requested_at`
- `delivery_status`
- `provider_message_id`
- `delivery_error_type`

The migration deliberately does not change RLS, grants, policies, user rows, or
password credentials. It verifies that RLS is already enabled and aborts otherwise.
As a one-time cutover, it invalidates pre-V2 reset tokens whose delivery status is
unknown (`delivery_status IS NULL`), allowing a fresh recovery request after deployment.
It does not invalidate tokens issued by V2 if the migration is re-run.

The default per-account cooldown is 300 seconds. It can be overridden using the
backend environment variable `PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS`.

## Important behavior

- Unknown and unverified accounts receive the same public response as eligible
  accounts.
- If an unexpired reset token already exists, another request does not rotate it
  or send another email. The existing link remains usable until expiry or use.
- A provider API acceptance means Resend accepted the submission, not that the
  recipient mailbox delivered it. Use the stored provider message ID to locate the
  event in Resend logs.
- Email submission is synchronous in this patch. This improves provider-level
  observability but does not completely eliminate response-time differences between
  existing and nonexistent accounts. A durable asynchronous outbox is a separate
  follow-up architecture, not silently claimed as implemented here.
- The Resend provider message ID is stored on the one-row-per-user reset-token
  record. After a successful reset, the token is consumed and the request cooldown
  is cleared; the last provider ID remains available for limited support tracing.

## Validation included

`backend/tests/test_password_recovery_v2_contract.py` provides source-level
contracts that do not import the application or require Neon/Resend. It covers
canonical verified-email routing, token non-replacement, account cooldown,
provider diagnostics, password confirmation, notification, session/MFA
revocation preservation, frontend prefill, referrer policy and migration columns.

Run from `backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_password_recovery_v2_contract.py -q
.\.venv\Scripts\python.exe -m py_compile app\api\routes\auth.py app\services\email_service.py app\models\user_password_reset_token.py app\core\config.py
```

A full application import is not a suitable acceptance test for this isolated
upgrade while unrelated MT5/IBKR adapters are imported unconditionally by other
routes. Use `import app.api.routes.auth` as the isolated route-import check. The
previous local application import was blocked by a missing IBKR adapter package;
do not install trading-provider packages as part of password-recovery validation.
A live endpoint test follows only after the auth router and DB migration checks pass.

## Rollback

Before applying the patch, back up the modified files. Restore the prior versions
if application-level regression occurs. The additive SQL columns can remain unused
by the old code, so database rollback is not required to restore the previous app.
Do not drop the columns during rollback; dropping them would destroy provider
correlation metadata written by the upgraded app.
