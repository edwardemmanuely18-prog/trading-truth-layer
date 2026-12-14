-- TTL Batch 1B / Stage C-compatibility: update existing WLC function bodies to
-- read the effective-state projection while retaining FOR SHARE locking on the
-- original integrity_alerts row. Original FK constraints continue to reference
-- integrity_alerts(id); no WLC data is rewritten.

BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '30s';

DO $guard$
BEGIN
  IF current_database() <> 'neondb' THEN RAISE EXCEPTION 'WLC compatibility patch requires neondb'; END IF;
  IF current_user <> 'neondb_owner' THEN RAISE EXCEPTION 'WLC compatibility patch requires neondb_owner'; END IF;
  IF to_regclass('public.ttl_integrity_alert_effective_v2') IS NULL THEN
    RAISE EXCEPTION 'Effective integrity alert view is missing; apply Batch 1B foundation first';
  END IF;
  IF to_regprocedure('public.ttl_wlc_create_request_v2(integer,text,integer,text,text,uuid,integer)') IS NULL
     OR to_regprocedure('public.ttl_wlc_assess_request_v2(integer,uuid,text)') IS NULL
     OR to_regprocedure('public.ttl_wlc_execute_request_v2(integer,uuid,text)') IS NULL
     OR to_regprocedure('public.ttl_wlc_collect_disposition_evidence_v2(integer)') IS NULL THEN
    RAISE EXCEPTION 'One or more expected WLC function signatures are missing';
  END IF;
END;
$guard$;

CREATE TABLE IF NOT EXISTS public.ttl_integrity_alert_wlc_function_backups_v2 (
  function_identity text PRIMARY KEY,
  function_definition text NOT NULL,
  backup_created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  patch_version varchar(32) NOT NULL DEFAULT 'TTL_BATCH1B_WLC_COMPAT_1.0.0'
);

DO $patch$
DECLARE
  v_identity text;
  v_oid regprocedure;
  v_definition text;
  v_updated text;
  v_backup text;
  v_old text;
  v_new text;
  v_expected integer;
  v_count integer;
  v_is_wlc03b boolean;
  v_rows integer := 0;
  v_identities text[] := ARRAY[
    'public.ttl_wlc_create_request_v2(integer,text,integer,text,text,uuid,integer)',
    'public.ttl_wlc_assess_request_v2(integer,uuid,text)',
    'public.ttl_wlc_execute_request_v2(integer,uuid,text)',
    'public.ttl_wlc_collect_disposition_evidence_v2(integer)'
  ];
BEGIN
  FOREACH v_identity IN ARRAY v_identities LOOP
    v_oid := to_regprocedure(v_identity);
    IF v_oid IS NULL THEN RAISE EXCEPTION 'WLC function disappeared during patch: %',v_identity; END IF;
    SELECT function_definition INTO v_backup
    FROM public.ttl_integrity_alert_wlc_function_backups_v2
    WHERE function_identity=v_identity;
    v_definition := pg_get_functiondef(v_oid);

    IF v_identity LIKE '%ttl_wlc_collect_disposition_evidence_v2%' THEN
      IF position('public.ttl_integrity_alert_effective_v2' IN v_definition)>0 THEN
        IF v_backup IS NULL THEN
          RAISE EXCEPTION 'WLC function % is already patched but has no recorded original definition; stop for manual reconciliation',v_identity;
        END IF;
        CONTINUE;
      END IF;
      v_old := 'FROM public.integrity_alerts WHERE workspace_id=p_workspace_id;';
      v_new := 'FROM public.ttl_integrity_alert_effective_v2 WHERE workspace_id=p_workspace_id;';
      v_expected := 1;
      v_is_wlc03b := true;
    ELSE
      IF position('public.ttl_integrity_alert_effective_v2' IN v_definition)>0 THEN
        IF v_backup IS NULL THEN
          RAISE EXCEPTION 'WLC function % is already patched but has no recorded original definition; stop for manual reconciliation',v_identity;
        END IF;
        CONTINUE;
      END IF;
      v_old := 'SELECT lower(a.status) INTO v_alert_status FROM public.integrity_alerts a WHERE';
      v_new := 'SELECT lower(s.status) INTO v_alert_status FROM public.integrity_alerts a JOIN public.ttl_integrity_alert_effective_v2 s ON s.id=a.id AND s.workspace_id=a.workspace_id WHERE';
      v_expected := 1;
      v_is_wlc03b := false;
    END IF;

    v_count := (length(v_definition)-length(replace(v_definition,v_old,''))) / NULLIF(length(v_old),0);
    IF v_count <> v_expected THEN
      RAISE EXCEPTION 'WLC function % expected % source fragment(s), found %; no function body was changed',v_identity,v_expected,v_count;
    END IF;
    v_updated := replace(v_definition,v_old,v_new);

    IF NOT v_is_wlc03b THEN
      v_old := 'AND a.workspace_id=p_workspace_id FOR SHARE;';
      v_new := 'AND a.workspace_id=p_workspace_id FOR SHARE OF a;';
      v_count := (length(v_updated)-length(replace(v_updated,v_old,''))) / NULLIF(length(v_old),0);
      IF v_count <> 1 THEN
        RAISE EXCEPTION 'WLC function % did not contain exactly one expected row-lock clause; found %',v_identity,v_count;
      END IF;
      v_updated := replace(v_updated,v_old,v_new);
    END IF;

    IF v_backup IS NULL THEN
      INSERT INTO public.ttl_integrity_alert_wlc_function_backups_v2(function_identity,function_definition)
      VALUES (v_identity,v_definition);
    ELSE
      RAISE EXCEPTION 'A prior WLC backup exists but the function is not patched; stop for manual reconciliation: %',v_identity;
    END IF;

    EXECUTE v_updated;
    v_rows := v_rows + 1;
  END LOOP;
  RAISE NOTICE 'TTL_BATCH1B_WLC_COMPAT_PATCHED_FUNCTIONS=%',v_rows;
END;
$patch$;

REVOKE ALL ON TABLE public.ttl_integrity_alert_wlc_function_backups_v2 FROM PUBLIC, ttl_app_runtime;
ALTER TABLE public.ttl_integrity_alert_wlc_function_backups_v2 OWNER TO neondb_owner;

COMMIT;
