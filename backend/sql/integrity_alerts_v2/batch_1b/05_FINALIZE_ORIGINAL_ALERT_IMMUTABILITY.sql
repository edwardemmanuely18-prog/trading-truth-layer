-- TTL Batch 1B / Final Stage F ONLY.
-- DO NOT RUN DURING STAGE A/B. Requires completed application cutover, updated
-- all dashboard/read consumers, migrated maintenance scripts, successful full
-- regression, and explicit change approval.

BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '30s';

DO $guard$
DECLARE
  v_base bigint;
  v_state bigint;
  v_missing bigint;
BEGIN
  IF current_database()<>'neondb' THEN RAISE EXCEPTION 'Final immutability gate requires neondb'; END IF;
  IF current_user<>'neondb_owner' THEN RAISE EXCEPTION 'Final immutability gate requires neondb_owner'; END IF;
  IF to_regprocedure('public.ttl_integrity_alert_apply_transition_v2(integer,integer,text,text,text,text,text,text,text,jsonb)') IS NULL
     OR to_regclass('public.ttl_integrity_alert_effective_v2') IS NULL THEN
    RAISE EXCEPTION 'Batch 1B transition foundation is missing';
  END IF;
  SELECT count(*) INTO v_base FROM public.integrity_alerts;
  SELECT count(*) INTO v_state FROM public.ttl_integrity_alert_state_current_v2;
  SELECT count(*) INTO v_missing FROM public.integrity_alerts a
    LEFT JOIN public.ttl_integrity_alert_state_current_v2 s
      ON s.alert_id=a.id AND s.workspace_id=a.workspace_id
    WHERE s.alert_id IS NULL;
  IF v_base<>v_state OR v_missing<>0 THEN
    RAISE EXCEPTION 'Cannot finalize immutability: source %, state %, missing %',v_base,v_state,v_missing;
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgrelid='public.integrity_alerts'::regclass
      AND tgname='trg_ttl_integrity_alerts_immutable_v2'
      AND NOT tgisinternal
  ) THEN
    RAISE EXCEPTION 'Immutability trigger already exists; reconcile manually';
  END IF;
END;
$guard$;

CREATE FUNCTION public.ttl_integrity_alerts_reject_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog','public'
AS $function$
BEGIN
  RAISE EXCEPTION 'Original integrity alert records are immutable after Batch 1B cutover; use the transition ledger.'
    USING ERRCODE='55000';
END;
$function$;
ALTER FUNCTION public.ttl_integrity_alerts_reject_mutation_v2() OWNER TO neondb_owner;
CREATE TRIGGER trg_ttl_integrity_alerts_immutable_v2
  BEFORE UPDATE OR DELETE ON public.integrity_alerts
  FOR EACH ROW EXECUTE FUNCTION public.ttl_integrity_alerts_reject_mutation_v2();
REVOKE ALL ON FUNCTION public.ttl_integrity_alerts_reject_mutation_v2() FROM PUBLIC, ttl_app_runtime;

COMMIT;
