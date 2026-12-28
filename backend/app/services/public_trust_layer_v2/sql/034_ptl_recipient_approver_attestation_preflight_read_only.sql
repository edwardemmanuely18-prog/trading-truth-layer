-- PTL recipient approver-attestation preflight. Read-only; run on the production primary before apply.
BEGIN;
SET TRANSACTION READ ONLY;
DO $preflight$
DECLARE
 v_resolver_owner text;
 v_resolver_secdef boolean;
 v_guard_owner text;
 v_guard_secdef boolean;
BEGIN
 IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_WRONG_TARGET_OR_OPERATOR';
 END IF;
 IF to_regclass('public.ttl_ptl_recipient_grants_v2') IS NULL
    OR to_regclass('public.ttl_ptl_recipient_grant_events_v2') IS NULL
    OR to_regclass('public.ttl_ptl_publication_governance_events_v2') IS NULL
    OR to_regclass('public.ttl_ptl_publications_v2') IS NULL
    OR to_regclass('public.ttl_ptl_publication_disclosure_snapshots_v2') IS NULL
    OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
    OR to_regclass('public.ttl_ptl_workspace_recipient_events_v2') IS NULL
    OR to_regclass('public.ttl_ptl_recipient_entities_v2') IS NULL
    OR to_regclass('public.ttl_ptl_subjects_v2') IS NULL
    OR to_regclass('public.workspace_memberships') IS NULL
    OR to_regclass('public.users') IS NULL
    OR to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NULL THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_REQUIRED_RELATION_MISSING';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE)
    OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls IS TRUE)
    OR pg_has_role('ttl_app_runtime','neondb_owner','MEMBER') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_ROLE_SECURITY_INVALID';
 END IF;
 IF to_regprocedure('public.ttl_ptl_issue_recipient_grant_v2(p_grant_id uuid,p_workspace_id integer,p_publication_id uuid,p_publication_version integer,p_disclosure_snapshot_id uuid,p_disclosure_sha256 text,p_audience_class text,p_purpose_code text,p_recipient_reference_sha256 text,p_recipient_registration_id uuid,p_registration_version integer,p_attestation_sha256 text,p_attestation_event_id uuid,p_token_sha256 text,p_actor_user_id integer,p_request_fingerprint text,p_expires_at timestamptz)') IS NOT NULL
    OR to_regprocedure('public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text)') IS NOT NULL THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_WRITER_EXISTS_RECONCILE';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_recipient_grants_v2'::regclass
                AND conname='fk_ttl_ptl_grant_registration_workspace_v2' AND convalidated) THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_REGISTRATION_FK_NOT_VALIDATED';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
                AND conname='ck_ttl_ptl_recipient_registration_assurance_v2' AND convalidated
                AND pg_get_constraintdef(oid) LIKE '%DECLARED%'
                AND pg_get_constraintdef(oid) LIKE '%REGISTRY_CONFIRMED%')
    OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_workspace_recipient_events_v2'::regclass
                AND conname='ck_ttl_ptl_recipient_event_type_v2' AND convalidated
                AND pg_get_constraintdef(oid) LIKE '%EVIDENCE_REJECTED%') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_BASE_CONSTRAINTS_INVALID';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_class WHERE oid='public.ttl_ptl_recipient_grants_v2'::regclass
                AND relrowsecurity AND relforcerowsecurity AND relowner='neondb_owner'::regrole)
    OR NOT EXISTS (SELECT 1 FROM pg_class WHERE oid='public.ttl_ptl_recipient_grant_events_v2'::regclass
                AND relrowsecurity AND relforcerowsecurity AND relowner='neondb_owner'::regrole) THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_RLS_OR_OWNER_INVALID';
 END IF;
 IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','DELETE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','TRUNCATE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','DELETE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','TRUNCATE') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_UNSAFE_RUNTIME_DML';
 END IF;
 IF to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NULL
    OR to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()') IS NULL
    OR NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
       AND t.tgfoid=to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()')
       AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal) THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_ACCESS_GUARD_MISSING';
 END IF;
 SELECT pg_get_userbyid(proowner), prosecdef INTO v_resolver_owner,v_resolver_secdef
   FROM pg_proc WHERE oid=to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
 SELECT pg_get_userbyid(proowner), prosecdef INTO v_guard_owner,v_guard_secdef
   FROM pg_proc WHERE oid=to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()');
 IF v_resolver_owner <> 'neondb_owner' OR v_resolver_secdef IS DISTINCT FROM true
    OR v_guard_owner <> 'neondb_owner' OR v_guard_secdef IS DISTINCT FROM false THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_PREFLIGHT_ACCESS_GUARD_OWNER_INVALID';
 END IF;
END;
$preflight$;
SELECT current_database() AS database_name,
 current_setting('neon.branch_id',true) AS neon_branch_id,
 current_setting('neon.project_id',true) AS neon_project_id,
 current_user AS operator_role,
 has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grants_insert_before,
 has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grants_column_insert_before,
 has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_events_insert_before,
 has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_events_column_insert_before,
 (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS historical_grants,
 (SELECT count(*) FROM public.ttl_ptl_recipient_grant_events_v2) AS historical_grant_events,
 (SELECT count(*) FROM public.ttl_ptl_publication_governance_events_v2 WHERE event_type IN ('RECIPIENT_GRANT_ISSUED','RECIPIENT_GRANT_REVOKED')) AS historical_grant_governance_events,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_events_v2) AS recipient_events,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2) AS recipient_registrations;
COMMIT;
