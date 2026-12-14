-- TTL Batch 1B / Stage A: additive transition ledger and current-state projection.
-- Apply only after 00_PREFLIGHT_READ_ONLY.sql passes on the approved acceptance branch.
-- This script does NOT UPDATE or DELETE any row in public.integrity_alerts.

BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '60s';

DO $guard$
DECLARE
  v_runtime oid;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'TTL Batch 1B requires database neondb; found %', current_database();
  END IF;
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'TTL Batch 1B apply requires neondb_owner; found %', current_user;
  END IF;
  IF to_regclass('public.integrity_alerts') IS NULL THEN
    RAISE EXCEPTION 'public.integrity_alerts is required';
  END IF;
  SELECT oid INTO v_runtime FROM pg_roles WHERE rolname='ttl_app_runtime';
  IF v_runtime IS NULL OR EXISTS (
    SELECT 1 FROM pg_roles WHERE oid=v_runtime
      AND (rolsuper OR rolbypassrls)
  ) THEN
    RAISE EXCEPTION 'ttl_app_runtime is missing or unsafe';
  END IF;
  IF to_regclass('public.ttl_integrity_alert_transitions_v2') IS NOT NULL
     OR to_regclass('public.ttl_integrity_alert_state_current_v2') IS NOT NULL
     OR to_regclass('public.ttl_integrity_alert_effective_v2') IS NOT NULL
     OR to_regprocedure('public.ttl_integrity_alert_apply_transition_v2(integer,integer,text,text,text,text,text,text,text,jsonb)') IS NOT NULL THEN
    RAISE EXCEPTION 'Batch 1B objects already exist; use the reconciliation procedure rather than applying over them';
  END IF;
END;
$guard$;

CREATE TABLE public.ttl_integrity_alert_transitions_v2 (
  transition_id bigserial PRIMARY KEY,
  workspace_id integer NOT NULL,
  alert_id integer NOT NULL REFERENCES public.integrity_alerts(id) ON DELETE RESTRICT,
  sequence_no bigint NOT NULL CHECK (sequence_no >= 1),
  from_status varchar(32) NULL,
  to_status varchar(32) NOT NULL CHECK (length(btrim(to_status)) > 0),
  actor_kind varchar(24) NOT NULL CHECK (actor_kind IN ('system','internal_user','service','maintenance')),
  actor_id varchar(256) NOT NULL CHECK (length(btrim(actor_id)) > 0),
  transition_source varchar(64) NOT NULL CHECK (length(btrim(transition_source)) > 0),
  reason text NOT NULL CHECK (length(btrim(reason)) > 0),
  notes text NULL,
  metadata_json jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(metadata_json)='object'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT uq_ttl_integrity_alert_transition_sequence_v2 UNIQUE(alert_id, sequence_no),
  CONSTRAINT uq_ttl_integrity_alert_transition_workspace_id_v2 UNIQUE(workspace_id, alert_id, transition_id)
);

CREATE INDEX ix_ttl_integrity_alert_transitions_workspace_alert_v2
  ON public.ttl_integrity_alert_transitions_v2(workspace_id, alert_id, sequence_no DESC);
CREATE INDEX ix_ttl_integrity_alert_transitions_workspace_created_v2
  ON public.ttl_integrity_alert_transitions_v2(workspace_id, created_at DESC);

CREATE TABLE public.ttl_integrity_alert_state_current_v2 (
  alert_id integer PRIMARY KEY REFERENCES public.integrity_alerts(id) ON DELETE RESTRICT,
  workspace_id integer NOT NULL,
  current_status varchar(32) NOT NULL CHECK (length(btrim(current_status)) > 0),
  state_version bigint NOT NULL CHECK (state_version >= 1),
  last_transition_id bigint NOT NULL REFERENCES public.ttl_integrity_alert_transitions_v2(transition_id) ON DELETE RESTRICT,
  acknowledged_at timestamptz NULL,
  acknowledged_by varchar(256) NULL,
  investigation_notes text NULL,
  resolution_notes text NULL,
  resolved_by varchar(256) NULL,
  resolved_at timestamptz NULL,
  last_transition_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT uq_ttl_integrity_alert_state_workspace_alert_v2 UNIQUE(workspace_id, alert_id)
);

CREATE INDEX ix_ttl_integrity_alert_state_workspace_status_v2
  ON public.ttl_integrity_alert_state_current_v2(workspace_id, current_status);

-- Append-only event history. Direct runtime DML is withheld; writes are performed
-- by the SECURITY DEFINER transition function below after workspace-context checks.
ALTER TABLE public.ttl_integrity_alert_transitions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_integrity_alert_state_current_v2 ENABLE ROW LEVEL SECURITY;

CREATE POLICY ttl_integrity_alert_transitions_workspace_select_v2
  ON public.ttl_integrity_alert_transitions_v2 FOR SELECT
  USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_integrity_alert_state_workspace_select_v2
  ON public.ttl_integrity_alert_state_current_v2 FOR SELECT
  USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE FUNCTION public.ttl_integrity_alert_reject_history_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog','public'
AS $function$
BEGIN
  RAISE EXCEPTION 'Integrity alert transition history is append-only' USING ERRCODE='55000';
END;
$function$;

CREATE TRIGGER trg_ttl_integrity_alert_transitions_no_update_delete_v2
  BEFORE UPDATE OR DELETE ON public.ttl_integrity_alert_transitions_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_integrity_alert_reject_history_mutation_v2();

CREATE VIEW public.ttl_integrity_alert_effective_v2
WITH (security_invoker = true)
AS
SELECT
  a.id,
  a.workspace_id,
  a.severity,
  a.alert_type,
  a.entity_type,
  a.entity_id,
  a.message,
  a.summary,
  COALESCE(s.current_status, lower(COALESCE(NULLIF(btrim(a.status), ''), 'open'))) AS status,
  COALESCE(s.acknowledged_at, a.acknowledged_at AT TIME ZONE 'UTC') AS acknowledged_at,
  COALESCE(s.acknowledged_by, a.acknowledged_by) AS acknowledged_by,
  COALESCE(s.investigation_notes, a.investigation_notes) AS investigation_notes,
  COALESCE(s.resolution_notes, a.resolution_notes) AS resolution_notes,
  COALESCE(s.resolved_by, a.resolved_by) AS resolved_by,
  COALESCE(s.resolved_at, a.resolved_at AT TIME ZONE 'UTC') AS resolved_at,
  a.created_at,
  s.state_version,
  s.last_transition_id,
  s.last_transition_at
FROM public.integrity_alerts a
LEFT JOIN public.ttl_integrity_alert_state_current_v2 s
  ON s.alert_id = a.id AND s.workspace_id = a.workspace_id;

COMMENT ON VIEW public.ttl_integrity_alert_effective_v2 IS
  'Canonical compatibility projection for effective alert state. Base integrity_alerts rows remain unchanged after transition-ledger cutover.';
COMMENT ON TABLE public.ttl_integrity_alert_transitions_v2 IS
  'Append-only integrity alert status transition history. Baseline entries record only the state observed at Batch 1B migration time; they do not claim reconstructed historical transitions.';
COMMENT ON TABLE public.ttl_integrity_alert_state_current_v2 IS
  'Database-maintained current-state projection for integrity alert transitions.';

-- Backfill one baseline event per existing alert. No source alert row is updated.
INSERT INTO public.ttl_integrity_alert_transitions_v2 (
  workspace_id, alert_id, sequence_no, from_status, to_status,
  actor_kind, actor_id, transition_source, reason, notes, metadata_json, created_at
)
SELECT
  a.workspace_id,
  a.id,
  1,
  NULL,
  lower(COALESCE(NULLIF(btrim(a.status), ''), 'open')),
  'system',
  'TTL_BATCH1B_BASELINE',
  'baseline_backfill',
  'Observed initial alert state at Batch 1B cutover; no prior transition history is inferred.',
  NULL,
  jsonb_build_object('baseline', true, 'baseline_version', '1.0.0'),
  clock_timestamp()
FROM public.integrity_alerts a;

INSERT INTO public.ttl_integrity_alert_state_current_v2 (
  alert_id, workspace_id, current_status, state_version, last_transition_id,
  acknowledged_at, acknowledged_by, investigation_notes,
  resolution_notes, resolved_by, resolved_at,
  last_transition_at, updated_at
)
SELECT
  a.id,
  a.workspace_id,
  t.to_status,
  1,
  t.transition_id,
  a.acknowledged_at AT TIME ZONE 'UTC',
  a.acknowledged_by,
  a.investigation_notes,
  a.resolution_notes,
  a.resolved_by,
  a.resolved_at AT TIME ZONE 'UTC',
  t.created_at,
  clock_timestamp()
FROM public.integrity_alerts a
JOIN public.ttl_integrity_alert_transitions_v2 t
  ON t.alert_id = a.id AND t.workspace_id = a.workspace_id AND t.sequence_no = 1;

CREATE FUNCTION public.ttl_integrity_alert_apply_transition_v2(
  p_workspace_id integer,
  p_alert_id integer,
  p_to_status text,
  p_actor_kind text,
  p_actor_id text,
  p_reason text,
  p_notes text,
  p_transition_source text,
  p_expected_status text,
  p_metadata_json jsonb
)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
  v_alert public.integrity_alerts%ROWTYPE;
  v_state public.ttl_integrity_alert_state_current_v2%ROWTYPE;
  v_to_status text;
  v_actor_kind text;
  v_actor_id text;
  v_reason text;
  v_source text;
  v_workspace_context integer;
  v_user_context text;
  v_transition_id bigint;
BEGIN
  IF p_workspace_id IS NULL OR p_alert_id IS NULL THEN
    RAISE EXCEPTION 'workspace_id and alert_id are required' USING ERRCODE='22023';
  END IF;
  v_workspace_context := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
  IF v_workspace_context IS DISTINCT FROM p_workspace_id THEN
    RAISE EXCEPTION 'integrity alert workspace context mismatch' USING ERRCODE='42501';
  END IF;

  v_to_status := lower(btrim(COALESCE(p_to_status,'')));
  v_actor_kind := lower(btrim(COALESCE(p_actor_kind,'')));
  v_actor_id := btrim(COALESCE(p_actor_id,''));
  v_reason := btrim(COALESCE(p_reason,''));
  v_source := btrim(COALESCE(p_transition_source,''));

  IF v_to_status NOT IN ('open','acknowledged','investigating','resolved','closed') THEN
    RAISE EXCEPTION 'unsupported integrity alert target status: %', v_to_status USING ERRCODE='22023';
  END IF;
  IF v_actor_kind NOT IN ('internal_user','service','maintenance') OR length(v_actor_id)=0 OR length(v_actor_id)>256 THEN
    RAISE EXCEPTION 'invalid integrity alert actor' USING ERRCODE='22023';
  END IF;
  IF v_actor_kind='internal_user' THEN
    v_user_context := NULLIF(current_setting('ttl.user_id', true), '');
    IF v_user_context IS NULL OR v_actor_id IS DISTINCT FROM v_user_context THEN
      RAISE EXCEPTION 'integrity alert actor does not match authenticated workspace context' USING ERRCODE='42501';
    END IF;
  END IF;
  IF length(v_reason)=0 OR length(v_reason)>2048 OR length(v_source)=0 OR length(v_source)>64 THEN
    RAISE EXCEPTION 'integrity alert reason/source is invalid' USING ERRCODE='22023';
  END IF;
  IF p_metadata_json IS NOT NULL AND jsonb_typeof(p_metadata_json)<>'object' THEN
    RAISE EXCEPTION 'integrity alert metadata must be a JSON object' USING ERRCODE='22023';
  END IF;

  SELECT * INTO v_alert
  FROM public.integrity_alerts
  WHERE id=p_alert_id AND workspace_id=p_workspace_id
  FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'integrity alert not found in requested workspace' USING ERRCODE='P0002';
  END IF;

  SELECT * INTO v_state
  FROM public.ttl_integrity_alert_state_current_v2
  WHERE alert_id=p_alert_id AND workspace_id=p_workspace_id
  FOR UPDATE;

  -- New alerts created after the migration receive their own observed baseline row
  -- before the first real transition. This is serialized by the locked parent alert.
  IF NOT FOUND THEN
    INSERT INTO public.ttl_integrity_alert_transitions_v2 (
      workspace_id, alert_id, sequence_no, from_status, to_status,
      actor_kind, actor_id, transition_source, reason, metadata_json
    ) VALUES (
      p_workspace_id, p_alert_id, 1, NULL,
      lower(COALESCE(NULLIF(btrim(v_alert.status), ''), 'open')),
      'system', 'TTL_BATCH1B_NEW_ALERT_BASELINE', 'alert_created_baseline',
      'Observed initial state for an alert created after Batch 1B cutover; no prior transition history is inferred.',
      jsonb_build_object('baseline',true,'baseline_version','1.0.0')
    ) RETURNING transition_id INTO v_transition_id;

    INSERT INTO public.ttl_integrity_alert_state_current_v2 (
      alert_id, workspace_id, current_status, state_version, last_transition_id,
      acknowledged_at, acknowledged_by, investigation_notes,
      resolution_notes, resolved_by, resolved_at, last_transition_at
    ) VALUES (
      p_alert_id, p_workspace_id,
      lower(COALESCE(NULLIF(btrim(v_alert.status), ''), 'open')),
      1, v_transition_id,
      v_alert.acknowledged_at AT TIME ZONE 'UTC', v_alert.acknowledged_by,
      v_alert.investigation_notes, v_alert.resolution_notes,
      v_alert.resolved_by, v_alert.resolved_at AT TIME ZONE 'UTC',
      clock_timestamp()
    ) RETURNING * INTO v_state;
  END IF;

  IF p_expected_status IS NOT NULL
     AND lower(btrim(p_expected_status)) IS DISTINCT FROM v_state.current_status THEN
    RAISE EXCEPTION 'stale integrity alert state: expected %, found %', p_expected_status, v_state.current_status
      USING ERRCODE='40001';
  END IF;

  IF v_to_status = v_state.current_status THEN
    RETURN NULL;
  END IF;

  IF NOT (
    (v_state.current_status='open' AND v_to_status IN ('acknowledged','investigating','resolved','closed'))
    OR (v_state.current_status='acknowledged' AND v_to_status IN ('investigating','resolved','closed'))
    OR (v_state.current_status='investigating' AND v_to_status IN ('resolved','closed'))
    OR (v_state.current_status='resolved' AND v_to_status='closed')
  ) THEN
    RAISE EXCEPTION 'invalid integrity alert transition: % -> %', v_state.current_status, v_to_status
      USING ERRCODE='22023';
  END IF;

  INSERT INTO public.ttl_integrity_alert_transitions_v2 (
    workspace_id, alert_id, sequence_no, from_status, to_status,
    actor_kind, actor_id, transition_source, reason, notes, metadata_json
  ) VALUES (
    p_workspace_id, p_alert_id, v_state.state_version + 1,
    v_state.current_status, v_to_status,
    v_actor_kind, v_actor_id, v_source, v_reason, p_notes,
    COALESCE(p_metadata_json,'{}'::jsonb)
  ) RETURNING transition_id INTO v_transition_id;

  UPDATE public.ttl_integrity_alert_state_current_v2
  SET current_status = v_to_status,
      state_version = state_version + 1,
      last_transition_id = v_transition_id,
      acknowledged_by = CASE WHEN v_to_status IN ('acknowledged','investigating') THEN v_actor_id ELSE acknowledged_by END,
      acknowledged_at = CASE WHEN v_to_status='acknowledged' THEN clock_timestamp() ELSE acknowledged_at END,
      investigation_notes = CASE WHEN v_to_status='investigating' AND p_notes IS NOT NULL THEN p_notes ELSE investigation_notes END,
      resolution_notes = CASE WHEN v_to_status='resolved' AND p_notes IS NOT NULL THEN p_notes ELSE resolution_notes END,
      resolved_by = CASE WHEN v_to_status='resolved' THEN v_actor_id ELSE resolved_by END,
      resolved_at = CASE WHEN v_to_status='resolved' THEN clock_timestamp() ELSE resolved_at END,
      last_transition_at = clock_timestamp(),
      updated_at = clock_timestamp()
  WHERE alert_id=p_alert_id AND workspace_id=p_workspace_id;

  RETURN v_transition_id;
END;
$function$;

ALTER FUNCTION public.ttl_integrity_alert_apply_transition_v2(integer,integer,text,text,text,text,text,text,text,jsonb)
  OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_integrity_alert_reject_history_mutation_v2() OWNER TO neondb_owner;

REVOKE ALL ON TABLE public.ttl_integrity_alert_transitions_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON TABLE public.ttl_integrity_alert_state_current_v2 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_integrity_alert_transitions_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_integrity_alert_state_current_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_integrity_alert_effective_v2 TO ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_integrity_alert_apply_transition_v2(integer,integer,text,text,text,text,text,text,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_integrity_alert_apply_transition_v2(integer,integer,text,text,text,text,text,text,text,jsonb) TO ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_integrity_alert_reject_history_mutation_v2() FROM PUBLIC, ttl_app_runtime;

DO $post_apply$
DECLARE
  v_base bigint;
  v_state bigint;
  v_baseline bigint;
  v_missing bigint;
BEGIN
  SELECT count(*) INTO v_base FROM public.integrity_alerts;
  SELECT count(*) INTO v_state FROM public.ttl_integrity_alert_state_current_v2;
  SELECT count(*) INTO v_baseline FROM public.ttl_integrity_alert_transitions_v2 WHERE sequence_no=1;
  SELECT count(*) INTO v_missing
  FROM public.integrity_alerts a
  LEFT JOIN public.ttl_integrity_alert_state_current_v2 s
    ON s.alert_id=a.id AND s.workspace_id=a.workspace_id
  WHERE s.alert_id IS NULL;
  IF v_base<>v_state OR v_base<>v_baseline OR v_missing<>0 THEN
    RAISE EXCEPTION 'Batch 1B baseline mismatch: base %, state %, baseline %, missing %',v_base,v_state,v_baseline,v_missing;
  END IF;
  RAISE NOTICE 'TTL_BATCH1B_FOUNDATION_APPLY=PASS';
  RAISE NOTICE 'PRESERVED_SOURCE_ALERT_ROWS=%',v_base;
  RAISE NOTICE 'BASELINE_TRANSITIONS=%',v_baseline;
END;
$post_apply$;

COMMIT;
