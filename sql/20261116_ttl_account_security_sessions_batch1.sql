-- TTL Account Security Session Management - Batch 1
-- Apply as the table owner / authorized migration role in Neon SQL Editor.
-- No table ownership changes, grants, FORCE RLS, or data rewrites are performed.

BEGIN;

DO $$
DECLARE
    v_rls_enabled boolean;
    v_select_privilege boolean;
BEGIN
    SELECT c.relrowsecurity
      INTO v_rls_enabled
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public'
       AND c.relname = 'audit_events'
       AND c.relkind = 'r';

    IF v_rls_enabled IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'Preflight failed: public.audit_events is missing or RLS is not enabled';
    END IF;

    SELECT has_table_privilege('ttl_app_runtime', 'public.audit_events', 'SELECT')
      INTO v_select_privilege;
    IF v_select_privilege IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'Preflight failed: ttl_app_runtime lacks existing SELECT privilege on audit_events';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public'
           AND tablename = 'audit_events'
           AND policyname = 'ttl_c28_audit_account_security_insert'
           AND cmd = 'INSERT'
    ) THEN
        RAISE EXCEPTION 'Preflight failed: expected account-security INSERT policy not found';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public'
           AND tablename = 'audit_events'
           AND policyname = 'ttl_app_runtime_audit_events_account_security_select'
    ) THEN
        RAISE EXCEPTION 'Preflight stopped: account-security SELECT policy already exists; inspect it before rerunning';
    END IF;
END $$;

ALTER POLICY ttl_c28_audit_account_security_insert
ON public.audit_events
TO ttl_app_runtime
WITH CHECK (
    provenance_scope = 'ACCOUNT_SECURITY'
    AND workspace_id IS NULL
    AND entity_type = 'security'
    AND current_setting('ttl.account_security_audit_access', true) = 'true'
    AND event_type::text = ANY (ARRAY[
        'register',
        'email_verified',
        'verification_resent',
        'password_reset_delivery_failed',
        'password_reset_requested',
        'password_reset_completed',
        'login_failed',
        'login_mfa_challenge_issued',
        'login_success',
        'mfa_pending_secret_rotated',
        'mfa_manual_key_revealed',
        'mfa_enrolled',
        'mfa_login_success',
        'passkey_registered',
        'passkey_revoked',
        'mfa_passkey_login_success',
        'mfa_step_up_challenge_issued',
        'mfa_step_up_success',
        'mfa_step_up_failed',
        'session_revoked',
        'sessions_revoked_others'
    ]::text[])
);

CREATE POLICY ttl_app_runtime_audit_events_account_security_select
ON public.audit_events
FOR SELECT
TO ttl_app_runtime
USING (
    provenance_scope = 'ACCOUNT_SECURITY'
    AND workspace_id IS NULL
    AND entity_type = 'security'
    AND entity_id = NULLIF(current_setting('ttl.user_id', true), '')
);

COMMIT;

-- POSTCHECK: run after COMMIT. Expected: RLS=true, SELECT privilege=true,
-- INSERT policy present, and the new scoped SELECT policy present.
SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname = 'audit_events';

SELECT has_table_privilege('ttl_app_runtime', 'public.audit_events', 'SELECT')
       AS runtime_select_privilege;

SELECT policyname, cmd, roles::text AS roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'audit_events'
  AND policyname IN (
      'ttl_c28_audit_account_security_insert',
      'ttl_app_runtime_audit_events_account_security_select'
  )
ORDER BY policyname;
