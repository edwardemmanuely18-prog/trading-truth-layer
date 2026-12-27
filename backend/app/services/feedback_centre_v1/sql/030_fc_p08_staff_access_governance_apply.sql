-- FC-P08 / 029 — TTL staff access governance and bootstrap reviewer boundary.
-- Additive only. Existing grant rows must be reconciled before execution.
-- Run only after reviewing the matching read-only preflight and acceptance branch.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '120s';
SET LOCAL search_path TO pg_catalog, public;

DO $fc_p08_guard$
DECLARE
  v_count integer;
  v_runtime integer;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P08 requires database neondb and migration role neondb_owner';
  END IF;
  IF to_regclass('public.ttl_feedback_platform_access_grants_v1') IS NULL
     OR to_regclass('public.audit_events') IS NULL
     OR to_regclass('public.users') IS NULL THEN
    RAISE EXCEPTION 'FC_P08 required Feedback Centre / identity / audit objects are missing';
  END IF;
  SELECT count(*) INTO v_runtime
  FROM pg_roles
  WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls;
  IF v_runtime <> 1 THEN
    RAISE EXCEPTION 'FC_P08 ttl_app_runtime missing or has unsafe RLS attributes';
  END IF;
  SELECT count(*) INTO v_count
  FROM public.ttl_feedback_platform_access_grants_v1;
  IF v_count <> 0 THEN
    RAISE EXCEPTION 'FC_P08 requires an empty grants table for unambiguous decision-history initialization; found % rows', v_count;
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_trigger t
    WHERE t.tgrelid='public.ttl_feedback_platform_access_grants_v1'::regclass
      AND t.tgname='trg_ttl_feedback_platform_access_guard_v2'
      AND NOT t.tgisinternal
  ) THEN
    RAISE EXCEPTION 'FC_P08 guard trigger already exists; reconcile schema version before retry';
  END IF;
END
$fc_p08_guard$;

ALTER TABLE public.ttl_feedback_platform_access_grants_v1
  ADD COLUMN IF NOT EXISTS decided_by_user_id integer NULL REFERENCES public.users(id),
  ADD COLUMN IF NOT EXISTS decided_at timestamptz NULL,
  ADD COLUMN IF NOT EXISTS decision_reason varchar(1000) NULL,
  ADD COLUMN IF NOT EXISTS revocation_reason varchar(1000) NULL;

DO $fc_p08_constraints$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_feedback_platform_access_grants_v1'::regclass AND conname='ck_ttl_feedback_platform_active_independent_v2') THEN
    ALTER TABLE public.ttl_feedback_platform_access_grants_v1
      ADD CONSTRAINT ck_ttl_feedback_platform_active_independent_v2 CHECK (
        grant_status <> 'ACTIVE'
        OR (
          approved_by_user_id IS NOT NULL
          AND approved_by_user_id <> requested_by_user_id
          AND decided_by_user_id IS NOT NULL
          AND decided_by_user_id <> requested_by_user_id
          AND decided_at IS NOT NULL
          AND decision_reason IS NOT NULL
          AND length(btrim(decision_reason)) BETWEEN 10 AND 1000
          AND expires_at IS NOT NULL
          AND revoked_at IS NULL
          AND revoked_by_user_id IS NULL
          AND revocation_reason IS NULL
        )
      );
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_feedback_platform_access_grants_v1'::regclass AND conname='ck_ttl_feedback_platform_pending_undecided_v2') THEN
    ALTER TABLE public.ttl_feedback_platform_access_grants_v1
      ADD CONSTRAINT ck_ttl_feedback_platform_pending_undecided_v2 CHECK (
        grant_status <> 'PENDING'
        OR (
          approved_by_user_id IS NULL
          AND decided_by_user_id IS NULL
          AND decided_at IS NULL
          AND decision_reason IS NULL
          AND revoked_at IS NULL
          AND revoked_by_user_id IS NULL
          AND revocation_reason IS NULL
          AND expires_at IS NULL
        )
      );
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_feedback_platform_access_grants_v1'::regclass AND conname='ck_ttl_feedback_platform_rejected_decided_v2') THEN
    ALTER TABLE public.ttl_feedback_platform_access_grants_v1
      ADD CONSTRAINT ck_ttl_feedback_platform_rejected_decided_v2 CHECK (
        grant_status <> 'REJECTED'
        OR (
          approved_by_user_id IS NULL
          AND decided_by_user_id IS NOT NULL
          AND decided_by_user_id <> requested_by_user_id
          AND decided_at IS NOT NULL
          AND decision_reason IS NOT NULL
          AND length(btrim(decision_reason)) BETWEEN 10 AND 1000
          AND expires_at IS NULL
          AND revoked_at IS NULL
          AND revoked_by_user_id IS NULL
          AND revocation_reason IS NULL
        )
      );
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_feedback_platform_access_grants_v1'::regclass AND conname='ck_ttl_feedback_platform_revoked_reason_v2') THEN
    ALTER TABLE public.ttl_feedback_platform_access_grants_v1
      ADD CONSTRAINT ck_ttl_feedback_platform_revoked_reason_v2 CHECK (
        grant_status <> 'REVOKED'
        OR (
          revoked_by_user_id IS NOT NULL
          AND revoked_by_user_id <> user_id
          AND revoked_at IS NOT NULL
          AND revocation_reason IS NOT NULL
          AND length(btrim(revocation_reason)) BETWEEN 10 AND 1000
        )
      );
  END IF;
END
$fc_p08_constraints$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_feedback_platform_pending_grant_v2
  ON public.ttl_feedback_platform_access_grants_v1(user_id,capability_code)
  WHERE grant_status='PENDING';

CREATE OR REPLACE FUNCTION public.ttl_feedback_platform_access_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $fc_p08_guard_fn$
DECLARE
  v_actor integer;
  v_manager boolean;
  v_bootstrap boolean;
  v_manager_exists boolean;
  v_max_days integer;
BEGIN
  v_actor := NULLIF(current_setting('ttl.user_id', true),'')::integer;
  v_manager := COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_access_manage',true),''),'false')='true';
  v_bootstrap := COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_access_bootstrap',true),''),'false')='true';

  IF v_actor IS NULL THEN
    RAISE EXCEPTION 'TTL_STAFF_ACCESS_VERIFIED_USER_CONTEXT_REQUIRED';
  END IF;

  IF TG_OP='INSERT' THEN
    IF NEW.grant_status <> 'PENDING'
       OR NEW.user_id <> v_actor
       OR NEW.requested_by_user_id <> v_actor
       OR NEW.approved_by_user_id IS NOT NULL
       OR NEW.decided_by_user_id IS NOT NULL
       OR NEW.decided_at IS NOT NULL
       OR NEW.decision_reason IS NOT NULL
       OR NEW.expires_at IS NOT NULL
       OR NEW.revoked_at IS NOT NULL
       OR NEW.revoked_by_user_id IS NOT NULL
       OR NEW.revocation_reason IS NOT NULL
       OR NEW.row_version <> 1
       OR length(btrim(NEW.reason)) NOT BETWEEN 10 AND 1000 THEN
      RAISE EXCEPTION 'TTL_STAFF_ACCESS_SELF_REQUEST_INSERT_INVALID';
    END IF;
    RETURN NEW;
  END IF;

  IF TG_OP <> 'UPDATE' THEN
    RAISE EXCEPTION 'TTL_STAFF_ACCESS_OPERATION_NOT_SUPPORTED';
  END IF;

  IF NEW.grant_id IS DISTINCT FROM OLD.grant_id
     OR NEW.user_id IS DISTINCT FROM OLD.user_id
     OR NEW.capability_code IS DISTINCT FROM OLD.capability_code
     OR NEW.requested_by_user_id IS DISTINCT FROM OLD.requested_by_user_id
     OR NEW.reason IS DISTINCT FROM OLD.reason
     OR NEW.effective_from IS DISTINCT FROM OLD.effective_from
     OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
    RAISE EXCEPTION 'TTL_STAFF_ACCESS_REQUEST_IDENTITY_IMMUTABLE';
  END IF;

  IF NEW.row_version <> OLD.row_version + 1 THEN
    RAISE EXCEPTION 'TTL_STAFF_ACCESS_ROW_VERSION_MUST_INCREMENT';
  END IF;

  IF OLD.grant_status='PENDING' AND NEW.grant_status IN ('ACTIVE','REJECTED') THEN
    IF OLD.user_id = v_actor OR OLD.requested_by_user_id = v_actor THEN
      RAISE EXCEPTION 'TTL_STAFF_ACCESS_SELF_APPROVAL_FORBIDDEN';
    END IF;
    IF NEW.decided_by_user_id IS DISTINCT FROM v_actor
       OR NEW.decided_at IS NULL
       OR NEW.decided_at > now() + interval '1 minute'
       OR length(btrim(COALESCE(NEW.decision_reason,''))) NOT BETWEEN 10 AND 1000 THEN
      RAISE EXCEPTION 'TTL_STAFF_ACCESS_DECISION_METADATA_REQUIRED';
    END IF;

    IF NEW.grant_status='REJECTED' THEN
      IF NEW.approved_by_user_id IS NOT NULL
         OR NEW.expires_at IS NOT NULL
         OR NEW.revoked_at IS NOT NULL
         OR NEW.revoked_by_user_id IS NOT NULL
         OR NEW.revocation_reason IS NOT NULL
         OR NOT (v_manager OR (v_bootstrap AND NEW.capability_code='feedback.access.manage')) THEN
        RAISE EXCEPTION 'TTL_STAFF_ACCESS_REJECTION_AUTHORIZATION_INVALID';
      END IF;
      RETURN NEW;
    END IF;

    IF NEW.approved_by_user_id IS DISTINCT FROM v_actor
       OR NEW.revoked_at IS NOT NULL
       OR NEW.revoked_by_user_id IS NOT NULL
       OR NEW.revocation_reason IS NOT NULL
       OR NEW.expires_at IS NULL
       OR NEW.expires_at <= now()
       OR NEW.expires_at > now() + interval '365 days'
       OR (NEW.capability_code='feedback.access.manage' AND NEW.expires_at > now() + interval '90 days') THEN
      RAISE EXCEPTION 'TTL_STAFF_ACCESS_APPROVAL_EXPIRY_OR_REVIEWER_INVALID';
    END IF;

    IF NEW.capability_code='feedback.access.manage' AND v_bootstrap THEN
      PERFORM pg_advisory_xact_lock(hashtext('ttl.feedback.access.manage.bootstrap.v2'));
      SELECT EXISTS (
        SELECT 1 FROM public.ttl_feedback_platform_access_grants_v1 g
        WHERE g.capability_code='feedback.access.manage'
          AND g.grant_status='ACTIVE'
          AND g.effective_from <= now()
          AND g.expires_at > now()
          AND g.revoked_at IS NULL
      ) INTO v_manager_exists;
      IF v_manager_exists THEN
        RAISE EXCEPTION 'TTL_STAFF_ACCESS_BOOTSTRAP_ALREADY_CONSUMED';
      END IF;
    ELSIF NOT v_manager THEN
      RAISE EXCEPTION 'TTL_STAFF_ACCESS_MANAGER_APPROVAL_REQUIRED';
    END IF;

    IF v_bootstrap AND NEW.capability_code <> 'feedback.access.manage' THEN
      RAISE EXCEPTION 'TTL_STAFF_ACCESS_BOOTSTRAP_SCOPE_RESTRICTED';
    END IF;

    RETURN NEW;
  END IF;

  IF OLD.grant_status='ACTIVE' AND NEW.grant_status IN ('REVOKED','EXPIRED') THEN
    IF NEW.approved_by_user_id IS DISTINCT FROM OLD.approved_by_user_id
       OR NEW.decided_by_user_id IS DISTINCT FROM OLD.decided_by_user_id
       OR NEW.decided_at IS DISTINCT FROM OLD.decided_at
       OR NEW.decision_reason IS DISTINCT FROM OLD.decision_reason
       OR NEW.expires_at IS DISTINCT FROM OLD.expires_at THEN
      RAISE EXCEPTION 'TTL_STAFF_ACCESS_APPROVAL_HISTORY_IMMUTABLE';
    END IF;

    IF NEW.grant_status='REVOKED' THEN
      IF NOT v_manager
         OR OLD.user_id = v_actor
         OR OLD.expires_at IS NULL OR OLD.expires_at <= now()
         OR NEW.revoked_by_user_id IS DISTINCT FROM v_actor
         OR NEW.revoked_at IS NULL
         OR NEW.revoked_at < now() - interval '5 minutes'
         OR NEW.revoked_at > now() + interval '5 minutes'
         OR length(btrim(COALESCE(NEW.revocation_reason,''))) NOT BETWEEN 10 AND 1000 THEN
        RAISE EXCEPTION 'TTL_STAFF_ACCESS_REVOCATION_AUTHORIZATION_INVALID';
      END IF;
    ELSE
      IF NOT (v_manager OR (v_bootstrap AND OLD.capability_code='feedback.access.manage'))
         OR OLD.expires_at IS NULL OR OLD.expires_at > now()
         OR NEW.revoked_at IS DISTINCT FROM OLD.revoked_at
         OR NEW.revoked_by_user_id IS DISTINCT FROM OLD.revoked_by_user_id
         OR NEW.revocation_reason IS DISTINCT FROM OLD.revocation_reason THEN
        RAISE EXCEPTION 'TTL_STAFF_ACCESS_EXPIRY_TRANSITION_INVALID';
      END IF;
    END IF;
    RETURN NEW;
  END IF;

  RAISE EXCEPTION 'TTL_STAFF_ACCESS_STATE_TRANSITION_INVALID';
END
$fc_p08_guard_fn$;

DROP TRIGGER IF EXISTS trg_ttl_feedback_platform_access_guard_v2
  ON public.ttl_feedback_platform_access_grants_v1;
CREATE TRIGGER trg_ttl_feedback_platform_access_guard_v2
BEFORE INSERT OR UPDATE ON public.ttl_feedback_platform_access_grants_v1
FOR EACH ROW EXECUTE FUNCTION public.ttl_feedback_platform_access_guard_v2();

-- Narrow platform audit insertion for TTL staff-access lifecycle events.
-- Does not expose general PLATFORM audit writes or platform-owner audit reads.
DROP POLICY IF EXISTS ttl_feedback_staff_access_audit_insert_v1 ON public.audit_events;
CREATE POLICY ttl_feedback_staff_access_audit_insert_v1
ON public.audit_events
FOR INSERT TO ttl_app_runtime
WITH CHECK (
  provenance_scope='PLATFORM'
  AND workspace_id IS NULL
  AND current_setting('ttl.feedback_access_audit',true)='true'
  AND event_type IN (
    'TTL_STAFF_ACCESS_REQUESTED',
    'TTL_STAFF_ACCESS_APPROVED',
    'TTL_STAFF_ACCESS_REJECTED',
    'TTL_STAFF_ACCESS_REVOKED',
    'TTL_STAFF_ACCESS_EXPIRED'
  )
  AND entity_type='ttl_feedback_platform_access_grant'
  AND actor_id::text=NULLIF(current_setting('ttl.user_id',true),'')
  AND entity_id IS NOT NULL
  AND btrim(entity_id) <> ''
);

-- Self-service requests are limited by both the column contract and RLS.
DROP POLICY IF EXISTS ttl_feedback_grants_self_request_v2
  ON public.ttl_feedback_platform_access_grants_v1;
CREATE POLICY ttl_feedback_grants_self_request_v2
ON public.ttl_feedback_platform_access_grants_v1
FOR INSERT TO ttl_app_runtime
WITH CHECK (
  user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
  AND requested_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
  AND grant_status='PENDING'
  AND approved_by_user_id IS NULL
  AND decided_by_user_id IS NULL
  AND decided_at IS NULL
  AND decision_reason IS NULL
  AND expires_at IS NULL
  AND revoked_at IS NULL
  AND revoked_by_user_id IS NULL
  AND revocation_reason IS NULL
  AND row_version=1
);

-- The configured bootstrap reviewer can read only access-manager grant rows
-- to confirm whether a current manager exists and to recover after expiry or
-- revocation. They cannot read operational capability grants.
DROP POLICY IF EXISTS ttl_feedback_grants_bootstrap_select_v2
  ON public.ttl_feedback_platform_access_grants_v1;
CREATE POLICY ttl_feedback_grants_bootstrap_select_v2
ON public.ttl_feedback_platform_access_grants_v1
FOR SELECT TO ttl_app_runtime
USING (
  COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
  AND COALESCE(NULLIF(current_setting('ttl.feedback_access_bootstrap',true),''),'false')='true'
  AND capability_code='feedback.access.manage'
  AND grant_status IN ('PENDING','ACTIVE','REJECTED','REVOKED','EXPIRED')
);

-- Bootstrap review can change only the pending access-manager request selected
-- by the configured reviewer. It cannot grant operational feedback capabilities
-- or revoke an active grant.
DROP POLICY IF EXISTS ttl_feedback_grants_bootstrap_decision_v2
  ON public.ttl_feedback_platform_access_grants_v1;
CREATE POLICY ttl_feedback_grants_bootstrap_decision_v2
ON public.ttl_feedback_platform_access_grants_v1
FOR UPDATE TO ttl_app_runtime
USING (
  COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
  AND COALESCE(NULLIF(current_setting('ttl.feedback_access_bootstrap',true),''),'false')='true'
  AND capability_code='feedback.access.manage'
  AND (
    (
      grant_status='PENDING'
      AND requested_by_user_id <> NULLIF(current_setting('ttl.user_id',true),'')::integer
    )
    OR (
      grant_status='ACTIVE'
      AND expires_at IS NOT NULL
      AND expires_at <= now()
      AND approved_by_user_id IS NOT NULL
    )
  )
)
WITH CHECK (
  COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
  AND COALESCE(NULLIF(current_setting('ttl.feedback_access_bootstrap',true),''),'false')='true'
  AND capability_code='feedback.access.manage'
  AND (
    (
      grant_status IN ('ACTIVE','REJECTED')
      AND requested_by_user_id <> NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND decided_by_user_id IS NOT DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND (
        (grant_status='ACTIVE' AND approved_by_user_id IS NOT DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer)
        OR (grant_status='REJECTED' AND approved_by_user_id IS NULL)
      )
    )
    OR (
      grant_status='EXPIRED'
      AND expires_at IS NOT NULL
      AND expires_at <= now()
      AND approved_by_user_id IS NOT NULL
    )
  )
);

-- Preserve the existing manager RLS policy but explicitly scope runtime UPDATE
-- columns. No runtime DELETE privilege is granted.
REVOKE INSERT,UPDATE,DELETE ON public.ttl_feedback_platform_access_grants_v1 FROM PUBLIC,ttl_app_runtime;
GRANT INSERT (user_id,capability_code,requested_by_user_id,reason)
  ON public.ttl_feedback_platform_access_grants_v1 TO ttl_app_runtime;
GRANT UPDATE (
  grant_status,
  approved_by_user_id,
  decided_by_user_id,
  decided_at,
  decision_reason,
  expires_at,
  revoked_at,
  revoked_by_user_id,
  revocation_reason,
  row_version
) ON public.ttl_feedback_platform_access_grants_v1 TO ttl_app_runtime;

COMMIT;
