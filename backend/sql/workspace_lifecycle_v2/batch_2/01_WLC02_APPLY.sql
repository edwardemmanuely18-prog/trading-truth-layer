BEGIN;

DO $wlc02_preflight$
DECLARE
  v_role oid;
  v_memberships integer;
  v_workspace_count bigint;
  v_existing_objects integer;
BEGIN
  IF current_database() <> 'neondb' THEN RAISE EXCEPTION 'WLC02 requires database neondb; found %',current_database(); END IF;
  IF current_user <> 'neondb_owner' THEN RAISE EXCEPTION 'WLC02 must be applied by neondb_owner; found %',current_user; END IF;
  IF to_regclass('public.ttl_workspace_lifecycle_states_v2') IS NULL OR to_regclass('public.ttl_workspace_lifecycle_events_v2') IS NULL THEN
    RAISE EXCEPTION 'WLC02 requires the WLC01 lifecycle foundation';
  END IF;
  IF to_regclass('public.integrity_alerts') IS NULL THEN RAISE EXCEPTION 'WLC02 requires public.integrity_alerts for quarantine references'; END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='integrity_alerts' AND column_name='id' AND data_type='integer')
     OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='integrity_alerts' AND column_name='workspace_id' AND data_type='integer')
     OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='integrity_alerts' AND column_name='status') THEN
    RAISE EXCEPTION 'WLC02 integrity_alerts reference columns are incompatible';
  END IF;
  SELECT count(*) INTO v_workspace_count FROM public.workspaces;
  IF v_workspace_count < 1 OR (SELECT count(*) FROM public.ttl_workspace_lifecycle_states_v2) <> v_workspace_count THEN
    RAISE EXCEPTION 'WLC02 requires one initialized lifecycle state per workspace';
  END IF;
  SELECT oid INTO v_role FROM pg_roles WHERE rolname='ttl_app_runtime';
  IF v_role IS NULL THEN RAISE EXCEPTION 'ttl_app_runtime role is missing'; END IF;
  SELECT count(*) INTO v_memberships FROM pg_auth_members WHERE member=v_role;
  IF v_memberships <> 0 OR (SELECT rolsuper OR rolbypassrls OR NOT rolcanlogin FROM pg_roles WHERE oid=v_role) THEN
    RAISE EXCEPTION 'ttl_app_runtime role attributes/memberships are unsafe';
  END IF;
  IF NOT has_schema_privilege('ttl_app_runtime','public','USAGE') OR has_schema_privilege('ttl_app_runtime','public','CREATE') THEN
    RAISE EXCEPTION 'ttl_app_runtime public schema privileges are unsafe';
  END IF;
  IF has_table_privilege('ttl_app_runtime','public.workspaces','DELETE') THEN RAISE EXCEPTION 'runtime workspace DELETE is prohibited'; END IF;
  v_existing_objects :=
      CASE WHEN to_regclass('public.ttl_workspace_lifecycle_requests_v2') IS NOT NULL THEN 1 ELSE 0 END
    + CASE WHEN to_regclass('public.ttl_workspace_lifecycle_assessments_v2') IS NOT NULL THEN 1 ELSE 0 END
    + CASE WHEN to_regclass('public.ttl_workspace_lifecycle_approvals_v2') IS NOT NULL THEN 1 ELSE 0 END
    + CASE WHEN to_regprocedure('public.ttl_wlc_create_request_v2(integer,text,integer,text,text,uuid,integer)') IS NOT NULL THEN 1 ELSE 0 END;
  IF v_existing_objects <> 0 THEN RAISE EXCEPTION 'WLC02 target objects already exist; stop for explicit reconciliation'; END IF;
  IF EXISTS (
    SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public' AND p.proname IN (
      'ttl_wlc_guard_request_mutation_v2','ttl_wlc_append_only_v2',
      'ttl_wlc_assess_request_v2','ttl_wlc_decide_request_v2','ttl_wlc_execute_request_v2'
    )
  ) THEN RAISE EXCEPTION 'WLC02 function name collision detected'; END IF;
END;
$wlc02_preflight$;

CREATE TABLE public.ttl_workspace_lifecycle_requests_v2 (
  request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
  request_type varchar(32) NOT NULL,
  status varchar(24) NOT NULL DEFAULT 'REQUESTED',
  expected_state_version integer NOT NULL,
  requested_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  reason_code varchar(64) NOT NULL,
  reason_text text NOT NULL,
  idempotency_key uuid NOT NULL,
  security_alert_id integer NULL REFERENCES public.integrity_alerts(id) ON DELETE RESTRICT,
  metadata_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  assessed_at timestamptz NULL,
  approved_at timestamptz NULL,
  executed_at timestamptz NULL,
  CONSTRAINT uq_ttl_wlc_request_workspace_request UNIQUE(workspace_id,request_id),
  CONSTRAINT uq_ttl_wlc_request_idempotency UNIQUE(workspace_id,requested_by_user_id,idempotency_key),
  CONSTRAINT ck_ttl_wlc_request_type CHECK (request_type IN ('SUSPEND','RESTORE','QUARANTINE','RELEASE_QUARANTINE','DISPOSITION')),
  CONSTRAINT ck_ttl_wlc_request_status CHECK (status IN ('REQUESTED','ASSESSED','REVIEW_REQUIRED','BLOCKED','APPROVED','REJECTED','EXECUTED')),
  CONSTRAINT ck_ttl_wlc_expected_version CHECK (expected_state_version >= 1),
  CONSTRAINT ck_ttl_wlc_reason_code CHECK (length(btrim(reason_code)) >= 3),
  CONSTRAINT ck_ttl_wlc_reason_text CHECK (length(btrim(reason_text)) >= 12),
  CONSTRAINT ck_ttl_wlc_alert_type CHECK ((request_type IN ('QUARANTINE','RELEASE_QUARANTINE')) OR security_alert_id IS NULL)
);
CREATE INDEX ix_ttl_wlc_requests_workspace_created ON public.ttl_workspace_lifecycle_requests_v2(workspace_id,created_at DESC);
CREATE UNIQUE INDEX uq_ttl_wlc_one_open_request_per_workspace ON public.ttl_workspace_lifecycle_requests_v2(workspace_id)
  WHERE status IN ('REQUESTED','ASSESSED','APPROVED');
CREATE UNIQUE INDEX uq_ttl_wlc_one_disposition_review_per_workspace ON public.ttl_workspace_lifecycle_requests_v2(workspace_id)
  WHERE request_type='DISPOSITION' AND status='REVIEW_REQUIRED';

CREATE TABLE public.ttl_workspace_lifecycle_assessments_v2 (
  assessment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id integer NOT NULL,
  request_id uuid NOT NULL,
  assessment_number integer NOT NULL,
  outcome varchar(24) NOT NULL,
  details_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  assessed_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ttl_wlc_assessment_request FOREIGN KEY(workspace_id,request_id)
    REFERENCES public.ttl_workspace_lifecycle_requests_v2(workspace_id,request_id) ON DELETE RESTRICT,
  CONSTRAINT uq_ttl_wlc_assessment_number UNIQUE(workspace_id,request_id,assessment_number),
  CONSTRAINT ck_ttl_wlc_assessment_number CHECK (assessment_number >= 1),
  CONSTRAINT ck_ttl_wlc_assessment_outcome CHECK (outcome IN ('READY','BLOCKED','REVIEW_REQUIRED'))
);
CREATE INDEX ix_ttl_wlc_assessments_request ON public.ttl_workspace_lifecycle_assessments_v2(workspace_id,request_id,assessment_number DESC);

CREATE TABLE public.ttl_workspace_lifecycle_approvals_v2 (
  approval_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id integer NOT NULL,
  request_id uuid NOT NULL,
  approver_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  decision varchar(16) NOT NULL,
  reason_text text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ttl_wlc_approval_request FOREIGN KEY(workspace_id,request_id)
    REFERENCES public.ttl_workspace_lifecycle_requests_v2(workspace_id,request_id) ON DELETE RESTRICT,
  CONSTRAINT uq_ttl_wlc_one_approval_per_request UNIQUE(workspace_id,request_id),
  CONSTRAINT ck_ttl_wlc_approval_decision CHECK (decision IN ('APPROVED','REJECTED')),
  CONSTRAINT ck_ttl_wlc_approval_reason CHECK (length(btrim(reason_text)) >= 12)
);
CREATE INDEX ix_ttl_wlc_approvals_request ON public.ttl_workspace_lifecycle_approvals_v2(workspace_id,request_id,created_at DESC);

CREATE OR REPLACE FUNCTION public.ttl_wlc_guard_request_mutation_v2()
RETURNS trigger LANGUAGE plpgsql SET search_path TO 'pg_catalog','public' AS $function$
BEGIN
  IF TG_OP='DELETE' THEN RAISE EXCEPTION 'workspace lifecycle request records cannot be deleted' USING ERRCODE='55000'; END IF;
  IF TG_OP='UPDATE' THEN
    IF current_user <> 'neondb_owner' THEN RAISE EXCEPTION 'workspace lifecycle request updates require controlled database function' USING ERRCODE='42501'; END IF;
    IF NEW.request_id IS DISTINCT FROM OLD.request_id OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
      OR NEW.request_type IS DISTINCT FROM OLD.request_type OR NEW.expected_state_version IS DISTINCT FROM OLD.expected_state_version
      OR NEW.requested_by_user_id IS DISTINCT FROM OLD.requested_by_user_id OR NEW.reason_code IS DISTINCT FROM OLD.reason_code
      OR NEW.reason_text IS DISTINCT FROM OLD.reason_text OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
      OR NEW.security_alert_id IS DISTINCT FROM OLD.security_alert_id OR NEW.metadata_json IS DISTINCT FROM OLD.metadata_json
      OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
      RAISE EXCEPTION 'workspace lifecycle request identity is immutable' USING ERRCODE='55000';
    END IF;
  END IF;
  RETURN NEW;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_wlc_append_only_v2()
RETURNS trigger LANGUAGE plpgsql SET search_path TO 'pg_catalog','public' AS $function$
BEGIN
  RAISE EXCEPTION 'workspace lifecycle assessment and approval records are append-only' USING ERRCODE='55000';
END;
$function$;

CREATE TRIGGER trg_ttl_wlc_request_mutation_guard_v2
  BEFORE UPDATE OR DELETE ON public.ttl_workspace_lifecycle_requests_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_wlc_guard_request_mutation_v2();
CREATE TRIGGER trg_ttl_wlc_request_no_truncate_v2
  BEFORE TRUNCATE ON public.ttl_workspace_lifecycle_requests_v2
  FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_wlc_append_only_v2();
CREATE TRIGGER trg_ttl_wlc_assessments_no_update_delete_v2
  BEFORE UPDATE OR DELETE ON public.ttl_workspace_lifecycle_assessments_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_wlc_append_only_v2();
CREATE TRIGGER trg_ttl_wlc_assessments_no_truncate_v2
  BEFORE TRUNCATE ON public.ttl_workspace_lifecycle_assessments_v2
  FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_wlc_append_only_v2();
CREATE TRIGGER trg_ttl_wlc_approvals_no_update_delete_v2
  BEFORE UPDATE OR DELETE ON public.ttl_workspace_lifecycle_approvals_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_wlc_append_only_v2();
CREATE TRIGGER trg_ttl_wlc_approvals_no_truncate_v2
  BEFORE TRUNCATE ON public.ttl_workspace_lifecycle_approvals_v2
  FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_wlc_append_only_v2();

ALTER TABLE public.ttl_workspace_lifecycle_requests_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_workspace_lifecycle_assessments_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_workspace_lifecycle_approvals_v2 ENABLE ROW LEVEL SECURITY;
CREATE POLICY ttl_wlc_requests_workspace_select_v2 ON public.ttl_workspace_lifecycle_requests_v2
  FOR SELECT TO ttl_app_runtime USING (workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_wlc_assessments_workspace_select_v2 ON public.ttl_workspace_lifecycle_assessments_v2
  FOR SELECT TO ttl_app_runtime USING (workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_wlc_approvals_workspace_select_v2 ON public.ttl_workspace_lifecycle_approvals_v2
  FOR SELECT TO ttl_app_runtime USING (workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
REVOKE ALL ON TABLE public.ttl_workspace_lifecycle_requests_v2 FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON TABLE public.ttl_workspace_lifecycle_assessments_v2 FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON TABLE public.ttl_workspace_lifecycle_approvals_v2 FROM PUBLIC,ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_workspace_lifecycle_requests_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_workspace_lifecycle_assessments_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_workspace_lifecycle_approvals_v2 TO ttl_app_runtime;

-- Controlled request creation. Quarantine is the sole immediate transition.
CREATE OR REPLACE FUNCTION public.ttl_wlc_create_request_v2(
  p_workspace_id integer,p_request_type text,p_expected_state_version integer,
  p_reason_code text,p_reason_text text,p_idempotency_key uuid,p_security_alert_id integer DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO 'pg_catalog','public' SET statement_timeout TO '5s' AS $function$
DECLARE
  v_user_id integer; v_scope_id integer; v_state public.ttl_workspace_lifecycle_states_v2%ROWTYPE;
  v_existing public.ttl_workspace_lifecycle_requests_v2%ROWTYPE;
  v_request public.ttl_workspace_lifecycle_requests_v2%ROWTYPE; v_alert_status text; v_active_alert_id integer;
  v_to_state text; v_now timestamptz; v_superseded_ids jsonb := '[]'::jsonb;
BEGIN
  v_user_id:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  v_scope_id:=NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
  IF v_user_id IS NULL OR v_scope_id IS DISTINCT FROM p_workspace_id THEN RAISE EXCEPTION 'workspace/user context mismatch' USING ERRCODE='42501'; END IF;
  IF NOT EXISTS(SELECT 1 FROM public.workspace_memberships m WHERE m.workspace_id=p_workspace_id AND m.user_id=v_user_id AND m.membership_status='active') THEN
    RAISE EXCEPTION 'active workspace membership required' USING ERRCODE='42501';
  END IF;
  SELECT * INTO v_existing FROM public.ttl_workspace_lifecycle_requests_v2
    WHERE workspace_id=p_workspace_id AND requested_by_user_id=v_user_id AND idempotency_key=p_idempotency_key;
  IF FOUND THEN
    RETURN jsonb_build_object('request_id',v_existing.request_id,'workspace_id',v_existing.workspace_id,'request_type',v_existing.request_type,'status',v_existing.status,'expected_state_version',v_existing.expected_state_version,'idempotent_replay',true,'from_state',NULL);
  END IF;
  IF p_request_type NOT IN ('SUSPEND','RESTORE','QUARANTINE','RELEASE_QUARANTINE','DISPOSITION') THEN RAISE EXCEPTION 'unsupported request type' USING ERRCODE='22023'; END IF;
  IF length(btrim(coalesce(p_reason_code,'')))<3 OR length(btrim(coalesce(p_reason_text,'')))<12 OR p_idempotency_key IS NULL THEN
    RAISE EXCEPTION 'reason and idempotency data are required' USING ERRCODE='22023';
  END IF;
  SELECT * INTO v_state FROM public.ttl_workspace_lifecycle_states_v2 WHERE workspace_id=p_workspace_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'workspace lifecycle state not initialized' USING ERRCODE='P0002'; END IF;
  IF v_state.state_version<>p_expected_state_version THEN RAISE EXCEPTION 'stale workspace state version' USING ERRCODE='40001'; END IF;
  -- Emergency quarantine must not be blocked by a pending administrative
  -- request. It supersedes open operational requests while preserving their
  -- immutable request rows and appending explicit BLOCKED assessments.
  IF p_request_type='QUARANTINE' THEN
    SELECT COALESCE(jsonb_agg(r.request_id ORDER BY r.created_at), '[]'::jsonb) INTO v_superseded_ids
      FROM public.ttl_workspace_lifecycle_requests_v2 r
      WHERE r.workspace_id=p_workspace_id AND r.status IN ('REQUESTED','ASSESSED','REVIEW_REQUIRED','APPROVED');
    INSERT INTO public.ttl_workspace_lifecycle_assessments_v2(
      workspace_id,request_id,assessment_number,outcome,details_json,assessed_by_user_id
    )
    SELECT r.workspace_id,r.request_id,
      COALESCE((SELECT max(a.assessment_number)+1 FROM public.ttl_workspace_lifecycle_assessments_v2 a
                WHERE a.workspace_id=r.workspace_id AND a.request_id=r.request_id),1),
      'BLOCKED',jsonb_build_object('blocker','SUPERSEDED_BY_EMERGENCY_QUARANTINE','security_alert_id',p_security_alert_id),v_user_id
    FROM public.ttl_workspace_lifecycle_requests_v2 r
    WHERE r.workspace_id=p_workspace_id AND r.status IN ('REQUESTED','ASSESSED','REVIEW_REQUIRED','APPROVED');
    UPDATE public.ttl_workspace_lifecycle_requests_v2 SET status='BLOCKED',updated_at=now()
      WHERE workspace_id=p_workspace_id AND status IN ('REQUESTED','ASSESSED','REVIEW_REQUIRED','APPROVED');
  ELSIF EXISTS(SELECT 1 FROM public.ttl_workspace_lifecycle_requests_v2 r WHERE r.workspace_id=p_workspace_id AND r.status IN ('REQUESTED','ASSESSED','APPROVED')) THEN
    RAISE EXCEPTION 'another lifecycle request is still open for this workspace' USING ERRCODE='55000';
  END IF;
  IF p_request_type='SUSPEND' AND v_state.operational_state<>'ACTIVE' THEN RAISE EXCEPTION 'only ACTIVE workspaces can be suspended' USING ERRCODE='22023'; END IF;
  IF p_request_type='RESTORE' AND v_state.operational_state<>'SUSPENDED' THEN RAISE EXCEPTION 'only SUSPENDED workspaces can be restored through this request' USING ERRCODE='22023'; END IF;
  IF p_request_type='QUARANTINE' AND v_state.operational_state NOT IN ('ACTIVE','SUSPENDED') THEN RAISE EXCEPTION 'workspace state cannot enter quarantine' USING ERRCODE='22023'; END IF;
  IF p_request_type='RELEASE_QUARANTINE' AND v_state.operational_state<>'QUARANTINED' THEN RAISE EXCEPTION 'workspace is not quarantined' USING ERRCODE='22023'; END IF;
  IF p_request_type='DISPOSITION' AND v_state.operational_state<>'SUSPENDED' THEN RAISE EXCEPTION 'disposition requests require a suspended workspace' USING ERRCODE='22023'; END IF;
  IF p_request_type IN ('QUARANTINE','RELEASE_QUARANTINE') THEN
    IF p_security_alert_id IS NULL THEN RAISE EXCEPTION 'security alert reference is required' USING ERRCODE='22023'; END IF;
    SELECT lower(s.status) INTO v_alert_status FROM public.integrity_alerts a JOIN public.ttl_integrity_alert_effective_v2 s ON s.id=a.id AND s.workspace_id=a.workspace_id WHERE a.id=p_security_alert_id AND a.workspace_id=p_workspace_id FOR SHARE OF a;
    IF NOT FOUND THEN RAISE EXCEPTION 'workspace security alert reference not found' USING ERRCODE='42501'; END IF;
    IF p_request_type='QUARANTINE' AND v_alert_status IN ('resolved','closed','dismissed') THEN RAISE EXCEPTION 'quarantine requires an unresolved alert' USING ERRCODE='22023'; END IF;
    IF p_request_type='RELEASE_QUARANTINE' THEN
      SELECT NULLIF(e.metadata_json->>'security_alert_id','')::integer INTO v_active_alert_id
      FROM public.ttl_workspace_lifecycle_events_v2 e
      WHERE e.workspace_id=p_workspace_id AND e.to_state='QUARANTINED'
      ORDER BY e.state_version DESC LIMIT 1;
      IF v_active_alert_id IS NULL OR v_active_alert_id IS DISTINCT FROM p_security_alert_id THEN
        RAISE EXCEPTION 'quarantine release alert does not match the active quarantine' USING ERRCODE='42501';
      END IF;
      IF v_alert_status NOT IN ('resolved','closed') THEN RAISE EXCEPTION 'quarantine release requires a resolved alert' USING ERRCODE='22023'; END IF;
    END IF;
  ELSIF p_security_alert_id IS NOT NULL THEN RAISE EXCEPTION 'security_alert_id is only valid for quarantine operations' USING ERRCODE='22023';
  END IF;
  INSERT INTO public.ttl_workspace_lifecycle_requests_v2(
    workspace_id,request_type,status,expected_state_version,requested_by_user_id,
    reason_code,reason_text,idempotency_key,security_alert_id,metadata_json
  ) VALUES (
    p_workspace_id,p_request_type,'REQUESTED',p_expected_state_version,v_user_id,
    upper(p_reason_code),btrim(p_reason_text),p_idempotency_key,p_security_alert_id,
    jsonb_build_object('source','workspace_lifecycle_batch_2')
  ) RETURNING * INTO v_request;
  IF p_request_type='QUARANTINE' THEN
    v_to_state:='QUARANTINED'; v_now:=now();
    UPDATE public.ttl_workspace_lifecycle_states_v2 SET operational_state=v_to_state,
      state_version=state_version+1,last_reason_code=upper(p_reason_code),last_reason_text=btrim(p_reason_text),
      last_actor_user_id=v_user_id,updated_at=v_now WHERE workspace_id=p_workspace_id;
    INSERT INTO public.ttl_workspace_lifecycle_events_v2(
      workspace_id,state_version,event_type,from_state,to_state,actor_kind,actor_user_id,
      reason_code,reason_text,metadata_json
    ) VALUES (p_workspace_id,v_state.state_version+1,'STATE_TRANSITIONED',v_state.operational_state,
      v_to_state,'USER',v_user_id,upper(p_reason_code),btrim(p_reason_text),
      jsonb_build_object('request_id',v_request.request_id,'security_alert_id',p_security_alert_id,'transition','QUARANTINE'));
    UPDATE public.ttl_workspace_lifecycle_requests_v2 SET status='EXECUTED',executed_at=v_now,updated_at=v_now WHERE request_id=v_request.request_id;
    RETURN jsonb_build_object('request_id',v_request.request_id,'workspace_id',p_workspace_id,'request_type',p_request_type,
      'status','EXECUTED','from_state',v_state.operational_state,'to_state',v_to_state,
      'expected_state_version',p_expected_state_version,'new_state_version',p_expected_state_version+1,
      'security_alert_id',p_security_alert_id,'idempotent_replay',false);
  END IF;
  RETURN jsonb_build_object('request_id',v_request.request_id,'workspace_id',p_workspace_id,'request_type',p_request_type,
    'status','REQUESTED','from_state',v_state.operational_state,'expected_state_version',p_expected_state_version,
    'security_alert_id',p_security_alert_id,'idempotent_replay',false);
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_wlc_assess_request_v2(p_workspace_id integer,p_request_id uuid,p_reason_text text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO 'pg_catalog','public' SET statement_timeout TO '5s' AS $function$
DECLARE
  v_user_id integer; v_scope_id integer; v_request public.ttl_workspace_lifecycle_requests_v2%ROWTYPE;
  v_state public.ttl_workspace_lifecycle_states_v2%ROWTYPE; v_outcome text; v_details jsonb; v_num integer; v_alert_status text; v_active_alert_id integer; v_quarantine_prior_state text;
BEGIN
  v_user_id:=NULLIF(current_setting('ttl.user_id',true),'')::integer; v_scope_id:=NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
  IF v_user_id IS NULL OR v_scope_id IS DISTINCT FROM p_workspace_id THEN RAISE EXCEPTION 'workspace/user context mismatch' USING ERRCODE='42501'; END IF;
  IF NOT EXISTS(SELECT 1 FROM public.workspace_memberships m WHERE m.workspace_id=p_workspace_id AND m.user_id=v_user_id AND m.membership_status='active') THEN RAISE EXCEPTION 'active membership required' USING ERRCODE='42501'; END IF;
  -- Global mutation lock order: workspace lifecycle state first, then request.
  -- This matches request creation/quarantine and prevents state<->request deadlocks.
  SELECT * INTO v_state FROM public.ttl_workspace_lifecycle_states_v2 WHERE workspace_id=p_workspace_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle state missing' USING ERRCODE='P0002'; END IF;
  SELECT * INTO v_request FROM public.ttl_workspace_lifecycle_requests_v2 WHERE workspace_id=p_workspace_id AND request_id=p_request_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle request not found' USING ERRCODE='P0002'; END IF;
  IF v_request.status<>'REQUESTED' THEN RAISE EXCEPTION 'request is not awaiting assessment' USING ERRCODE='55000'; END IF;
  IF length(btrim(coalesce(p_reason_text,'')))<8 THEN RAISE EXCEPTION 'assessment reason is required' USING ERRCODE='22023'; END IF;
  IF v_request.request_type='DISPOSITION' THEN
    v_details:=jsonb_build_object(
      'disposition_execution_enabled',false,
      'retention_and_legal_hold_review','RESERVED_FOR_BATCH_3',
      'iis_investigation_and_preservation_review','RESERVED_FOR_BATCH_3',
      'billing_and_entitlement_dependency_review','RESERVED_FOR_BATCH_3',
      'resource_lineage_and_disposition_handlers','RESERVED_FOR_BATCH_3',
      'observed_state',v_state.operational_state,
      'observed_state_version',v_state.state_version,
      'expected_state_version',v_request.expected_state_version,
      'reason','Batch 2 records and assesses a request but does not approve or execute deletion.'
    );
    IF v_state.operational_state <> 'SUSPENDED' OR v_state.state_version <> v_request.expected_state_version THEN
      v_outcome:='BLOCKED';
      v_details:=v_details||jsonb_build_object('blocker','WORKSPACE_STATE_CHANGED_OR_NOT_SUSPENDED');
    ELSE
      v_outcome:='REVIEW_REQUIRED';
    END IF;
  ELSE
    v_outcome:='READY'; v_details:=jsonb_build_object('observed_state',v_state.operational_state,'observed_state_version',v_state.state_version,'expected_state_version',v_request.expected_state_version);
    IF v_state.state_version<>v_request.expected_state_version THEN v_outcome:='BLOCKED'; v_details:=v_details||jsonb_build_object('blocker','WORKSPACE_STATE_VERSION_CHANGED');
    ELSIF v_request.request_type='SUSPEND' AND v_state.operational_state<>'ACTIVE' THEN v_outcome:='BLOCKED'; v_details:=v_details||jsonb_build_object('blocker','WORKSPACE_NOT_ACTIVE');
    ELSIF v_request.request_type='RESTORE' AND v_state.operational_state<>'SUSPENDED' THEN v_outcome:='BLOCKED'; v_details:=v_details||jsonb_build_object('blocker','WORKSPACE_NOT_SUSPENDED');
    ELSIF v_request.request_type='RELEASE_QUARANTINE' THEN
      IF v_state.operational_state<>'QUARANTINED' THEN v_outcome:='BLOCKED'; v_details:=v_details||jsonb_build_object('blocker','WORKSPACE_NOT_QUARANTINED');
      ELSE
        SELECT NULLIF(e.metadata_json->>'security_alert_id','')::integer INTO v_active_alert_id
        FROM public.ttl_workspace_lifecycle_events_v2 e
        WHERE e.workspace_id=p_workspace_id AND e.to_state='QUARANTINED'
        ORDER BY e.state_version DESC LIMIT 1;
        IF v_active_alert_id IS NULL OR v_active_alert_id IS DISTINCT FROM v_request.security_alert_id THEN
          v_outcome:='BLOCKED';
          v_details:=v_details||jsonb_build_object('blocker','RELEASE_ALERT_DOES_NOT_MATCH_ACTIVE_QUARANTINE','active_quarantine_alert_id',v_active_alert_id);
        ELSE
          SELECT lower(s.status) INTO v_alert_status FROM public.integrity_alerts a JOIN public.ttl_integrity_alert_effective_v2 s ON s.id=a.id AND s.workspace_id=a.workspace_id WHERE a.id=v_request.security_alert_id AND a.workspace_id=p_workspace_id FOR SHARE OF a;
          IF v_alert_status IS NULL OR v_alert_status NOT IN ('resolved','closed') THEN
            v_outcome:='BLOCKED'; v_details:=v_details||jsonb_build_object('blocker','LINKED_SECURITY_ALERT_NOT_RESOLVED');
          ELSE
            SELECT e.from_state INTO v_quarantine_prior_state
            FROM public.ttl_workspace_lifecycle_events_v2 e
            WHERE e.workspace_id=p_workspace_id AND e.to_state='QUARANTINED'
            ORDER BY e.state_version DESC LIMIT 1;
            IF v_quarantine_prior_state IS NULL OR v_quarantine_prior_state NOT IN ('ACTIVE','SUSPENDED') THEN
              v_outcome:='BLOCKED'; v_details:=v_details||jsonb_build_object('blocker','QUARANTINE_ORIGIN_STATE_UNAVAILABLE');
            ELSE
              v_details:=v_details||jsonb_build_object('restore_to_prior_state',v_quarantine_prior_state);
            END IF;
          END IF;
        END IF;
      END IF;
    END IF;
  END IF;
  SELECT COALESCE(max(assessment_number),0)+1 INTO v_num FROM public.ttl_workspace_lifecycle_assessments_v2 WHERE workspace_id=p_workspace_id AND request_id=p_request_id;
  v_details:=v_details||jsonb_build_object('assessment_reason',btrim(p_reason_text));
  INSERT INTO public.ttl_workspace_lifecycle_assessments_v2(workspace_id,request_id,assessment_number,outcome,details_json,assessed_by_user_id)
    VALUES(p_workspace_id,p_request_id,v_num,v_outcome,v_details,v_user_id);
  UPDATE public.ttl_workspace_lifecycle_requests_v2 SET status=CASE WHEN v_outcome='READY' THEN 'ASSESSED' WHEN v_outcome='BLOCKED' THEN 'BLOCKED' ELSE 'REVIEW_REQUIRED' END,
    assessed_at=now(),updated_at=now() WHERE request_id=p_request_id;
  RETURN jsonb_build_object('request_id',p_request_id,'workspace_id',p_workspace_id,'assessment_number',v_num,'outcome',v_outcome,'details',v_details,'status',CASE WHEN v_outcome='READY' THEN 'ASSESSED' WHEN v_outcome='BLOCKED' THEN 'BLOCKED' ELSE 'REVIEW_REQUIRED' END);
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_wlc_decide_request_v2(p_workspace_id integer,p_request_id uuid,p_decision text,p_reason_text text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO 'pg_catalog','public' SET statement_timeout TO '5s' AS $function$
DECLARE
  v_user_id integer; v_scope_id integer; v_request public.ttl_workspace_lifecycle_requests_v2%ROWTYPE; v_assessment public.ttl_workspace_lifecycle_assessments_v2%ROWTYPE;
  v_approval_id uuid;
BEGIN
  v_user_id:=NULLIF(current_setting('ttl.user_id',true),'')::integer; v_scope_id:=NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
  IF v_user_id IS NULL OR v_scope_id IS DISTINCT FROM p_workspace_id THEN RAISE EXCEPTION 'workspace/user context mismatch' USING ERRCODE='42501'; END IF;
  IF NOT EXISTS(SELECT 1 FROM public.workspace_memberships m WHERE m.workspace_id=p_workspace_id AND m.user_id=v_user_id AND m.membership_status='active') THEN RAISE EXCEPTION 'active membership required' USING ERRCODE='42501'; END IF;
  IF p_decision NOT IN ('APPROVED','REJECTED') OR length(btrim(coalesce(p_reason_text,'')))<12 THEN RAISE EXCEPTION 'invalid lifecycle decision' USING ERRCODE='22023'; END IF;
  SELECT * INTO v_request FROM public.ttl_workspace_lifecycle_requests_v2 WHERE workspace_id=p_workspace_id AND request_id=p_request_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle request not found' USING ERRCODE='P0002'; END IF;
  IF v_request.requested_by_user_id=v_user_id THEN RAISE EXCEPTION 'requester cannot approve or reject own request' USING ERRCODE='42501'; END IF;
  IF v_request.request_type='DISPOSITION' THEN RAISE EXCEPTION 'disposition approval is reserved for Batch 3' USING ERRCODE='55000'; END IF;
  IF v_request.status<>'ASSESSED' THEN RAISE EXCEPTION 'request is not ready for independent decision' USING ERRCODE='55000'; END IF;
  SELECT * INTO v_assessment FROM public.ttl_workspace_lifecycle_assessments_v2 WHERE workspace_id=p_workspace_id AND request_id=p_request_id ORDER BY assessment_number DESC LIMIT 1;
  IF NOT FOUND OR v_assessment.outcome<>'READY' THEN RAISE EXCEPTION 'latest assessment is not READY' USING ERRCODE='55000'; END IF;
  INSERT INTO public.ttl_workspace_lifecycle_approvals_v2(workspace_id,request_id,approver_user_id,decision,reason_text)
    VALUES(p_workspace_id,p_request_id,v_user_id,p_decision,btrim(p_reason_text)) RETURNING approval_id INTO v_approval_id;
  UPDATE public.ttl_workspace_lifecycle_requests_v2 SET status=CASE WHEN p_decision='APPROVED' THEN 'APPROVED' ELSE 'REJECTED' END,
    approved_at=now(),updated_at=now() WHERE request_id=p_request_id;
  RETURN jsonb_build_object('approval_id',v_approval_id,'request_id',p_request_id,'workspace_id',p_workspace_id,'decision',p_decision,'status',CASE WHEN p_decision='APPROVED' THEN 'APPROVED' ELSE 'REJECTED' END,'approver_user_id',v_user_id);
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_wlc_execute_request_v2(p_workspace_id integer,p_request_id uuid,p_reason_text text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO 'pg_catalog','public' SET statement_timeout TO '5s' AS $function$
DECLARE
  v_user_id integer; v_scope_id integer; v_request public.ttl_workspace_lifecycle_requests_v2%ROWTYPE;
  v_approval public.ttl_workspace_lifecycle_approvals_v2%ROWTYPE; v_state public.ttl_workspace_lifecycle_states_v2%ROWTYPE;
  v_to_state text; v_alert_status text; v_active_alert_id integer; v_quarantine_prior_state text; v_now timestamptz; v_superseded_ids jsonb := '[]'::jsonb;
BEGIN
  v_user_id:=NULLIF(current_setting('ttl.user_id',true),'')::integer; v_scope_id:=NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
  IF v_user_id IS NULL OR v_scope_id IS DISTINCT FROM p_workspace_id THEN RAISE EXCEPTION 'workspace/user context mismatch' USING ERRCODE='42501'; END IF;
  IF NOT EXISTS(SELECT 1 FROM public.workspace_memberships m WHERE m.workspace_id=p_workspace_id AND m.user_id=v_user_id AND m.membership_status='active') THEN RAISE EXCEPTION 'active membership required' USING ERRCODE='42501'; END IF;
  -- Global mutation lock order: workspace lifecycle state first, then request.
  -- Quarantine uses the same order while superseding pending requests.
  SELECT * INTO v_state FROM public.ttl_workspace_lifecycle_states_v2 WHERE workspace_id=p_workspace_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle state missing' USING ERRCODE='P0002'; END IF;
  SELECT * INTO v_request FROM public.ttl_workspace_lifecycle_requests_v2 WHERE workspace_id=p_workspace_id AND request_id=p_request_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle request not found' USING ERRCODE='P0002'; END IF;
  IF v_request.status<>'APPROVED' THEN RAISE EXCEPTION 'request is not approved for execution' USING ERRCODE='55000'; END IF;
  IF length(btrim(coalesce(p_reason_text,'')))<12 THEN RAISE EXCEPTION 'execution reason is required' USING ERRCODE='22023'; END IF;
  IF v_request.request_type NOT IN ('SUSPEND','RESTORE','RELEASE_QUARANTINE') THEN RAISE EXCEPTION 'this request type is not executable in Batch 2' USING ERRCODE='55000'; END IF;
  IF v_user_id=v_request.requested_by_user_id THEN RAISE EXCEPTION 'requester cannot execute own request' USING ERRCODE='42501'; END IF;
  SELECT * INTO v_approval FROM public.ttl_workspace_lifecycle_approvals_v2 WHERE workspace_id=p_workspace_id AND request_id=p_request_id;
  IF NOT FOUND OR v_approval.decision<>'APPROVED' OR v_approval.approver_user_id=v_user_id THEN RAISE EXCEPTION 'independent approval is required and executor must differ from approver' USING ERRCODE='42501'; END IF;
  IF v_state.state_version<>v_request.expected_state_version THEN RAISE EXCEPTION 'workspace state changed after request' USING ERRCODE='40001'; END IF;
  IF v_request.request_type='SUSPEND' AND v_state.operational_state='ACTIVE' THEN v_to_state:='SUSPENDED';
  ELSIF v_request.request_type='RESTORE' AND v_state.operational_state='SUSPENDED' THEN v_to_state:='ACTIVE';
  ELSIF v_request.request_type='RELEASE_QUARANTINE' AND v_state.operational_state='QUARANTINED' THEN
    SELECT NULLIF(e.metadata_json->>'security_alert_id','')::integer INTO v_active_alert_id
      FROM public.ttl_workspace_lifecycle_events_v2 e
      WHERE e.workspace_id=p_workspace_id AND e.to_state='QUARANTINED'
      ORDER BY e.state_version DESC LIMIT 1;
    IF v_active_alert_id IS NULL OR v_active_alert_id IS DISTINCT FROM v_request.security_alert_id THEN
      RAISE EXCEPTION 'quarantine release alert does not match the active quarantine' USING ERRCODE='55000';
    END IF;
    SELECT lower(s.status) INTO v_alert_status FROM public.integrity_alerts a JOIN public.ttl_integrity_alert_effective_v2 s ON s.id=a.id AND s.workspace_id=a.workspace_id WHERE a.id=v_request.security_alert_id AND a.workspace_id=p_workspace_id FOR SHARE OF a;
    IF v_alert_status IS NULL OR v_alert_status NOT IN ('resolved','closed') THEN RAISE EXCEPTION 'quarantine release requires resolved linked alert' USING ERRCODE='55000'; END IF;
    SELECT e.from_state INTO v_quarantine_prior_state
      FROM public.ttl_workspace_lifecycle_events_v2 e
      WHERE e.workspace_id=p_workspace_id AND e.to_state='QUARANTINED'
      ORDER BY e.state_version DESC LIMIT 1;
    IF v_quarantine_prior_state IS NULL OR v_quarantine_prior_state NOT IN ('ACTIVE','SUSPENDED') THEN RAISE EXCEPTION 'quarantine origin state is unavailable; manual lifecycle review required' USING ERRCODE='55000'; END IF;
    -- Release containment to the state that existed before quarantine. A
    -- previously suspended workspace must not become ACTIVE by releasing an alert.
    v_to_state:=v_quarantine_prior_state;
  ELSE RAISE EXCEPTION 'transition is invalid for current workspace state' USING ERRCODE='22023'; END IF;
  IF v_request.request_type='RESTORE' THEN
    SELECT COALESCE(jsonb_agg(r.request_id ORDER BY r.created_at), '[]'::jsonb) INTO v_superseded_ids
      FROM public.ttl_workspace_lifecycle_requests_v2 r
      WHERE r.workspace_id=p_workspace_id AND r.request_type='DISPOSITION' AND r.status='REVIEW_REQUIRED';
    INSERT INTO public.ttl_workspace_lifecycle_assessments_v2(
      workspace_id,request_id,assessment_number,outcome,details_json,assessed_by_user_id
    )
    SELECT r.workspace_id,r.request_id,
      COALESCE((SELECT max(a.assessment_number)+1 FROM public.ttl_workspace_lifecycle_assessments_v2 a
                WHERE a.workspace_id=r.workspace_id AND a.request_id=r.request_id),1),
      'BLOCKED',jsonb_build_object('blocker','WORKSPACE_RESTORED_BEFORE_DISPOSITION','restored_by_request_id',p_request_id),v_user_id
    FROM public.ttl_workspace_lifecycle_requests_v2 r
    WHERE r.workspace_id=p_workspace_id AND r.request_type='DISPOSITION' AND r.status='REVIEW_REQUIRED';
    UPDATE public.ttl_workspace_lifecycle_requests_v2 SET status='BLOCKED',updated_at=now()
      WHERE workspace_id=p_workspace_id AND request_type='DISPOSITION' AND status='REVIEW_REQUIRED';
  END IF;
  v_now:=now();
  UPDATE public.ttl_workspace_lifecycle_states_v2 SET operational_state=v_to_state,state_version=state_version+1,
    last_reason_code=v_request.reason_code,last_reason_text=btrim(p_reason_text),last_actor_user_id=v_user_id,updated_at=v_now
    WHERE workspace_id=p_workspace_id;
  INSERT INTO public.ttl_workspace_lifecycle_events_v2(workspace_id,state_version,event_type,from_state,to_state,actor_kind,actor_user_id,reason_code,reason_text,metadata_json)
    VALUES(p_workspace_id,v_state.state_version+1,'STATE_TRANSITIONED',v_state.operational_state,v_to_state,'USER',v_user_id,
      v_request.reason_code,btrim(p_reason_text),jsonb_build_object('request_id',p_request_id,'request_type',v_request.request_type,'approved_by_user_id',v_approval.approver_user_id,'executor_user_id',v_user_id,'superseded_disposition_request_ids',v_superseded_ids));
  UPDATE public.ttl_workspace_lifecycle_requests_v2 SET status='EXECUTED',executed_at=v_now,updated_at=v_now WHERE request_id=p_request_id;
  RETURN jsonb_build_object('request_id',p_request_id,'workspace_id',p_workspace_id,'request_type',v_request.request_type,'status','EXECUTED',
    'from_state',v_state.operational_state,'to_state',v_to_state,'old_state_version',v_state.state_version,'new_state_version',v_state.state_version+1,
    'quarantine_prior_state',CASE WHEN v_request.request_type='RELEASE_QUARANTINE' THEN v_quarantine_prior_state ELSE NULL END,
    'approved_by_user_id',v_approval.approver_user_id,'executed_by_user_id',v_user_id);
END;
$function$;

-- Lock function ownership and EXECUTE permissions to the runtime service role.
ALTER FUNCTION public.ttl_wlc_guard_request_mutation_v2() OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_wlc_append_only_v2() OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_wlc_create_request_v2(integer,text,integer,text,text,uuid,integer) OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_wlc_assess_request_v2(integer,uuid,text) OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_wlc_decide_request_v2(integer,uuid,text,text) OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_wlc_execute_request_v2(integer,uuid,text) OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_wlc_guard_request_mutation_v2() FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_wlc_append_only_v2() FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_wlc_create_request_v2(integer,text,integer,text,text,uuid,integer) FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_wlc_assess_request_v2(integer,uuid,text) FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_wlc_decide_request_v2(integer,uuid,text,text) FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_wlc_execute_request_v2(integer,uuid,text) FROM PUBLIC,ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_wlc_create_request_v2(integer,text,integer,text,text,uuid,integer) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_wlc_assess_request_v2(integer,uuid,text) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_wlc_decide_request_v2(integer,uuid,text,text) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_wlc_execute_request_v2(integer,uuid,text) TO ttl_app_runtime;

COMMENT ON TABLE public.ttl_workspace_lifecycle_requests_v2 IS 'Workspace lifecycle operation requests. Mutations are executed only through controlled SECURITY DEFINER functions; no workspace-root deletion is provided.';
COMMENT ON TABLE public.ttl_workspace_lifecycle_assessments_v2 IS 'Append-only lifecycle readiness assessments. Disposition outcomes remain REVIEW_REQUIRED until WLC Batch 3.';
COMMENT ON TABLE public.ttl_workspace_lifecycle_approvals_v2 IS 'Append-only independent lifecycle decisions. Requesters cannot approve their own requests.';

COMMIT;
