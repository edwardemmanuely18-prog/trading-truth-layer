-- FC-P08 / 033 — Add the restricted SELECT policy required by
-- INSERT ... RETURNING on public.audit_events.
--
-- The policy mirrors the existing staff-access INSERT allow-list. It makes
-- only the actor's allow-listed staff-access audit row visible while the
-- one-shot transaction-local audit GUC is enabled. It does not expose general
-- PLATFORM audit events or grant platform-owner audit access.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '120s';
SET LOCAL search_path TO pg_catalog, public;

DO $fc_p08_audit_returning_guard$
DECLARE
  v_runtime integer;
  v_insert_policy integer;
  v_rls boolean;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P08_AUDIT_RETURNING requires database neondb and migration role neondb_owner';
  END IF;

  IF to_regclass('public.audit_events') IS NULL THEN
    RAISE EXCEPTION 'FC_P08_AUDIT_RETURNING audit_events table is missing';
  END IF;

  SELECT relrowsecurity INTO v_rls
  FROM pg_class
  WHERE oid='public.audit_events'::regclass;
  IF v_rls IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'FC_P08_AUDIT_RETURNING requires RLS enabled on audit_events';
  END IF;

  SELECT count(*) INTO v_runtime
  FROM pg_roles
  WHERE rolname='ttl_app_runtime'
    AND NOT rolsuper
    AND NOT rolbypassrls;
  IF v_runtime <> 1 THEN
    RAISE EXCEPTION 'FC_P08_AUDIT_RETURNING ttl_app_runtime missing or has unsafe RLS attributes';
  END IF;

  SELECT count(*) INTO v_insert_policy
  FROM pg_policies
  WHERE schemaname='public'
    AND tablename='audit_events'
    AND policyname='ttl_feedback_staff_access_audit_insert_v1'
    AND cmd='INSERT'
    AND roles @> ARRAY['ttl_app_runtime']::name[]
    AND with_check LIKE '%ttl.feedback_access_audit%'
    AND with_check LIKE '%TTL_STAFF_ACCESS_REQUESTED%'
    AND with_check LIKE '%actor_id%';
  IF v_insert_policy <> 1 THEN
    RAISE EXCEPTION 'FC_P08_AUDIT_RETURNING existing narrow staff-access INSERT policy missing or incomplete';
  END IF;
END
$fc_p08_audit_returning_guard$;

DROP POLICY IF EXISTS ttl_feedback_staff_access_audit_select_v1
  ON public.audit_events;

CREATE POLICY ttl_feedback_staff_access_audit_select_v1
ON public.audit_events
FOR SELECT TO ttl_app_runtime
USING (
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

COMMENT ON POLICY ttl_feedback_staff_access_audit_select_v1
ON public.audit_events IS
'Companion visibility policy for TTL staff-access INSERT ... RETURNING only; requires one-shot audit GUC, current actor, PLATFORM provenance and fixed staff-access event/entity allow-list.';

COMMIT;
