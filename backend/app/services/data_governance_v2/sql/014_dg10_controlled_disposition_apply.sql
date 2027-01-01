-- DG-10 Controlled Disposition.
-- Adds a request/decision/execution ledger for exact DG-09 archives.
-- Source deletion is possible only through a registered, code-backed,
-- relation-specific adapter. No adapters are enabled by this migration.
BEGIN;

DO $dg10_preflight$
DECLARE v_runtime_role oid;
BEGIN
  IF current_database()<>'neondb' OR current_user<>'neondb_owner' THEN
    RAISE EXCEPTION 'DG-10 requires neondb / neondb_owner';
  END IF;
  SELECT oid INTO v_runtime_role FROM pg_roles WHERE rolname='ttl_app_runtime';
  IF v_runtime_role IS NULL THEN RAISE EXCEPTION 'DG-10 stopped: ttl_app_runtime is missing'; END IF;
  IF to_regclass('public.ttl_dg_archives_v2') IS NULL
     OR to_regclass('public.ttl_dg_archive_events_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_current_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_evaluations_v2') IS NULL
     OR to_regclass('public.ttl_dg_legal_holds_v2') IS NULL THEN
    RAISE EXCEPTION 'DG-10 stopped: DG-07, DG-08 and DG-09 are required';
  END IF;
  IF EXISTS (
    SELECT 1 FROM unnest(ARRAY[
      'ttl_dg_disposition_adapters_v2','ttl_dg_dispositions_v2','ttl_dg_disposition_events_v2'
    ]) n(name) WHERE to_regclass('public.'||n.name) IS NOT NULL
  ) THEN
    RAISE EXCEPTION 'DG-10 stopped: target relation already exists; reconcile before applying';
  END IF;
  IF has_schema_privilege('ttl_app_runtime','public','CREATE')
     OR pg_has_role('ttl_app_runtime','neondb_owner','MEMBER') THEN
    RAISE EXCEPTION 'DG-10 stopped: runtime role has unsafe schema/owner privileges';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_class c
    WHERE c.oid IN (
      'public.ttl_dg_archives_v2'::regclass,
      'public.ttl_dg_archive_events_v2'::regclass,
      'public.ttl_dg_legal_holds_v2'::regclass,
      'public.ttl_dg_retention_current_v2'::regclass,
      'public.ttl_dg_retention_evaluations_v2'::regclass
    ) AND (NOT c.relrowsecurity OR NOT c.relforcerowsecurity)
  ) THEN
    RAISE EXCEPTION 'DG-10 stopped: upstream governance authorities must retain forced RLS';
  END IF;
END;
$dg10_preflight$;

-- Owner-managed allowlist: runtime may read but never register or change a
-- source-deletion adapter. Empty by design until a relation-specific adapter
-- has separately passed code, data-contract and operational acceptance.
CREATE TABLE public.ttl_dg_disposition_adapters_v2 (
  adapter_key varchar(96) PRIMARY KEY,
  record_type_code varchar(64) NOT NULL,
  source_relation varchar(128) NOT NULL,
  adapter_version varchar(32) NOT NULL,
  contract_sha256 char(64) NOT NULL,
  status varchar(16) NOT NULL DEFAULT 'ACTIVE',
  approved_change_reference varchar(256) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  retired_at timestamptz,
  CONSTRAINT uq_ttl_dg_disposition_adapter_contract_v2
    UNIQUE(adapter_key,record_type_code,source_relation,adapter_version,contract_sha256),
  CONSTRAINT ck_ttl_dg_disposition_adapter_hash_v2
    CHECK(contract_sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_ttl_dg_disposition_adapter_status_v2
    CHECK((status='ACTIVE' AND retired_at IS NULL) OR (status='RETIRED' AND retired_at IS NOT NULL)),
  CONSTRAINT ck_ttl_dg_disposition_adapter_text_v2
    CHECK(length(btrim(adapter_key)) BETWEEN 3 AND 96
      AND length(btrim(record_type_code)) BETWEEN 3 AND 64
      AND length(btrim(source_relation)) BETWEEN 1 AND 128
      AND length(btrim(adapter_version)) BETWEEN 1 AND 32
      AND length(btrim(approved_change_reference)) BETWEEN 3 AND 256)
);

CREATE TABLE public.ttl_dg_dispositions_v2 (
  disposition_id uuid PRIMARY KEY,
  workspace_id integer NOT NULL,
  archive_id uuid NOT NULL,
  record_type_code varchar(64) NOT NULL,
  source_relation varchar(128) NOT NULL,
  source_record_key_sha256 char(64) NOT NULL,
  evaluation_id uuid NOT NULL,
  evaluation_sha256 char(64) NOT NULL,
  archive_manifest_artifact_id uuid NOT NULL,
  archive_manifest_artifact_version integer NOT NULL,
  archive_manifest_sha256 char(64) NOT NULL,
  adapter_key varchar(96),
  adapter_version varchar(32),
  adapter_contract_sha256 char(64),
  idempotency_key_sha256 char(64) NOT NULL,
  eligibility_snapshot_json jsonb NOT NULL,
  eligibility_snapshot_sha256 char(64) NOT NULL,
  request_reason_sha256 char(64) NOT NULL,
  legal_basis_type varchar(32) NOT NULL,
  legal_basis_reference_sha256 char(64) NOT NULL,
  status varchar(32) NOT NULL DEFAULT 'PENDING_APPROVAL',
  requested_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  decided_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
  decision_value varchar(16),
  decision_reason_sha256 char(64),
  decided_at timestamptz,
  approval_expires_at timestamptz NOT NULL,
  executed_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
  execution_receipt_sha256 char(64),
  affected_rows integer,
  executed_at timestamptz,
  updated_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  version integer NOT NULL DEFAULT 1,
  CONSTRAINT uq_ttl_dg_disposition_idempotency_v2 UNIQUE(workspace_id,idempotency_key_sha256),
  CONSTRAINT uq_ttl_dg_disposition_scope_id_v2 UNIQUE(workspace_id,disposition_id),
  CONSTRAINT fk_ttl_dg_disposition_archive_v2
    FOREIGN KEY(workspace_id,archive_id)
    REFERENCES public.ttl_dg_archives_v2(workspace_id,archive_id) ON DELETE RESTRICT,
  CONSTRAINT ck_ttl_dg_disposition_hashes_v2 CHECK(
    source_record_key_sha256 ~ '^[0-9a-f]{64}$'
    AND evaluation_sha256 ~ '^[0-9a-f]{64}$'
    AND archive_manifest_sha256 ~ '^[0-9a-f]{64}$'
    AND ((adapter_key IS NULL AND adapter_version IS NULL AND adapter_contract_sha256 IS NULL)
      OR (adapter_key IS NOT NULL AND adapter_version IS NOT NULL
        AND adapter_contract_sha256 ~ '^[0-9a-f]{64} ~ '^[0-9a-f]{64}$'
    AND eligibility_snapshot_sha256 ~ '^[0-9a-f]{64}$'
    AND request_reason_sha256 ~ '^[0-9a-f]{64}$'
    AND legal_basis_reference_sha256 ~ '^[0-9a-f]{64}$'
    AND (decision_reason_sha256 IS NULL OR decision_reason_sha256 ~ '^[0-9a-f]{64}$')
    AND (execution_receipt_sha256 IS NULL OR execution_receipt_sha256 ~ '^[0-9a-f]{64}$')
  ),
  CONSTRAINT ck_ttl_dg_disposition_status_v2 CHECK(
    status IN ('PENDING_APPROVAL','APPROVED','REJECTED','EXECUTION_BLOCKED',
      'REVALIDATION_REQUIRED','EXECUTED','CANCELLED')
  ),
  CONSTRAINT ck_ttl_dg_disposition_decision_v2 CHECK(
    (status='PENDING_APPROVAL' AND decided_by_user_id IS NULL AND decision_value IS NULL AND decided_at IS NULL)
    OR
    (status IN ('APPROVED','EXECUTION_BLOCKED','REVALIDATION_REQUIRED','EXECUTED')
      AND decided_by_user_id IS NOT NULL AND decision_value='APPROVE' AND decided_at IS NOT NULL)
    OR
    (status='REJECTED' AND decided_by_user_id IS NOT NULL AND decision_value='REJECT' AND decided_at IS NOT NULL)
    OR
    (status='CANCELLED' AND (
      (decided_by_user_id IS NULL AND decision_value IS NULL AND decided_at IS NULL)
      OR (decided_by_user_id IS NOT NULL AND decision_value IN ('APPROVE','REJECT') AND decided_at IS NOT NULL)
    ))
  ),
  CONSTRAINT ck_ttl_dg_disposition_execution_v2 CHECK(
    (status='EXECUTED' AND executed_by_user_id IS NOT NULL
      AND execution_receipt_sha256 IS NOT NULL AND affected_rows=1 AND executed_at IS NOT NULL)
    OR
    (status<>'EXECUTED' AND executed_by_user_id IS NULL
      AND execution_receipt_sha256 IS NULL AND affected_rows IS NULL AND executed_at IS NULL)
  ),
  CONSTRAINT ck_ttl_dg_disposition_actors_v2 CHECK(
    requested_by_user_id<>COALESCE(decided_by_user_id,-1)
    AND (executed_by_user_id IS NULL OR executed_by_user_id NOT IN(requested_by_user_id,decided_by_user_id))
  ),
  CONSTRAINT ck_ttl_dg_disposition_expiry_v2 CHECK(approval_expires_at>created_at),
  CONSTRAINT ck_ttl_dg_disposition_snapshot_v2 CHECK(jsonb_typeof(eligibility_snapshot_json)='object'),
  CONSTRAINT ck_ttl_dg_disposition_version_v2 CHECK(version>=1),
  CONSTRAINT ck_ttl_dg_disposition_basis_v2 CHECK(
    legal_basis_type IN ('LAW','REGULATION','COURT_ORDER','CONTRACT','INSTITUTIONAL_POLICY','OTHER')
  )
);

CREATE UNIQUE INDEX uq_ttl_dg_dispositions_active_archive_v2
  ON public.ttl_dg_dispositions_v2(workspace_id,archive_id)
  WHERE status IN ('PENDING_APPROVAL','APPROVED');
CREATE INDEX ix_ttl_dg_dispositions_workspace_status_v2
  ON public.ttl_dg_dispositions_v2(workspace_id,status,created_at DESC);
CREATE INDEX ix_ttl_dg_dispositions_archive_v2
  ON public.ttl_dg_dispositions_v2(workspace_id,archive_id,created_at DESC);

CREATE TABLE public.ttl_dg_disposition_events_v2 (
  event_id uuid PRIMARY KEY,
  workspace_id integer NOT NULL,
  disposition_id uuid NOT NULL,
  sequence_number integer NOT NULL,
  event_type varchar(40) NOT NULL,
  actor_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  event_payload jsonb NOT NULL,
  previous_event_sha256 char(64),
  event_sha256 char(64) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT uq_ttl_dg_disposition_event_sequence_v2 UNIQUE(disposition_id,sequence_number),
  CONSTRAINT fk_ttl_dg_disposition_event_scope_v2
    FOREIGN KEY(workspace_id,disposition_id)
    REFERENCES public.ttl_dg_dispositions_v2(workspace_id,disposition_id) ON DELETE RESTRICT,
  CONSTRAINT ck_ttl_dg_disposition_event_type_v2 CHECK(
    event_type IN ('REQUESTED','APPROVED','REJECTED','EXECUTION_BLOCKED',
      'REVALIDATION_REQUIRED','EXECUTED','CANCELLED')
  ),
  CONSTRAINT ck_ttl_dg_disposition_event_payload_v2 CHECK(jsonb_typeof(event_payload)='object'),
  CONSTRAINT ck_ttl_dg_disposition_event_hash_v2 CHECK(
    event_sha256 ~ '^[0-9a-f]{64}$'
    AND (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$')
  )
);
CREATE INDEX ix_ttl_dg_disposition_events_workspace_v2
  ON public.ttl_dg_disposition_events_v2(workspace_id,disposition_id,sequence_number);

CREATE OR REPLACE FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public AS $function$
BEGIN
  RAISE EXCEPTION 'DG-10 disposition events are immutable; UPDATE, DELETE and TRUNCATE are prohibited'
    USING ERRCODE='42501';
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_disposition_insert_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public AS $function$
DECLARE v_actor integer; v_archive record;
BEGIN
  v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  IF v_actor IS NULL OR NEW.requested_by_user_id<>v_actor
     OR NEW.updated_by_user_id<>v_actor
     OR NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer THEN
    RAISE EXCEPTION 'DG-10 disposition request actor/workspace mismatch' USING ERRCODE='42501';
  END IF;
  IF encode(sha256(convert_to(NEW.eligibility_snapshot_json::text,'UTF8')),'hex')<>NEW.eligibility_snapshot_sha256 THEN
    RAISE EXCEPTION 'DG-10 eligibility snapshot digest mismatch';
  END IF;
  LOCK TABLE public.ttl_dg_legal_holds_v2 IN SHARE MODE;
  SELECT * INTO v_archive FROM public.ttl_dg_archives_v2
    WHERE workspace_id=NEW.workspace_id AND archive_id=NEW.archive_id FOR SHARE;
  IF NOT FOUND OR v_archive.archive_status<>'VERIFIED'
     OR v_archive.inventory_consistency<>'STABLE'
     OR v_archive.archive_manifest_artifact_id<>NEW.archive_manifest_artifact_id
     OR v_archive.archive_manifest_artifact_version<>NEW.archive_manifest_artifact_version
     OR v_archive.archive_manifest_sha256<>NEW.archive_manifest_sha256
     OR v_archive.evaluation_id<>NEW.evaluation_id
     OR v_archive.evaluation_sha256<>NEW.evaluation_sha256
     OR v_archive.record_type_code<>NEW.record_type_code
     OR v_archive.source_relation<>NEW.source_relation
     OR encode(sha256(convert_to(v_archive.source_record_key,'UTF8')),'hex')<>NEW.source_record_key_sha256 THEN
    RAISE EXCEPTION 'DG-10 requires the exact VERIFIED DG-09 archive and immutable lineage';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.ttl_dg_retention_evaluations_v2 e
    JOIN public.ttl_dg_retention_current_v2 c
      ON c.workspace_id=e.workspace_id AND c.record_type_code=e.record_type_code
     AND c.source_relation=e.source_relation AND c.source_record_key=e.source_record_key
     AND c.evaluation_id=e.evaluation_id AND c.evaluation_sha256=e.evaluation_sha256
    WHERE e.workspace_id=NEW.workspace_id AND e.record_type_code=NEW.record_type_code
      AND e.source_relation=NEW.source_relation AND e.source_record_key=v_archive.source_record_key
      AND e.evaluation_id=NEW.evaluation_id AND e.evaluation_sha256=NEW.evaluation_sha256
      AND e.retention_mode='FIXED_PERIOD' AND e.record_status='EXPIRY_REACHED'
      AND c.record_status='EXPIRY_REACHED'
      AND e.expires_at IS NOT NULL AND e.expires_at<=clock_timestamp()
    FOR SHARE OF c
  ) THEN
    RAISE EXCEPTION 'DG-10 requires the exact current expired DG-07 evaluation';
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_dg_legal_holds_v2 h
    WHERE h.workspace_id=NEW.workspace_id AND h.status IN ('ACTIVE','RELEASE_PENDING')
      AND (h.scope_kind='WORKSPACE'
       OR (h.scope_kind='RECORD_FAMILY' AND h.record_type_code=NEW.record_type_code)
       OR (h.scope_kind='EXACT_RECORD' AND h.record_type_code=NEW.record_type_code
         AND h.source_relation=NEW.source_relation AND h.source_record_key=v_archive.source_record_key))
  ) THEN
    RAISE EXCEPTION 'DG-10 blocked by an active or release-pending DG-08 legal hold';
  END IF;
  IF (NEW.adapter_key IS NULL) <> (NEW.adapter_version IS NULL)
     OR (NEW.adapter_key IS NULL) <> (NEW.adapter_contract_sha256 IS NULL) THEN
    RAISE EXCEPTION 'DG-10 adapter identity must be fully specified or entirely unavailable';
  END IF;
  IF NEW.adapter_key IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM public.ttl_dg_disposition_adapters_v2 a
    WHERE a.adapter_key=NEW.adapter_key AND a.record_type_code=NEW.record_type_code
      AND a.source_relation=NEW.source_relation AND a.adapter_version=NEW.adapter_version
      AND a.contract_sha256=NEW.adapter_contract_sha256 AND a.status='ACTIVE'
  ) THEN
    RAISE EXCEPTION 'DG-10 pinned disposition adapter is not active';
  END IF;
  RETURN NEW;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_disposition_update_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public AS $function$
DECLARE v_actor integer; v_archive record;
BEGIN
  v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  IF v_actor IS NULL OR NEW.updated_by_user_id<>v_actor
     OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
     OR NEW.disposition_id IS DISTINCT FROM OLD.disposition_id
     OR NEW.archive_id IS DISTINCT FROM OLD.archive_id
     OR NEW.record_type_code IS DISTINCT FROM OLD.record_type_code
     OR NEW.source_relation IS DISTINCT FROM OLD.source_relation
     OR NEW.source_record_key_sha256 IS DISTINCT FROM OLD.source_record_key_sha256
     OR NEW.evaluation_id IS DISTINCT FROM OLD.evaluation_id
     OR NEW.evaluation_sha256 IS DISTINCT FROM OLD.evaluation_sha256
     OR NEW.archive_manifest_artifact_id IS DISTINCT FROM OLD.archive_manifest_artifact_id
     OR NEW.archive_manifest_artifact_version IS DISTINCT FROM OLD.archive_manifest_artifact_version
     OR NEW.archive_manifest_sha256 IS DISTINCT FROM OLD.archive_manifest_sha256
     OR NEW.adapter_key IS DISTINCT FROM OLD.adapter_key
     OR NEW.adapter_version IS DISTINCT FROM OLD.adapter_version
     OR NEW.adapter_contract_sha256 IS DISTINCT FROM OLD.adapter_contract_sha256
     OR NEW.idempotency_key_sha256 IS DISTINCT FROM OLD.idempotency_key_sha256
     OR NEW.eligibility_snapshot_json IS DISTINCT FROM OLD.eligibility_snapshot_json
     OR NEW.eligibility_snapshot_sha256 IS DISTINCT FROM OLD.eligibility_snapshot_sha256
     OR NEW.request_reason_sha256 IS DISTINCT FROM OLD.request_reason_sha256
     OR NEW.legal_basis_type IS DISTINCT FROM OLD.legal_basis_type
     OR NEW.legal_basis_reference_sha256 IS DISTINCT FROM OLD.legal_basis_reference_sha256
     OR NEW.requested_by_user_id IS DISTINCT FROM OLD.requested_by_user_id
     OR NEW.approval_expires_at IS DISTINCT FROM OLD.approval_expires_at
     OR NEW.created_at IS DISTINCT FROM OLD.created_at
     OR NEW.version<>OLD.version+1 THEN
    RAISE EXCEPTION 'DG-10 disposition request identity and evidence are immutable';
  END IF;
  IF NOT (
    (OLD.status='PENDING_APPROVAL' AND NEW.status IN ('APPROVED','REJECTED','REVALIDATION_REQUIRED','CANCELLED'))
    OR (OLD.status='APPROVED' AND NEW.status IN ('EXECUTED','EXECUTION_BLOCKED','REVALIDATION_REQUIRED','CANCELLED'))
    OR (OLD.status='EXECUTION_BLOCKED' AND NEW.status IN ('EXECUTED','REVALIDATION_REQUIRED','CANCELLED'))
  ) THEN
    RAISE EXCEPTION 'DG-10 invalid disposition lifecycle transition: % -> %',OLD.status,NEW.status;
  END IF;
  IF NEW.status IN ('APPROVED','REJECTED') THEN
    IF NEW.decided_by_user_id IS DISTINCT FROM v_actor
       OR v_actor=OLD.requested_by_user_id
       OR NEW.decided_at IS NULL
       OR NEW.decision_value IS DISTINCT FROM CASE WHEN NEW.status='APPROVED' THEN 'APPROVE' ELSE 'REJECT' END
       OR NEW.decision_reason_sha256 IS NULL THEN
      RAISE EXCEPTION 'DG-10 approval/rejection requires an independent decision-maker';
    END IF;
  ELSE
    IF NEW.decided_by_user_id IS DISTINCT FROM OLD.decided_by_user_id
       OR NEW.decision_value IS DISTINCT FROM OLD.decision_value
       OR NEW.decided_at IS DISTINCT FROM OLD.decided_at
       OR NEW.decision_reason_sha256 IS DISTINCT FROM OLD.decision_reason_sha256 THEN
      RAISE EXCEPTION 'DG-10 cannot alter the independent approval receipt';
    END IF;
  END IF;
  IF NEW.status IN ('APPROVED','EXECUTED') THEN
    IF NEW.adapter_key IS NULL OR NOT EXISTS (
      SELECT 1 FROM public.ttl_dg_disposition_adapters_v2 a
      WHERE a.adapter_key=NEW.adapter_key AND a.record_type_code=NEW.record_type_code
        AND a.source_relation=NEW.source_relation AND a.adapter_version=NEW.adapter_version
        AND a.contract_sha256=NEW.adapter_contract_sha256 AND a.status='ACTIVE'
    ) THEN RAISE EXCEPTION 'DG-10 independent approval requires an active pinned adapter'; END IF;
    IF NEW.status='APPROVED' AND NEW.approval_expires_at<=clock_timestamp() THEN
      RAISE EXCEPTION 'DG-10 approval window expired; request a fresh eligibility assessment';
    END IF;
    LOCK TABLE public.ttl_dg_legal_holds_v2 IN SHARE MODE;
    SELECT * INTO v_archive FROM public.ttl_dg_archives_v2
      WHERE workspace_id=NEW.workspace_id AND archive_id=NEW.archive_id FOR SHARE;
    IF NOT FOUND OR v_archive.archive_status<>'VERIFIED'
       OR v_archive.inventory_consistency<>'STABLE' THEN
      RAISE EXCEPTION 'DG-10 requires a still-VERIFIED DG-09 archive';
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM public.ttl_dg_retention_evaluations_v2 e
      JOIN public.ttl_dg_retention_current_v2 c
        ON c.workspace_id=e.workspace_id AND c.record_type_code=e.record_type_code
       AND c.source_relation=e.source_relation AND c.source_record_key=e.source_record_key
       AND c.evaluation_id=e.evaluation_id AND c.evaluation_sha256=e.evaluation_sha256
      WHERE e.workspace_id=NEW.workspace_id AND e.record_type_code=NEW.record_type_code
        AND e.source_relation=NEW.source_relation AND e.source_record_key=v_archive.source_record_key
        AND e.evaluation_id=NEW.evaluation_id AND e.evaluation_sha256=NEW.evaluation_sha256
        AND e.retention_mode='FIXED_PERIOD' AND e.record_status='EXPIRY_REACHED'
        AND c.record_status='EXPIRY_REACHED'
        AND e.expires_at IS NOT NULL AND e.expires_at<=clock_timestamp()
      FOR SHARE OF c
    ) THEN RAISE EXCEPTION 'DG-10 retention eligibility changed before approval or execution'; END IF;
    IF EXISTS (
      SELECT 1 FROM public.ttl_dg_legal_holds_v2 h
      WHERE h.workspace_id=NEW.workspace_id AND h.status IN ('ACTIVE','RELEASE_PENDING')
        AND (h.scope_kind='WORKSPACE'
         OR (h.scope_kind='RECORD_FAMILY' AND h.record_type_code=NEW.record_type_code)
         OR (h.scope_kind='EXACT_RECORD' AND h.record_type_code=NEW.record_type_code
           AND h.source_relation=NEW.source_relation AND h.source_record_key=v_archive.source_record_key))
    ) THEN RAISE EXCEPTION 'DG-10 disposition blocked by active or release-pending legal hold'; END IF;
  END IF;
  IF NEW.status='EXECUTED' THEN
    IF OLD.status NOT IN ('APPROVED','EXECUTION_BLOCKED')
       OR NEW.approval_expires_at<=clock_timestamp() THEN
      RAISE EXCEPTION 'DG-10 approval is expired or not in an executable state';
    END IF;
    IF NEW.adapter_key IS NULL OR NOT EXISTS (
      SELECT 1 FROM public.ttl_dg_disposition_adapters_v2 a
      WHERE a.adapter_key=NEW.adapter_key AND a.record_type_code=NEW.record_type_code
        AND a.source_relation=NEW.source_relation AND a.adapter_version=NEW.adapter_version
        AND a.contract_sha256=NEW.adapter_contract_sha256 AND a.status='ACTIVE'
    ) THEN RAISE EXCEPTION 'DG-10 source-specific disposition adapter is not active'; END IF;
    IF NEW.executed_by_user_id IS DISTINCT FROM v_actor
       OR v_actor IN (OLD.requested_by_user_id,OLD.decided_by_user_id)
       OR NEW.execution_receipt_sha256 IS NULL
       OR NEW.affected_rows IS DISTINCT FROM 1
       OR NEW.executed_at IS NULL THEN
      RAISE EXCEPTION 'DG-10 execution requires a third independent actor and exactly one source row';
    END IF;
  ELSE
    IF NEW.executed_by_user_id IS NOT NULL OR NEW.execution_receipt_sha256 IS NOT NULL
       OR NEW.affected_rows IS NOT NULL OR NEW.executed_at IS NOT NULL THEN
      RAISE EXCEPTION 'DG-10 execution receipt fields are only valid after successful execution';
    END IF;
  END IF;
  IF NEW.status='EXECUTION_BLOCKED' AND v_actor IN (OLD.requested_by_user_id,OLD.decided_by_user_id) THEN
    RAISE EXCEPTION 'DG-10 execution attempt must be independent of requester and approver';
  END IF;
  RETURN NEW;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_disposition_event_insert_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public AS $function$
DECLARE v_actor integer; v_last integer; v_hash char(64); v_expected text;
BEGIN
  v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  IF v_actor IS NULL OR NEW.actor_user_id<>v_actor
     OR NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer THEN
    RAISE EXCEPTION 'DG-10 disposition event actor/workspace mismatch' USING ERRCODE='42501';
  END IF;
  PERFORM 1 FROM public.ttl_dg_dispositions_v2
   WHERE workspace_id=NEW.workspace_id AND disposition_id=NEW.disposition_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'DG-10 disposition event parent missing'; END IF;
  SELECT sequence_number,event_sha256 INTO v_last,v_hash
   FROM public.ttl_dg_disposition_events_v2
   WHERE workspace_id=NEW.workspace_id AND disposition_id=NEW.disposition_id
   ORDER BY sequence_number DESC LIMIT 1;
  IF NEW.sequence_number<>COALESCE(v_last,0)+1 OR NEW.previous_event_sha256 IS DISTINCT FROM v_hash THEN
    RAISE EXCEPTION 'DG-10 disposition event sequence or previous hash mismatch';
  END IF;
  v_expected:=encode(sha256(convert_to(jsonb_build_object(
    'workspace_id',NEW.workspace_id,'disposition_id',NEW.disposition_id::text,
    'sequence_number',NEW.sequence_number,'event_type',NEW.event_type,
    'actor_user_id',NEW.actor_user_id,'event_payload',NEW.event_payload,
    'previous_event_sha256',NEW.previous_event_sha256
  )::text,'UTF8')),'hex');
  IF NEW.event_sha256<>v_expected THEN RAISE EXCEPTION 'DG-10 disposition event digest mismatch'; END IF;
  RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_dg_disposition_insert_guard_v2
  BEFORE INSERT ON public.ttl_dg_dispositions_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_disposition_insert_v2();
CREATE TRIGGER trg_ttl_dg_disposition_update_guard_v2
  BEFORE UPDATE ON public.ttl_dg_dispositions_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_disposition_update_v2();
CREATE TRIGGER trg_ttl_dg_disposition_event_immutable_v2
  BEFORE UPDATE OR DELETE ON public.ttl_dg_disposition_events_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2();
CREATE TRIGGER trg_ttl_dg_disposition_event_no_truncate_v2
  BEFORE TRUNCATE ON public.ttl_dg_disposition_events_v2
  FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2();
CREATE TRIGGER trg_ttl_dg_disposition_event_insert_guard_v2
  BEFORE INSERT ON public.ttl_dg_disposition_events_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_disposition_event_insert_v2();

ALTER TABLE public.ttl_dg_disposition_adapters_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_disposition_adapters_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_dispositions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_dispositions_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_disposition_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_disposition_events_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_dg_disposition_adapters_runtime_select_v2
  ON public.ttl_dg_disposition_adapters_v2 FOR SELECT TO ttl_app_runtime USING(true);
CREATE POLICY ttl_dg_dispositions_workspace_select_v2
  ON public.ttl_dg_dispositions_v2 FOR SELECT TO ttl_app_runtime
  USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_dispositions_workspace_insert_v2
  ON public.ttl_dg_dispositions_v2 FOR INSERT TO ttl_app_runtime
  WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND requested_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer);
CREATE POLICY ttl_dg_dispositions_workspace_update_v2
  ON public.ttl_dg_dispositions_v2 FOR UPDATE TO ttl_app_runtime
  USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer)
  WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND updated_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer);
CREATE POLICY ttl_dg_disposition_events_workspace_select_v2
  ON public.ttl_dg_disposition_events_v2 FOR SELECT TO ttl_app_runtime
  USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_disposition_events_workspace_insert_v2
  ON public.ttl_dg_disposition_events_v2 FOR INSERT TO ttl_app_runtime
  WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer);

REVOKE ALL ON TABLE public.ttl_dg_disposition_adapters_v2,public.ttl_dg_dispositions_v2,public.ttl_dg_disposition_events_v2 FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_disposition_insert_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_disposition_update_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_disposition_event_insert_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_disposition_insert_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_disposition_update_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_disposition_event_insert_v2() TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_dg_disposition_adapters_v2 TO ttl_app_runtime;
GRANT SELECT,INSERT ON TABLE public.ttl_dg_dispositions_v2 TO ttl_app_runtime;
GRANT UPDATE (
  status,decided_by_user_id,decision_value,decision_reason_sha256,decided_at,
  executed_by_user_id,execution_receipt_sha256,affected_rows,executed_at,
  updated_by_user_id,updated_at,version
) ON TABLE public.ttl_dg_dispositions_v2 TO ttl_app_runtime;
GRANT SELECT,INSERT ON TABLE public.ttl_dg_disposition_events_v2 TO ttl_app_runtime;

COMMENT ON TABLE public.ttl_dg_disposition_adapters_v2 IS
  'Owner-managed static allowlist of source-specific deletion adapters. No adapters are seeded by DG-10; runtime has read-only access.';
COMMENT ON TABLE public.ttl_dg_dispositions_v2 IS
  'DG-10 controlled disposition requests. Every request binds one VERIFIED DG-09 archive to a current expired DG-07 evaluation, independent decision and independent execution.';
COMMENT ON TABLE public.ttl_dg_disposition_events_v2 IS
  'DG-10 immutable hash-chained disposition request, decision, revalidation, execution-blocked and execution receipts.';

COMMIT;
))
    AND idempotency_key_sha256 ~ '^[0-9a-f]{64}$'
    AND eligibility_snapshot_sha256 ~ '^[0-9a-f]{64}$'
    AND request_reason_sha256 ~ '^[0-9a-f]{64}$'
    AND legal_basis_reference_sha256 ~ '^[0-9a-f]{64}$'
    AND (decision_reason_sha256 IS NULL OR decision_reason_sha256 ~ '^[0-9a-f]{64}$')
    AND (execution_receipt_sha256 IS NULL OR execution_receipt_sha256 ~ '^[0-9a-f]{64}$')
  ),
  CONSTRAINT ck_ttl_dg_disposition_status_v2 CHECK(
    status IN ('PENDING_APPROVAL','APPROVED','REJECTED','EXECUTION_BLOCKED',
      'REVALIDATION_REQUIRED','EXECUTED','CANCELLED')
  ),
  CONSTRAINT ck_ttl_dg_disposition_decision_v2 CHECK(
    (status='PENDING_APPROVAL' AND decided_by_user_id IS NULL AND decision_value IS NULL AND decided_at IS NULL)
    OR
    (status IN ('APPROVED','EXECUTION_BLOCKED','REVALIDATION_REQUIRED','EXECUTED','CANCELLED')
      AND decided_by_user_id IS NOT NULL AND decision_value='APPROVE' AND decided_at IS NOT NULL)
    OR
    (status='REJECTED' AND decided_by_user_id IS NOT NULL AND decision_value='REJECT' AND decided_at IS NOT NULL)
  ),
  CONSTRAINT ck_ttl_dg_disposition_execution_v2 CHECK(
    (status='EXECUTED' AND executed_by_user_id IS NOT NULL
      AND execution_receipt_sha256 IS NOT NULL AND affected_rows=1 AND executed_at IS NOT NULL)
    OR
    (status<>'EXECUTED' AND executed_by_user_id IS NULL
      AND execution_receipt_sha256 IS NULL AND affected_rows IS NULL AND executed_at IS NULL)
  ),
  CONSTRAINT ck_ttl_dg_disposition_actors_v2 CHECK(
    requested_by_user_id<>COALESCE(decided_by_user_id,-1)
    AND (executed_by_user_id IS NULL OR executed_by_user_id NOT IN(requested_by_user_id,decided_by_user_id))
  ),
  CONSTRAINT ck_ttl_dg_disposition_expiry_v2 CHECK(approval_expires_at>created_at),
  CONSTRAINT ck_ttl_dg_disposition_snapshot_v2 CHECK(jsonb_typeof(eligibility_snapshot_json)='object'),
  CONSTRAINT ck_ttl_dg_disposition_version_v2 CHECK(version>=1),
  CONSTRAINT ck_ttl_dg_disposition_basis_v2 CHECK(
    legal_basis_type IN ('LAW','REGULATION','COURT_ORDER','CONTRACT','INSTITUTIONAL_POLICY','OTHER')
  )
);

CREATE INDEX ix_ttl_dg_dispositions_workspace_status_v2
  ON public.ttl_dg_dispositions_v2(workspace_id,status,created_at DESC);
CREATE INDEX ix_ttl_dg_dispositions_archive_v2
  ON public.ttl_dg_dispositions_v2(workspace_id,archive_id,created_at DESC);

CREATE TABLE public.ttl_dg_disposition_events_v2 (
  event_id uuid PRIMARY KEY,
  workspace_id integer NOT NULL,
  disposition_id uuid NOT NULL,
  sequence_number integer NOT NULL,
  event_type varchar(40) NOT NULL,
  actor_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  event_payload jsonb NOT NULL,
  previous_event_sha256 char(64),
  event_sha256 char(64) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT uq_ttl_dg_disposition_event_sequence_v2 UNIQUE(disposition_id,sequence_number),
  CONSTRAINT fk_ttl_dg_disposition_event_scope_v2
    FOREIGN KEY(workspace_id,disposition_id)
    REFERENCES public.ttl_dg_dispositions_v2(workspace_id,disposition_id) ON DELETE RESTRICT,
  CONSTRAINT ck_ttl_dg_disposition_event_type_v2 CHECK(
    event_type IN ('REQUESTED','APPROVED','REJECTED','EXECUTION_BLOCKED',
      'REVALIDATION_REQUIRED','EXECUTED','CANCELLED')
  ),
  CONSTRAINT ck_ttl_dg_disposition_event_payload_v2 CHECK(jsonb_typeof(event_payload)='object'),
  CONSTRAINT ck_ttl_dg_disposition_event_hash_v2 CHECK(
    event_sha256 ~ '^[0-9a-f]{64}$'
    AND (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$')
  )
);
CREATE INDEX ix_ttl_dg_disposition_events_workspace_v2
  ON public.ttl_dg_disposition_events_v2(workspace_id,disposition_id,sequence_number);

CREATE OR REPLACE FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public AS $function$
BEGIN
  RAISE EXCEPTION 'DG-10 disposition events are immutable; UPDATE, DELETE and TRUNCATE are prohibited'
    USING ERRCODE='42501';
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_disposition_insert_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public AS $function$
DECLARE v_actor integer; v_archive record;
BEGIN
  v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  IF v_actor IS NULL OR NEW.requested_by_user_id<>v_actor
     OR NEW.updated_by_user_id<>v_actor
     OR NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer THEN
    RAISE EXCEPTION 'DG-10 disposition request actor/workspace mismatch' USING ERRCODE='42501';
  END IF;
  IF encode(sha256(convert_to(NEW.eligibility_snapshot_json::text,'UTF8')),'hex')<>NEW.eligibility_snapshot_sha256 THEN
    RAISE EXCEPTION 'DG-10 eligibility snapshot digest mismatch';
  END IF;
  LOCK TABLE public.ttl_dg_legal_holds_v2 IN SHARE MODE;
  SELECT * INTO v_archive FROM public.ttl_dg_archives_v2
    WHERE workspace_id=NEW.workspace_id AND archive_id=NEW.archive_id FOR SHARE;
  IF NOT FOUND OR v_archive.archive_status<>'VERIFIED'
     OR v_archive.inventory_consistency<>'STABLE'
     OR v_archive.archive_manifest_artifact_id<>NEW.archive_manifest_artifact_id
     OR v_archive.archive_manifest_artifact_version<>NEW.archive_manifest_artifact_version
     OR v_archive.archive_manifest_sha256<>NEW.archive_manifest_sha256
     OR v_archive.evaluation_id<>NEW.evaluation_id
     OR v_archive.evaluation_sha256<>NEW.evaluation_sha256
     OR v_archive.record_type_code<>NEW.record_type_code
     OR v_archive.source_relation<>NEW.source_relation
     OR encode(sha256(convert_to(v_archive.source_record_key,'UTF8')),'hex')<>NEW.source_record_key_sha256 THEN
    RAISE EXCEPTION 'DG-10 requires the exact VERIFIED DG-09 archive and immutable lineage';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.ttl_dg_retention_evaluations_v2 e
    JOIN public.ttl_dg_retention_current_v2 c
      ON c.workspace_id=e.workspace_id AND c.record_type_code=e.record_type_code
     AND c.source_relation=e.source_relation AND c.source_record_key=e.source_record_key
     AND c.evaluation_id=e.evaluation_id AND c.evaluation_sha256=e.evaluation_sha256
    WHERE e.workspace_id=NEW.workspace_id AND e.record_type_code=NEW.record_type_code
      AND e.source_relation=NEW.source_relation AND e.source_record_key=v_archive.source_record_key
      AND e.evaluation_id=NEW.evaluation_id AND e.evaluation_sha256=NEW.evaluation_sha256
      AND e.retention_mode='FIXED_PERIOD' AND e.record_status='EXPIRY_REACHED'
      AND c.record_status='EXPIRY_REACHED'
      AND e.expires_at IS NOT NULL AND e.expires_at<=clock_timestamp()
    FOR SHARE OF c
  ) THEN
    RAISE EXCEPTION 'DG-10 requires the exact current expired DG-07 evaluation';
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_dg_legal_holds_v2 h
    WHERE h.workspace_id=NEW.workspace_id AND h.status IN ('ACTIVE','RELEASE_PENDING')
      AND (h.scope_kind='WORKSPACE'
       OR (h.scope_kind='RECORD_FAMILY' AND h.record_type_code=NEW.record_type_code)
       OR (h.scope_kind='EXACT_RECORD' AND h.record_type_code=NEW.record_type_code
         AND h.source_relation=NEW.source_relation AND h.source_record_key=v_archive.source_record_key))
  ) THEN
    RAISE EXCEPTION 'DG-10 blocked by an active or release-pending DG-08 legal hold';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.ttl_dg_disposition_adapters_v2 a
    WHERE a.adapter_key=NEW.adapter_key AND a.record_type_code=NEW.record_type_code
      AND a.source_relation=NEW.source_relation AND a.adapter_version=NEW.adapter_version
      AND a.contract_sha256=NEW.adapter_contract_sha256 AND a.status='ACTIVE'
  ) THEN
    RAISE EXCEPTION 'DG-10 source-specific disposition adapter is not active';
  END IF;
  RETURN NEW;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_disposition_update_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public AS $function$
DECLARE v_actor integer; v_archive record;
BEGIN
  v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  IF v_actor IS NULL OR NEW.updated_by_user_id<>v_actor
     OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
     OR NEW.disposition_id IS DISTINCT FROM OLD.disposition_id
     OR NEW.archive_id IS DISTINCT FROM OLD.archive_id
     OR NEW.record_type_code IS DISTINCT FROM OLD.record_type_code
     OR NEW.source_relation IS DISTINCT FROM OLD.source_relation
     OR NEW.source_record_key_sha256 IS DISTINCT FROM OLD.source_record_key_sha256
     OR NEW.evaluation_id IS DISTINCT FROM OLD.evaluation_id
     OR NEW.evaluation_sha256 IS DISTINCT FROM OLD.evaluation_sha256
     OR NEW.archive_manifest_artifact_id IS DISTINCT FROM OLD.archive_manifest_artifact_id
     OR NEW.archive_manifest_artifact_version IS DISTINCT FROM OLD.archive_manifest_artifact_version
     OR NEW.archive_manifest_sha256 IS DISTINCT FROM OLD.archive_manifest_sha256
     OR NEW.adapter_key IS DISTINCT FROM OLD.adapter_key
     OR NEW.adapter_version IS DISTINCT FROM OLD.adapter_version
     OR NEW.adapter_contract_sha256 IS DISTINCT FROM OLD.adapter_contract_sha256
     OR NEW.idempotency_key_sha256 IS DISTINCT FROM OLD.idempotency_key_sha256
     OR NEW.eligibility_snapshot_json IS DISTINCT FROM OLD.eligibility_snapshot_json
     OR NEW.eligibility_snapshot_sha256 IS DISTINCT FROM OLD.eligibility_snapshot_sha256
     OR NEW.request_reason_sha256 IS DISTINCT FROM OLD.request_reason_sha256
     OR NEW.legal_basis_type IS DISTINCT FROM OLD.legal_basis_type
     OR NEW.legal_basis_reference_sha256 IS DISTINCT FROM OLD.legal_basis_reference_sha256
     OR NEW.requested_by_user_id IS DISTINCT FROM OLD.requested_by_user_id
     OR NEW.approval_expires_at IS DISTINCT FROM OLD.approval_expires_at
     OR NEW.created_at IS DISTINCT FROM OLD.created_at
     OR NEW.version<>OLD.version+1 THEN
    RAISE EXCEPTION 'DG-10 disposition request identity and evidence are immutable';
  END IF;
  IF NOT (
    (OLD.status='PENDING_APPROVAL' AND NEW.status IN ('APPROVED','REJECTED','REVALIDATION_REQUIRED','CANCELLED'))
    OR (OLD.status='APPROVED' AND NEW.status IN ('EXECUTED','EXECUTION_BLOCKED','REVALIDATION_REQUIRED','CANCELLED'))
    OR (OLD.status='EXECUTION_BLOCKED' AND NEW.status IN ('EXECUTED','REVALIDATION_REQUIRED','CANCELLED'))
  ) THEN
    RAISE EXCEPTION 'DG-10 invalid disposition lifecycle transition: % -> %',OLD.status,NEW.status;
  END IF;
  IF NEW.status IN ('APPROVED','REJECTED') THEN
    IF NEW.decided_by_user_id IS DISTINCT FROM v_actor
       OR v_actor=OLD.requested_by_user_id
       OR NEW.decided_at IS NULL
       OR NEW.decision_value IS DISTINCT FROM CASE WHEN NEW.status='APPROVED' THEN 'APPROVE' ELSE 'REJECT' END
       OR NEW.decision_reason_sha256 IS NULL THEN
      RAISE EXCEPTION 'DG-10 approval/rejection requires an independent decision-maker';
    END IF;
  ELSE
    IF NEW.decided_by_user_id IS DISTINCT FROM OLD.decided_by_user_id
       OR NEW.decision_value IS DISTINCT FROM OLD.decision_value
       OR NEW.decided_at IS DISTINCT FROM OLD.decided_at
       OR NEW.decision_reason_sha256 IS DISTINCT FROM OLD.decision_reason_sha256 THEN
      RAISE EXCEPTION 'DG-10 cannot alter the independent approval receipt';
    END IF;
  END IF;
  IF NEW.status IN ('APPROVED','EXECUTED') THEN
    IF NEW.status='APPROVED' AND NEW.approval_expires_at<=clock_timestamp() THEN
      RAISE EXCEPTION 'DG-10 approval window expired; request a fresh eligibility assessment';
    END IF;
    LOCK TABLE public.ttl_dg_legal_holds_v2 IN SHARE MODE;
    SELECT * INTO v_archive FROM public.ttl_dg_archives_v2
      WHERE workspace_id=NEW.workspace_id AND archive_id=NEW.archive_id FOR SHARE;
    IF NOT FOUND OR v_archive.archive_status<>'VERIFIED'
       OR v_archive.inventory_consistency<>'STABLE' THEN
      RAISE EXCEPTION 'DG-10 requires a still-VERIFIED DG-09 archive';
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM public.ttl_dg_retention_evaluations_v2 e
      JOIN public.ttl_dg_retention_current_v2 c
        ON c.workspace_id=e.workspace_id AND c.record_type_code=e.record_type_code
       AND c.source_relation=e.source_relation AND c.source_record_key=e.source_record_key
       AND c.evaluation_id=e.evaluation_id AND c.evaluation_sha256=e.evaluation_sha256
      WHERE e.workspace_id=NEW.workspace_id AND e.record_type_code=NEW.record_type_code
        AND e.source_relation=NEW.source_relation AND e.source_record_key=v_archive.source_record_key
        AND e.evaluation_id=NEW.evaluation_id AND e.evaluation_sha256=NEW.evaluation_sha256
        AND e.retention_mode='FIXED_PERIOD' AND e.record_status='EXPIRY_REACHED'
        AND c.record_status='EXPIRY_REACHED'
        AND e.expires_at IS NOT NULL AND e.expires_at<=clock_timestamp()
      FOR SHARE OF c
    ) THEN RAISE EXCEPTION 'DG-10 retention eligibility changed before approval or execution'; END IF;
    IF EXISTS (
      SELECT 1 FROM public.ttl_dg_legal_holds_v2 h
      WHERE h.workspace_id=NEW.workspace_id AND h.status IN ('ACTIVE','RELEASE_PENDING')
        AND (h.scope_kind='WORKSPACE'
         OR (h.scope_kind='RECORD_FAMILY' AND h.record_type_code=NEW.record_type_code)
         OR (h.scope_kind='EXACT_RECORD' AND h.record_type_code=NEW.record_type_code
           AND h.source_relation=NEW.source_relation AND h.source_record_key=v_archive.source_record_key))
    ) THEN RAISE EXCEPTION 'DG-10 disposition blocked by active or release-pending legal hold'; END IF;
    IF NOT EXISTS (
      SELECT 1 FROM public.ttl_dg_disposition_adapters_v2 a
      WHERE a.adapter_key=NEW.adapter_key AND a.record_type_code=NEW.record_type_code
        AND a.source_relation=NEW.source_relation AND a.adapter_version=NEW.adapter_version
        AND a.contract_sha256=NEW.adapter_contract_sha256 AND a.status='ACTIVE'
    ) THEN RAISE EXCEPTION 'DG-10 disposition adapter is not active'; END IF;
  END IF;
  IF NEW.status='EXECUTED' THEN
    IF NEW.executed_by_user_id IS DISTINCT FROM v_actor
       OR v_actor IN (OLD.requested_by_user_id,OLD.decided_by_user_id)
       OR NEW.execution_receipt_sha256 IS NULL
       OR NEW.affected_rows IS DISTINCT FROM 1
       OR NEW.executed_at IS NULL THEN
      RAISE EXCEPTION 'DG-10 execution requires a third independent actor and exactly one source row';
    END IF;
  ELSE
    IF NEW.executed_by_user_id IS NOT NULL OR NEW.execution_receipt_sha256 IS NOT NULL
       OR NEW.affected_rows IS NOT NULL OR NEW.executed_at IS NOT NULL THEN
      RAISE EXCEPTION 'DG-10 execution receipt fields are only valid after successful execution';
    END IF;
  END IF;
  IF NEW.status='EXECUTION_BLOCKED' AND v_actor IN (OLD.requested_by_user_id,OLD.decided_by_user_id) THEN
    RAISE EXCEPTION 'DG-10 execution attempt must be independent of requester and approver';
  END IF;
  RETURN NEW;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_disposition_event_insert_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public AS $function$
DECLARE v_actor integer; v_last integer; v_hash char(64); v_expected text;
BEGIN
  v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  IF v_actor IS NULL OR NEW.actor_user_id<>v_actor
     OR NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer THEN
    RAISE EXCEPTION 'DG-10 disposition event actor/workspace mismatch' USING ERRCODE='42501';
  END IF;
  PERFORM 1 FROM public.ttl_dg_dispositions_v2
   WHERE workspace_id=NEW.workspace_id AND disposition_id=NEW.disposition_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'DG-10 disposition event parent missing'; END IF;
  SELECT sequence_number,event_sha256 INTO v_last,v_hash
   FROM public.ttl_dg_disposition_events_v2
   WHERE workspace_id=NEW.workspace_id AND disposition_id=NEW.disposition_id
   ORDER BY sequence_number DESC LIMIT 1;
  IF NEW.sequence_number<>COALESCE(v_last,0)+1 OR NEW.previous_event_sha256 IS DISTINCT FROM v_hash THEN
    RAISE EXCEPTION 'DG-10 disposition event sequence or previous hash mismatch';
  END IF;
  v_expected:=encode(sha256(convert_to(jsonb_build_object(
    'workspace_id',NEW.workspace_id,'disposition_id',NEW.disposition_id::text,
    'sequence_number',NEW.sequence_number,'event_type',NEW.event_type,
    'actor_user_id',NEW.actor_user_id,'event_payload',NEW.event_payload,
    'previous_event_sha256',NEW.previous_event_sha256
  )::text,'UTF8')),'hex');
  IF NEW.event_sha256<>v_expected THEN RAISE EXCEPTION 'DG-10 disposition event digest mismatch'; END IF;
  RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_dg_disposition_insert_guard_v2
  BEFORE INSERT ON public.ttl_dg_dispositions_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_disposition_insert_v2();
CREATE TRIGGER trg_ttl_dg_disposition_update_guard_v2
  BEFORE UPDATE ON public.ttl_dg_dispositions_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_disposition_update_v2();
CREATE TRIGGER trg_ttl_dg_disposition_event_immutable_v2
  BEFORE UPDATE OR DELETE ON public.ttl_dg_disposition_events_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2();
CREATE TRIGGER trg_ttl_dg_disposition_event_no_truncate_v2
  BEFORE TRUNCATE ON public.ttl_dg_disposition_events_v2
  FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2();
CREATE TRIGGER trg_ttl_dg_disposition_event_insert_guard_v2
  BEFORE INSERT ON public.ttl_dg_disposition_events_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_disposition_event_insert_v2();

ALTER TABLE public.ttl_dg_disposition_adapters_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_disposition_adapters_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_dispositions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_dispositions_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_disposition_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_disposition_events_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_dg_disposition_adapters_runtime_select_v2
  ON public.ttl_dg_disposition_adapters_v2 FOR SELECT TO ttl_app_runtime USING(true);
CREATE POLICY ttl_dg_dispositions_workspace_select_v2
  ON public.ttl_dg_dispositions_v2 FOR SELECT TO ttl_app_runtime
  USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_dispositions_workspace_insert_v2
  ON public.ttl_dg_dispositions_v2 FOR INSERT TO ttl_app_runtime
  WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND requested_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer);
CREATE POLICY ttl_dg_dispositions_workspace_update_v2
  ON public.ttl_dg_dispositions_v2 FOR UPDATE TO ttl_app_runtime
  USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer)
  WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND updated_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer);
CREATE POLICY ttl_dg_disposition_events_workspace_select_v2
  ON public.ttl_dg_disposition_events_v2 FOR SELECT TO ttl_app_runtime
  USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_disposition_events_workspace_insert_v2
  ON public.ttl_dg_disposition_events_v2 FOR INSERT TO ttl_app_runtime
  WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer);

REVOKE ALL ON TABLE public.ttl_dg_disposition_adapters_v2,public.ttl_dg_dispositions_v2,public.ttl_dg_disposition_events_v2 FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_disposition_insert_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_disposition_update_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_disposition_event_insert_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_dg_reject_disposition_event_mutation_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_disposition_insert_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_disposition_update_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_disposition_event_insert_v2() TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_dg_disposition_adapters_v2 TO ttl_app_runtime;
GRANT SELECT,INSERT ON TABLE public.ttl_dg_dispositions_v2 TO ttl_app_runtime;
GRANT UPDATE (
  status,decided_by_user_id,decision_value,decision_reason_sha256,decided_at,
  executed_by_user_id,execution_receipt_sha256,affected_rows,executed_at,
  updated_by_user_id,updated_at,version
) ON TABLE public.ttl_dg_dispositions_v2 TO ttl_app_runtime;
GRANT SELECT,INSERT ON TABLE public.ttl_dg_disposition_events_v2 TO ttl_app_runtime;

COMMENT ON TABLE public.ttl_dg_disposition_adapters_v2 IS
  'Owner-managed static allowlist of source-specific deletion adapters. No adapters are seeded by DG-10; runtime has read-only access.';
COMMENT ON TABLE public.ttl_dg_dispositions_v2 IS
  'DG-10 controlled disposition requests. Every request binds one VERIFIED DG-09 archive to a current expired DG-07 evaluation, independent decision and independent execution.';
COMMENT ON TABLE public.ttl_dg_disposition_events_v2 IS
  'DG-10 immutable hash-chained disposition request, decision, revalidation, execution-blocked and execution receipts.';

COMMIT;
