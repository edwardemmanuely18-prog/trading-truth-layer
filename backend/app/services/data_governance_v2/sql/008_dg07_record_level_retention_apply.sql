-- DG-07 record-level retention evaluation history and current projection.
-- Additive only: no source records, policy versions, policy ledgers or existing DG tables are changed.
BEGIN;

DO $dg07_guard$
DECLARE
  v_runtime_role oid;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'DG-07 requires neondb / neondb_owner';
  END IF;
  SELECT oid INTO v_runtime_role FROM pg_roles WHERE rolname='ttl_app_runtime';
  IF v_runtime_role IS NULL THEN
    RAISE EXCEPTION 'DG-07 stopped: ttl_app_runtime role is missing';
  END IF;
  IF to_regclass('public.ttl_dg_retention_evaluations_v2') IS NOT NULL
     OR to_regclass('public.ttl_dg_retention_current_v2') IS NOT NULL THEN
    RAISE EXCEPTION 'DG-07 stopped: one or more DG-07 target relations already exist; reconcile before applying';
  END IF;
  IF to_regclass('public.ttl_dg_record_catalogue_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_versions_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_current_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_activation_events_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_submissions_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_decisions_v2') IS NULL THEN
    RAISE EXCEPTION 'DG-07 stopped: DG-03/DG-05 authority foundation is incomplete';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_class c
    WHERE c.oid IN (
      'public.ttl_dg_record_catalogue_v2'::regclass,
      'public.ttl_dg_retention_policy_versions_v2'::regclass,
      'public.ttl_dg_retention_policy_current_v2'::regclass,
      'public.ttl_dg_retention_policy_activation_events_v2'::regclass,
      'public.ttl_dg_retention_policy_submissions_v2'::regclass,
      'public.ttl_dg_retention_policy_decisions_v2'::regclass
    ) AND NOT c.relrowsecurity
  ) THEN
    RAISE EXCEPTION 'DG-07 stopped: an existing authority relation has RLS disabled';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_dg_retention_policy_versions_v2'::regclass
      AND conname='ck_ttl_dg_retention_status'
      AND pg_get_expr(conbin,conrelid) = '((status)::text = ''DRAFT''::text)'
      AND convalidated
  ) THEN
    RAISE EXCEPTION 'DG-07 stopped: immutable DRAFT-only policy-version constraint is missing';
  END IF;
  IF has_schema_privilege('ttl_app_runtime','public','CREATE') THEN
    RAISE EXCEPTION 'DG-07 stopped: runtime role unexpectedly has CREATE on public';
  END IF;
  IF pg_has_role('ttl_app_runtime','neondb_owner','MEMBER') THEN
    RAISE EXCEPTION 'DG-07 stopped: runtime role unexpectedly inherits database-owner privileges';
  END IF;
END;
$dg07_guard$;

CREATE TABLE public.ttl_dg_retention_evaluations_v2 (
  evaluation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id integer NOT NULL,
  record_type_code character varying(64) NOT NULL,
  source_relation character varying(128) NOT NULL,
  source_record_key character varying(512) NOT NULL,
  policy_id uuid NOT NULL,
  policy_version_id uuid NOT NULL,
  version_number integer NOT NULL,
  activation_event_id uuid NOT NULL,
  activated_by_user_id integer NOT NULL,
  retention_mode character varying(32) NOT NULL,
  retention_period_days integer NULL,
  retention_start_event character varying(32) NOT NULL,
  record_status character varying(40) NOT NULL,
  retention_start_at timestamp with time zone NULL,
  expires_at timestamp with time zone NULL,
  source_event_reference character varying(512) NULL,
  source_event_hash character(64) NULL,
  source_fingerprint character(64) NOT NULL,
  evaluation_sha256 character(64) NOT NULL,
  reason_code character varying(64) NOT NULL,
  reason_detail character varying(1000) NOT NULL,
  engine_version character varying(32) NOT NULL DEFAULT 'DG07-1.0.0',
  evaluated_by_user_id integer NOT NULL,
  evaluated_at timestamp with time zone NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT uq_ttl_dg_retention_evaluation_hash_v2
    UNIQUE (workspace_id, record_type_code, source_relation, source_record_key, evaluation_sha256),
  CONSTRAINT uq_ttl_dg_retention_evaluation_identity_v2
    UNIQUE (workspace_id, record_type_code, source_relation, source_record_key, evaluation_id),
  CONSTRAINT ck_ttl_dg_retention_evaluation_mode_v2
    CHECK (
      (retention_mode = 'FIXED_PERIOD' AND retention_period_days BETWEEN 1 AND 36500)
      OR (retention_mode IN ('INDEFINITE','REVIEW_REQUIRED') AND retention_period_days IS NULL)
    ),
  CONSTRAINT ck_ttl_dg_retention_evaluation_status_v2
    CHECK (record_status IN (
      'RETENTION_ACTIVE','EXPIRY_REACHED','RETAINED_INDEFINITE','REVIEW_REQUIRED',
      'AWAITING_START_EVENT','INVALID_SOURCE_EVENT'
    )),
  CONSTRAINT ck_ttl_dg_retention_evaluation_start_event_v2
    CHECK (retention_start_event IN ('RECORD_CREATED','RECORD_FINALIZED','RELATIONSHIP_CLOSED','CASE_CLOSED','RECEIVED')),
  CONSTRAINT ck_ttl_dg_retention_evaluation_timing_v2
    CHECK (
      (record_status IN ('AWAITING_START_EVENT','INVALID_SOURCE_EVENT') AND expires_at IS NULL)
      OR (
        retention_start_at IS NOT NULL
        AND (
          (retention_mode = 'FIXED_PERIOD'
           AND record_status IN ('RETENTION_ACTIVE','EXPIRY_REACHED')
           AND expires_at = retention_start_at + (retention_period_days * INTERVAL '24 hours'))
          OR
          (retention_mode IN ('INDEFINITE','REVIEW_REQUIRED')
           AND record_status IN ('RETAINED_INDEFINITE','REVIEW_REQUIRED')
           AND expires_at IS NULL)
        )
      )
    ),
  CONSTRAINT ck_ttl_dg_retention_evaluation_hashes_v2
    CHECK (source_fingerprint ~ '^[0-9a-f]{64}$' AND evaluation_sha256 ~ '^[0-9a-f]{64}$'
           AND (source_event_hash IS NULL OR source_event_hash ~ '^[0-9a-f]{64}$')),
  CONSTRAINT ck_ttl_dg_retention_evaluation_identity_v2
    CHECK (workspace_id > 0 AND char_length(btrim(source_relation)) > 0
           AND char_length(btrim(source_record_key)) > 0 AND version_number > 0),
  CONSTRAINT fk_ttl_dg_retention_evaluation_workspace_v2
    FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_retention_evaluation_policy_version_v2
    FOREIGN KEY (workspace_id, policy_id, version_number, policy_version_id)
    REFERENCES public.ttl_dg_retention_policy_versions_v2(workspace_id, policy_id, version_number, policy_version_id)
    ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_retention_evaluation_activation_v2
    FOREIGN KEY (workspace_id, record_type_code, policy_id, activation_event_id, policy_version_id, version_number, activated_by_user_id)
    REFERENCES public.ttl_dg_retention_policy_activation_events_v2(
      workspace_id, record_type_code, policy_id, activation_event_id, policy_version_id, version_number, activated_by_user_id
    ) ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_retention_evaluation_actor_v2
    FOREIGN KEY (evaluated_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT
);

CREATE INDEX ix_ttl_dg_retention_evaluation_workspace_time_v2
  ON public.ttl_dg_retention_evaluations_v2(workspace_id, evaluated_at DESC);
CREATE INDEX ix_ttl_dg_retention_evaluation_status_v2
  ON public.ttl_dg_retention_evaluations_v2(workspace_id, record_type_code, record_status, evaluated_at DESC);
CREATE INDEX ix_ttl_dg_retention_evaluation_expiry_v2
  ON public.ttl_dg_retention_evaluations_v2(workspace_id, expires_at)
  WHERE expires_at IS NOT NULL;

CREATE TABLE public.ttl_dg_retention_current_v2 (
  workspace_id integer NOT NULL,
  record_type_code character varying(64) NOT NULL,
  source_relation character varying(128) NOT NULL,
  source_record_key character varying(512) NOT NULL,
  evaluation_id uuid NOT NULL,
  policy_id uuid NOT NULL,
  policy_version_id uuid NOT NULL,
  version_number integer NOT NULL,
  activation_event_id uuid NOT NULL,
  activated_by_user_id integer NOT NULL,
  retention_mode character varying(32) NOT NULL,
  retention_period_days integer NULL,
  retention_start_event character varying(32) NOT NULL,
  record_status character varying(40) NOT NULL,
  retention_start_at timestamp with time zone NULL,
  expires_at timestamp with time zone NULL,
  source_event_reference character varying(512) NULL,
  source_event_hash character(64) NULL,
  source_fingerprint character(64) NOT NULL,
  evaluation_sha256 character(64) NOT NULL,
  reason_code character varying(64) NOT NULL,
  reason_detail character varying(1000) NOT NULL,
  engine_version character varying(32) NOT NULL,
  evaluated_by_user_id integer NOT NULL,
  evaluated_at timestamp with time zone NOT NULL,
  updated_at timestamp with time zone NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT pk_ttl_dg_retention_current_v2
    PRIMARY KEY (workspace_id, record_type_code, source_relation, source_record_key),
  CONSTRAINT fk_ttl_dg_retention_current_workspace_v2
    FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_retention_current_evaluation_v2
    FOREIGN KEY (workspace_id, record_type_code, source_relation, source_record_key, evaluation_id)
    REFERENCES public.ttl_dg_retention_evaluations_v2(
      workspace_id, record_type_code, source_relation, source_record_key, evaluation_id
    ) ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_retention_current_activation_v2
    FOREIGN KEY (workspace_id, record_type_code, policy_id, activation_event_id, policy_version_id, version_number, activated_by_user_id)
    REFERENCES public.ttl_dg_retention_policy_activation_events_v2(
      workspace_id, record_type_code, policy_id, activation_event_id, policy_version_id, version_number, activated_by_user_id
    ) ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_retention_current_actor_v2
    FOREIGN KEY (evaluated_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT
);

CREATE INDEX ix_ttl_dg_retention_current_status_v2
  ON public.ttl_dg_retention_current_v2(workspace_id, record_type_code, record_status);
CREATE INDEX ix_ttl_dg_retention_current_expiry_v2
  ON public.ttl_dg_retention_current_v2(workspace_id, expires_at)
  WHERE expires_at IS NOT NULL;

CREATE OR REPLACE FUNCTION public.ttl_dg_reject_retention_evaluation_history_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $function$
BEGIN
  RAISE EXCEPTION 'DG-07 retention evaluation history is immutable; append a new evaluation instead.';
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_retention_current_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $function$
BEGIN
  IF NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')::integer
     OR NEW.evaluated_by_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id', true), '')::integer THEN
    RAISE EXCEPTION 'DG-07 current projection actor/workspace context mismatch' USING ERRCODE='42501';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.ttl_dg_retention_evaluations_v2 e
    WHERE e.workspace_id=NEW.workspace_id
      AND e.record_type_code=NEW.record_type_code
      AND e.source_relation=NEW.source_relation
      AND e.source_record_key=NEW.source_record_key
      AND e.evaluation_id=NEW.evaluation_id
      AND e.policy_id=NEW.policy_id
      AND e.policy_version_id=NEW.policy_version_id
      AND e.version_number=NEW.version_number
      AND e.activation_event_id=NEW.activation_event_id
      AND e.evaluation_sha256=NEW.evaluation_sha256
      AND e.activated_by_user_id=NEW.activated_by_user_id
      AND e.retention_mode=NEW.retention_mode
      AND e.retention_period_days IS NOT DISTINCT FROM NEW.retention_period_days
      AND e.retention_start_event=NEW.retention_start_event
      AND e.record_status=NEW.record_status
      AND e.retention_start_at IS NOT DISTINCT FROM NEW.retention_start_at
      AND e.expires_at IS NOT DISTINCT FROM NEW.expires_at
      AND e.source_event_reference IS NOT DISTINCT FROM NEW.source_event_reference
      AND e.source_event_hash IS NOT DISTINCT FROM NEW.source_event_hash
      AND e.source_fingerprint=NEW.source_fingerprint
      AND e.reason_code=NEW.reason_code
      AND e.reason_detail=NEW.reason_detail
      AND e.engine_version=NEW.engine_version
      AND e.evaluated_by_user_id=NEW.evaluated_by_user_id
      AND e.evaluated_at=NEW.evaluated_at
  ) THEN
    RAISE EXCEPTION 'DG-07 current projection must reference its immutable evaluation row';
  END IF;
  RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_dg_retention_evaluation_immutable_v2
  BEFORE UPDATE OR DELETE ON public.ttl_dg_retention_evaluations_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_reject_retention_evaluation_history_mutation_v2();
CREATE TRIGGER trg_ttl_dg_retention_evaluation_no_truncate_v2
  BEFORE TRUNCATE ON public.ttl_dg_retention_evaluations_v2
  FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_dg_reject_retention_evaluation_history_mutation_v2();
CREATE TRIGGER trg_ttl_dg_retention_current_guard_v2
  BEFORE INSERT OR UPDATE ON public.ttl_dg_retention_current_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_retention_current_v2();

ALTER TABLE public.ttl_dg_retention_evaluations_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_retention_current_v2 ENABLE ROW LEVEL SECURITY;

CREATE POLICY ttl_dg_retention_evaluation_workspace_select_v2
  ON public.ttl_dg_retention_evaluations_v2 FOR SELECT TO ttl_app_runtime
  USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_dg_retention_evaluation_workspace_insert_v2
  ON public.ttl_dg_retention_evaluations_v2 FOR INSERT TO ttl_app_runtime
  WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND evaluated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
  );
CREATE POLICY ttl_dg_retention_current_workspace_select_v2
  ON public.ttl_dg_retention_current_v2 FOR SELECT TO ttl_app_runtime
  USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_dg_retention_current_workspace_insert_v2
  ON public.ttl_dg_retention_current_v2 FOR INSERT TO ttl_app_runtime
  WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND evaluated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
  );
CREATE POLICY ttl_dg_retention_current_workspace_update_v2
  ON public.ttl_dg_retention_current_v2 FOR UPDATE TO ttl_app_runtime
  USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
  WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND evaluated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
  );

REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_retention_evaluations_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_retention_current_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_dg_reject_retention_evaluation_history_mutation_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_retention_current_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_dg_reject_retention_evaluation_history_mutation_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_retention_current_v2() TO ttl_app_runtime;

GRANT SELECT ON TABLE public.ttl_dg_retention_evaluations_v2 TO ttl_app_runtime;
GRANT INSERT (
  workspace_id, record_type_code, source_relation, source_record_key,
  policy_id, policy_version_id, version_number, activation_event_id, activated_by_user_id,
  retention_mode, retention_period_days, retention_start_event, record_status,
  retention_start_at, expires_at, source_event_reference, source_event_hash,
  source_fingerprint, evaluation_sha256, reason_code, reason_detail, engine_version, evaluated_by_user_id, evaluated_at
) ON TABLE public.ttl_dg_retention_evaluations_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_dg_retention_current_v2 TO ttl_app_runtime;
GRANT INSERT (
  workspace_id, record_type_code, source_relation, source_record_key, evaluation_id,
  policy_id, policy_version_id, version_number, activation_event_id, activated_by_user_id,
  retention_mode, retention_period_days, retention_start_event, record_status,
  retention_start_at, expires_at, source_event_reference, source_event_hash,
  source_fingerprint, evaluation_sha256, reason_code, reason_detail, engine_version,
  evaluated_by_user_id, evaluated_at
) ON TABLE public.ttl_dg_retention_current_v2 TO ttl_app_runtime;
GRANT UPDATE (
  evaluation_id, policy_id, policy_version_id, version_number, activation_event_id, activated_by_user_id,
  retention_mode, retention_period_days, retention_start_event, record_status,
  retention_start_at, expires_at, source_event_reference, source_event_hash,
  source_fingerprint, evaluation_sha256, reason_code, reason_detail, engine_version,
  evaluated_by_user_id, evaluated_at, updated_at
) ON TABLE public.ttl_dg_retention_current_v2 TO ttl_app_runtime;

COMMENT ON TABLE public.ttl_dg_retention_evaluations_v2 IS
  'DG-07 immutable, workspace-scoped record-level retention evaluation history. Each row references the exact active DG-05 policy version and activation authority. No source data, archive, hold or disposition action is executed.';
COMMENT ON TABLE public.ttl_dg_retention_current_v2 IS
  'DG-07 current workspace-scoped retention evaluation projection. It points to an immutable evaluation row and never performs archival or disposition.';

COMMIT;
