-- DG-09 record-level archival authority.
-- Additive only: binds one immutable DG-07 evaluation to one exact AIV2/B2 object version.
-- No source record is deleted or modified. DG-10 disposition remains separate and disabled.
BEGIN;

DO $dg09_guard$
DECLARE
  v_runtime_role oid;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'DG-09 requires neondb / neondb_owner';
  END IF;
  SELECT oid INTO v_runtime_role FROM pg_roles WHERE rolname='ttl_app_runtime';
  IF v_runtime_role IS NULL THEN
    RAISE EXCEPTION 'DG-09 stopped: ttl_app_runtime role is missing';
  END IF;
  IF to_regclass('public.ttl_dg_retention_current_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_evaluations_v2') IS NULL
     OR to_regclass('public.ttl_dg_legal_holds_v2') IS NULL
     OR to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL
     OR to_regclass('public.ttl_artifact_integrity_inventory_runs_v2') IS NULL
     OR to_regclass('public.ttl_artifact_integrity_inventory_objects_v2') IS NULL THEN
    RAISE EXCEPTION 'DG-09 stopped: DG-07, DG-08 and AIV2 inventory authorities are required';
  END IF;
  IF EXISTS (
    SELECT 1 FROM unnest(ARRAY[
      'ttl_dg_archives_v2','ttl_dg_archive_events_v2'
    ]) AS n(name)
    WHERE to_regclass('public.'||n.name) IS NOT NULL
  ) THEN
    RAISE EXCEPTION 'DG-09 stopped: one or more target relations already exist; reconcile before applying';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_class c
    WHERE c.oid IN (
      'public.ttl_dg_retention_current_v2'::regclass,
      'public.ttl_dg_retention_evaluations_v2'::regclass,
      'public.ttl_dg_legal_holds_v2'::regclass,
      'public.ttl_artifact_integrity_records_v2'::regclass,
      'public.ttl_artifact_integrity_inventory_runs_v2'::regclass,
      'public.ttl_artifact_integrity_inventory_objects_v2'::regclass
    ) AND NOT c.relrowsecurity
  ) THEN
    RAISE EXCEPTION 'DG-09 stopped: an authority relation lacks enabled RLS';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_class c
    WHERE c.oid IN (
      'public.ttl_dg_legal_holds_v2'::regclass,
      'public.ttl_artifact_integrity_records_v2'::regclass,
      'public.ttl_artifact_integrity_inventory_runs_v2'::regclass,
      'public.ttl_artifact_integrity_inventory_objects_v2'::regclass
    ) AND NOT c.relforcerowsecurity
  ) THEN
    RAISE EXCEPTION 'DG-09 stopped: DG-08/AIV2 authority relations must retain forced RLS';
  END IF;
  IF has_schema_privilege('ttl_app_runtime','public','CREATE')
     OR pg_has_role('ttl_app_runtime','neondb_owner','MEMBER') THEN
    RAISE EXCEPTION 'DG-09 stopped: runtime role has unsafe schema/owner privileges';
  END IF;
END;
$dg09_guard$;

CREATE TABLE public.ttl_dg_archives_v2 (
  archive_id uuid PRIMARY KEY,
  workspace_id integer NOT NULL,
  record_type_code varchar(64) NOT NULL,
  source_relation varchar(128) NOT NULL,
  source_record_key varchar(512) NOT NULL,
  evaluation_id uuid NOT NULL,
  evaluation_sha256 char(64) NOT NULL,
  source_artifact_id uuid NOT NULL,
  source_artifact_version integer NOT NULL,
  source_content_sha256 char(64) NOT NULL,
  source_manifest_sha256 char(64) NOT NULL,
  source_storage_provider varchar(96) NOT NULL,
  source_storage_key varchar(700) NOT NULL,
  source_storage_version_id varchar(256) NOT NULL,
  source_byte_length bigint NOT NULL,
  source_media_type varchar(120) NOT NULL,
  source_classification varchar(24) NOT NULL,
  binding_method varchar(40) NOT NULL DEFAULT 'AUTHORIZED_EXPLICIT',
  binding_reason_sha256 char(64) NOT NULL,
  archive_status varchar(32) NOT NULL DEFAULT 'PREPARING',
  archive_manifest_artifact_id uuid,
  archive_manifest_artifact_version integer,
  archive_manifest_sha256 char(64),
  archive_manifest_registered_at timestamptz,
  last_inventory_run_id uuid,
  inventory_consistency varchar(16),
  verified_at timestamptz,
  requested_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  updated_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  version integer NOT NULL DEFAULT 1,
  CONSTRAINT uq_ttl_dg_archive_identity_v2
    UNIQUE(workspace_id, record_type_code, source_relation, source_record_key, evaluation_id),
  CONSTRAINT uq_ttl_dg_archive_scope_id_v2 UNIQUE(workspace_id, archive_id),
  CONSTRAINT ck_ttl_dg_archive_identity_v2
    CHECK (workspace_id > 0 AND version >= 1
      AND length(btrim(record_type_code)) BETWEEN 3 AND 64
      AND length(btrim(source_relation)) BETWEEN 1 AND 128
      AND length(btrim(source_record_key)) BETWEEN 1 AND 512),
  CONSTRAINT ck_ttl_dg_archive_hashes_v2
    CHECK (evaluation_sha256 ~ '^[0-9a-f]{64}$'
      AND source_content_sha256 ~ '^[0-9a-f]{64}$'
      AND source_manifest_sha256 ~ '^[0-9a-f]{64}$'
      AND binding_reason_sha256 ~ '^[0-9a-f]{64}$'
      AND (archive_manifest_sha256 IS NULL OR archive_manifest_sha256 ~ '^[0-9a-f]{64}$')),
  CONSTRAINT ck_ttl_dg_archive_storage_v2
    CHECK (source_artifact_version > 0 AND source_byte_length > 0
      AND length(btrim(source_storage_provider)) BETWEEN 1 AND 96
      AND length(btrim(source_storage_key)) BETWEEN 1 AND 700
      AND left(source_storage_key,1)<>'/'
      AND source_storage_key !~ '(^|/)\.\.?(/|$)'
      AND position('//' in source_storage_key)=0
      AND length(btrim(source_storage_version_id)) BETWEEN 1 AND 256
      AND source_media_type ~ '^[a-z0-9.+-]+/[a-z0-9.+-]+$'
      AND source_classification IN ('INTERNAL','CONFIDENTIAL','RESTRICTED')
      AND binding_method='AUTHORIZED_EXPLICIT'),
  CONSTRAINT ck_ttl_dg_archive_status_v2
    CHECK (archive_status IN ('PREPARING','ARCHIVED_UNVERIFIED','VERIFIED','RECONCILIATION_REQUIRED')),
  CONSTRAINT ck_ttl_dg_archive_inventory_v2
    CHECK (
      (archive_status='PREPARING' AND archive_manifest_artifact_id IS NULL
        AND archive_manifest_artifact_version IS NULL AND archive_manifest_sha256 IS NULL
        AND archive_manifest_registered_at IS NULL AND last_inventory_run_id IS NULL
        AND inventory_consistency IS NULL AND verified_at IS NULL)
      OR
      (archive_status<>'PREPARING' AND archive_manifest_artifact_id IS NOT NULL
        AND archive_manifest_artifact_version > 0 AND archive_manifest_sha256 IS NOT NULL
        AND archive_manifest_registered_at IS NOT NULL AND last_inventory_run_id IS NOT NULL
        AND inventory_consistency IN ('STABLE','BEST_EFFORT'))
    ),
  CONSTRAINT ck_ttl_dg_archive_verified_v2
    CHECK (
      (archive_status='VERIFIED' AND inventory_consistency='STABLE' AND verified_at IS NOT NULL)
      OR (archive_status<>'VERIFIED' AND verified_at IS NULL)
    ),
  CONSTRAINT fk_ttl_dg_archive_workspace_v2
    FOREIGN KEY(workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_archive_evaluation_v2
    FOREIGN KEY(workspace_id,record_type_code,source_relation,source_record_key,evaluation_id)
    REFERENCES public.ttl_dg_retention_evaluations_v2(
      workspace_id,record_type_code,source_relation,source_record_key,evaluation_id
    ) ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_archive_source_artifact_v2
    FOREIGN KEY(workspace_id,source_artifact_id,source_artifact_version)
    REFERENCES public.ttl_artifact_integrity_records_v2(workspace_id,artifact_id,artifact_version)
    ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_archive_manifest_artifact_v2
    FOREIGN KEY(workspace_id,archive_manifest_artifact_id,archive_manifest_artifact_version)
    REFERENCES public.ttl_artifact_integrity_records_v2(workspace_id,artifact_id,artifact_version)
    ON DELETE RESTRICT,
  CONSTRAINT fk_ttl_dg_archive_inventory_run_v2
    FOREIGN KEY(workspace_id,last_inventory_run_id)
    REFERENCES public.ttl_artifact_integrity_inventory_runs_v2(workspace_id,inventory_run_id)
    ON DELETE RESTRICT
);

CREATE INDEX ix_ttl_dg_archives_workspace_status_v2
  ON public.ttl_dg_archives_v2(workspace_id,archive_status,created_at DESC);
CREATE INDEX ix_ttl_dg_archives_record_v2
  ON public.ttl_dg_archives_v2(workspace_id,record_type_code,source_relation,source_record_key,created_at DESC);
CREATE INDEX ix_ttl_dg_archives_source_artifact_v2
  ON public.ttl_dg_archives_v2(workspace_id,source_artifact_id,source_artifact_version);

CREATE TABLE public.ttl_dg_archive_events_v2 (
  event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id integer NOT NULL,
  archive_id uuid NOT NULL,
  sequence_number integer NOT NULL,
  event_type varchar(40) NOT NULL,
  actor_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
  event_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  previous_event_sha256 char(64),
  event_sha256 char(64) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT uq_ttl_dg_archive_event_sequence_v2 UNIQUE(archive_id,sequence_number),
  CONSTRAINT ck_ttl_dg_archive_event_type_v2
    CHECK(event_type IN ('ARCHIVE_PREPARED','ARCHIVE_PRESERVED','INVENTORY_RECONCILED','RECONCILIATION_REQUIRED')),
  CONSTRAINT ck_ttl_dg_archive_event_hash_v2
    CHECK(event_sha256 ~ '^[0-9a-f]{64}$'
      AND (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$')),
  CONSTRAINT ck_ttl_dg_archive_event_payload_v2
    CHECK(jsonb_typeof(event_payload)='object'),
  CONSTRAINT fk_ttl_dg_archive_event_scope_v2
    FOREIGN KEY(workspace_id,archive_id)
    REFERENCES public.ttl_dg_archives_v2(workspace_id,archive_id) ON DELETE RESTRICT
);

CREATE INDEX ix_ttl_dg_archive_events_workspace_v2
  ON public.ttl_dg_archive_events_v2(workspace_id,archive_id,sequence_number);

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_archive_insert_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
AS $function$
DECLARE
  v_actor integer;
BEGIN
  LOCK TABLE public.ttl_dg_legal_holds_v2 IN SHARE MODE;
  v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  IF NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer
     OR NEW.requested_by_user_id IS DISTINCT FROM v_actor
     OR NEW.updated_by_user_id IS DISTINCT FROM v_actor THEN
    RAISE EXCEPTION 'DG-09 archive actor/workspace context mismatch' USING ERRCODE='42501';
  END IF;
  IF NEW.archive_status<>'PREPARING' THEN
    RAISE EXCEPTION 'DG-09 archives must begin in PREPARING state';
  END IF;
  IF NOT EXISTS (
    SELECT 1
    FROM public.ttl_dg_retention_evaluations_v2 e
    JOIN public.ttl_dg_retention_current_v2 c
      ON c.workspace_id=e.workspace_id
     AND c.record_type_code=e.record_type_code
     AND c.source_relation=e.source_relation
     AND c.source_record_key=e.source_record_key
     AND c.evaluation_id=e.evaluation_id
      AND c.evaluation_sha256=e.evaluation_sha256
    WHERE e.workspace_id=NEW.workspace_id
      AND e.record_type_code=NEW.record_type_code
      AND e.source_relation=NEW.source_relation
      AND e.source_record_key=NEW.source_record_key
      AND e.evaluation_id=NEW.evaluation_id
      AND e.evaluation_sha256=NEW.evaluation_sha256
      AND e.retention_mode='FIXED_PERIOD'
      AND e.record_status='EXPIRY_REACHED'
      AND e.expires_at IS NOT NULL
      AND e.expires_at<=clock_timestamp()
      AND c.record_status='EXPIRY_REACHED'
     FOR SHARE OF c
  ) THEN
    RAISE EXCEPTION 'DG-09 archive requires the current, exact, expired DG-07 evaluation';
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_dg_legal_holds_v2 h
    WHERE h.workspace_id=NEW.workspace_id
      AND h.status IN ('ACTIVE','RELEASE_PENDING')
      AND (
        h.scope_kind='WORKSPACE'
        OR (h.scope_kind='RECORD_FAMILY' AND h.record_type_code=NEW.record_type_code)
        OR (h.scope_kind='EXACT_RECORD' AND h.record_type_code=NEW.record_type_code
            AND h.source_relation=NEW.source_relation AND h.source_record_key=NEW.source_record_key)
      )
  ) THEN
    RAISE EXCEPTION 'DG-09 archive is blocked by an active or release-pending legal hold';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.ttl_artifact_integrity_records_v2 a
    WHERE a.workspace_id=NEW.workspace_id
      AND a.artifact_id=NEW.source_artifact_id
      AND a.artifact_version=NEW.source_artifact_version
      AND a.storage_immutable IS TRUE
      AND a.storage_version_id=NEW.source_storage_version_id
      AND a.storage_provider=NEW.source_storage_provider
      AND a.content_sha256=NEW.source_content_sha256
      AND a.manifest_sha256=NEW.source_manifest_sha256
      AND a.byte_length=NEW.source_byte_length
      AND a.media_type=NEW.source_media_type
      AND a.classification=NEW.source_classification
      AND a.manifest_json->'storage_reference'->>'key'=NEW.source_storage_key
      AND a.manifest_json->'storage_reference'->>'immutable'='true'
      AND a.manifest_json->'storage_reference'->>'version_id'=NEW.source_storage_version_id
  ) THEN
    RAISE EXCEPTION 'DG-09 archive source must resolve to the exact immutable AIV2 storage version';
  END IF;
  RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_dg_archive_insert_guard_v2
  BEFORE INSERT ON public.ttl_dg_archives_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_archive_insert_v2();

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_archive_update_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
AS $function$
DECLARE
  v_actor integer;
BEGIN
  LOCK TABLE public.ttl_dg_legal_holds_v2 IN SHARE MODE;
  IF ROW(NEW.archive_id,NEW.workspace_id,NEW.record_type_code,NEW.source_relation,NEW.source_record_key,
         NEW.evaluation_id,NEW.evaluation_sha256,NEW.source_artifact_id,NEW.source_artifact_version,
         NEW.source_content_sha256,NEW.source_manifest_sha256,NEW.source_storage_provider,
         NEW.source_storage_key,NEW.source_storage_version_id,NEW.source_byte_length,NEW.source_media_type,
         NEW.source_classification,NEW.binding_method,NEW.binding_reason_sha256,NEW.requested_by_user_id,NEW.created_at)
     IS DISTINCT FROM
     ROW(OLD.archive_id,OLD.workspace_id,OLD.record_type_code,OLD.source_relation,OLD.source_record_key,
         OLD.evaluation_id,OLD.evaluation_sha256,OLD.source_artifact_id,OLD.source_artifact_version,
         OLD.source_content_sha256,OLD.source_manifest_sha256,OLD.source_storage_provider,
         OLD.source_storage_key,OLD.source_storage_version_id,OLD.source_byte_length,OLD.source_media_type,
         OLD.source_classification,OLD.binding_method,OLD.binding_reason_sha256,OLD.requested_by_user_id,OLD.created_at)
  THEN
    RAISE EXCEPTION 'DG-09 archive source identity and authority facts are immutable';
  END IF;
  v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  IF v_actor IS NULL OR NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer
     OR NEW.updated_by_user_id IS DISTINCT FROM v_actor THEN
    RAISE EXCEPTION 'DG-09 archive update actor/workspace context mismatch' USING ERRCODE='42501';
  END IF;
  IF NEW.version<>OLD.version+1 THEN
    RAISE EXCEPTION 'DG-09 archive version must increment exactly once';
  END IF;
  IF NOT (
    (OLD.archive_status='PREPARING' AND NEW.archive_status IN ('ARCHIVED_UNVERIFIED','VERIFIED','RECONCILIATION_REQUIRED'))
    OR (OLD.archive_status='ARCHIVED_UNVERIFIED' AND NEW.archive_status IN ('VERIFIED','RECONCILIATION_REQUIRED','ARCHIVED_UNVERIFIED'))
    OR (OLD.archive_status='VERIFIED' AND NEW.archive_status IN ('RECONCILIATION_REQUIRED','VERIFIED'))
    OR (OLD.archive_status='RECONCILIATION_REQUIRED' AND NEW.archive_status IN ('ARCHIVED_UNVERIFIED','VERIFIED','RECONCILIATION_REQUIRED'))
  ) THEN
    RAISE EXCEPTION 'DG-09 invalid archive state transition';
  END IF;
  IF OLD.archive_status='PREPARING' THEN
    IF NOT EXISTS (
      SELECT 1 FROM public.ttl_dg_retention_evaluations_v2 e
      JOIN public.ttl_dg_retention_current_v2 c
        ON c.workspace_id=e.workspace_id
       AND c.record_type_code=e.record_type_code
       AND c.source_relation=e.source_relation
       AND c.source_record_key=e.source_record_key
       AND c.evaluation_id=e.evaluation_id
       AND c.evaluation_sha256=e.evaluation_sha256
      WHERE e.workspace_id=NEW.workspace_id
        AND e.record_type_code=NEW.record_type_code
        AND e.source_relation=NEW.source_relation
        AND e.source_record_key=NEW.source_record_key
        AND e.evaluation_id=NEW.evaluation_id
        AND e.evaluation_sha256=NEW.evaluation_sha256
        AND e.retention_mode='FIXED_PERIOD'
        AND e.record_status='EXPIRY_REACHED'
        AND e.expires_at IS NOT NULL AND e.expires_at<=clock_timestamp()
        AND c.record_status='EXPIRY_REACHED'
      FOR SHARE OF c
    ) THEN
      RAISE EXCEPTION 'DG-09 archive lost its current expired DG-07 evaluation before preservation';
    END IF;
    IF EXISTS (
      SELECT 1 FROM public.ttl_dg_legal_holds_v2 h
      WHERE h.workspace_id=NEW.workspace_id
        AND h.status IN ('ACTIVE','RELEASE_PENDING')
        AND (
          h.scope_kind='WORKSPACE'
          OR (h.scope_kind='RECORD_FAMILY' AND h.record_type_code=NEW.record_type_code)
          OR (h.scope_kind='EXACT_RECORD' AND h.record_type_code=NEW.record_type_code
              AND h.source_relation=NEW.source_relation AND h.source_record_key=NEW.source_record_key)
        )
    ) THEN
      RAISE EXCEPTION 'DG-09 archive became subject to an active or release-pending legal hold before preservation';
    END IF;
  END IF;
  IF NEW.archive_status<>'PREPARING' AND NOT EXISTS (
    SELECT 1 FROM public.ttl_artifact_integrity_records_v2 a
    WHERE a.workspace_id=NEW.workspace_id
      AND a.artifact_id=NEW.archive_manifest_artifact_id
      AND a.artifact_version=NEW.archive_manifest_artifact_version
      AND a.manifest_sha256=NEW.archive_manifest_sha256
      AND a.producer_domain='DG_ARCHIVAL'
      AND a.producer_kind='RECORD_ARCHIVE_MANIFEST'
      AND a.producer_artifact_ref=NEW.archive_id::text
      AND a.storage_immutable IS TRUE
      AND a.storage_version_id IS NOT NULL
      AND a.manifest_json->'producer_metadata'->>'archive_id'=NEW.archive_id::text
      AND a.manifest_json->'producer_metadata'->>'source_artifact_id'=NEW.source_artifact_id::text
      AND a.manifest_json->'producer_metadata'->>'source_artifact_version'=NEW.source_artifact_version::text
      AND a.manifest_json->'producer_metadata'->>'source_content_sha256'=NEW.source_content_sha256
      AND a.manifest_json->'producer_metadata'->>'source_storage_provider'=NEW.source_storage_provider
      AND a.manifest_json->'producer_metadata'->>'source_storage_key'=NEW.source_storage_key
      AND a.manifest_json->'producer_metadata'->>'source_storage_version_id'=NEW.source_storage_version_id
      AND a.manifest_json->'producer_metadata'->>'retention_evaluation_id'=NEW.evaluation_id::text
      AND a.manifest_json->'producer_metadata'->>'retention_evaluation_sha256'=NEW.evaluation_sha256
      AND a.manifest_json->'storage_reference'->>'immutable'='true'
      AND a.manifest_json->'storage_reference'->>'provider'=a.storage_provider
      AND a.manifest_json->'storage_reference'->>'key'=a.storage_key
      AND a.manifest_json->'storage_reference'->>'version_id'=a.storage_version_id
  ) THEN
    RAISE EXCEPTION 'DG-09 archive requires its registered, signed AIV2 manifest';
  END IF;
  
   IF NOT EXISTS (
     SELECT 1 FROM public.ttl_artifact_integrity_inventory_runs_v2 ir
     WHERE ir.workspace_id=NEW.workspace_id
       AND ir.inventory_run_id=NEW.last_inventory_run_id
       AND ir.provider_id=NEW.source_storage_provider
       AND ir.scope_prefix=('workspaces/'||NEW.workspace_id||'/')
       AND ir.inventory_status='COMPLETE'
   ) THEN
     RAISE EXCEPTION 'DG-09 inventory run must be complete and use the exact source provider/workspace scope';
   END IF;
   IF NEW.archive_status<>'RECONCILIATION_REQUIRED' AND EXISTS (
     SELECT 1 FROM (
       SELECT a.manifest_json->'storage_reference'->>'key' AS object_key,
              a.manifest_json->'storage_reference'->>'version_id' AS version_id,
              a.byte_length AS byte_length
       FROM public.ttl_artifact_integrity_records_v2 a
       WHERE a.workspace_id=NEW.workspace_id
         AND a.artifact_id=NEW.source_artifact_id
         AND a.artifact_version=NEW.source_artifact_version
       UNION ALL
       SELECT a.manifest_json->'canonical_snapshot'->'storage_reference'->>'key',
              a.manifest_json->'canonical_snapshot'->'storage_reference'->>'version_id',
              NULLIF(a.manifest_json->'producer_metadata'->>'_integrity_canonical_snapshot_byte_length','')::bigint
       FROM public.ttl_artifact_integrity_records_v2 a
       WHERE a.workspace_id=NEW.workspace_id
         AND a.artifact_id=NEW.source_artifact_id
         AND a.artifact_version=NEW.source_artifact_version
       UNION ALL
       SELECT a.manifest_json->'storage_reference'->>'key',
              a.manifest_json->'storage_reference'->>'version_id',
              a.byte_length
       FROM public.ttl_artifact_integrity_records_v2 a
       WHERE a.workspace_id=NEW.workspace_id
         AND a.artifact_id=NEW.archive_manifest_artifact_id
         AND a.artifact_version=NEW.archive_manifest_artifact_version
       UNION ALL
       SELECT a.manifest_json->'canonical_snapshot'->'storage_reference'->>'key',
              a.manifest_json->'canonical_snapshot'->'storage_reference'->>'version_id',
              NULLIF(a.manifest_json->'producer_metadata'->>'_integrity_canonical_snapshot_byte_length','')::bigint
       FROM public.ttl_artifact_integrity_records_v2 a
       WHERE a.workspace_id=NEW.workspace_id
         AND a.artifact_id=NEW.archive_manifest_artifact_id
         AND a.artifact_version=NEW.archive_manifest_artifact_version
     ) expected
     LEFT JOIN public.ttl_artifact_integrity_inventory_objects_v2 observed
       ON observed.workspace_id=NEW.workspace_id
      AND observed.inventory_run_id=NEW.last_inventory_run_id
      AND observed.provider_id=NEW.source_storage_provider
      AND observed.object_key=expected.object_key
      AND observed.version_id=expected.version_id
     WHERE observed.object_key IS NULL
        OR observed.is_delete_marker IS TRUE
        OR observed.byte_length IS DISTINCT FROM expected.byte_length
        OR observed.retention_mode<>'COMPLIANCE'
        OR observed.retention_until IS NULL
        OR observed.retention_until<=clock_timestamp()
        OR observed.legal_hold IS DISTINCT FROM FALSE
   ) THEN
     RAISE EXCEPTION 'DG-09 inventory does not contain every exact immutable original and canonical snapshot version';
   END IF;
   IF NEW.archive_status='VERIFIED' AND NOT EXISTS (
     SELECT 1 FROM public.ttl_artifact_integrity_inventory_runs_v2 ir
     WHERE ir.workspace_id=NEW.workspace_id
       AND ir.inventory_run_id=NEW.last_inventory_run_id
       AND ir.inventory_consistency='STABLE'
       AND ir.provider_retention_locked IS TRUE
       AND ir.provider_includes_all_versions IS TRUE
       AND ir.provider_includes_delete_markers IS TRUE
   ) THEN
     RAISE EXCEPTION 'DG-09 VERIFIED requires stable complete provider inventory and retention lock';
   END IF;
  RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_dg_archive_update_guard_v2
  BEFORE UPDATE ON public.ttl_dg_archives_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_archive_update_v2();

CREATE OR REPLACE FUNCTION public.ttl_dg_reject_archive_event_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
AS $function$
BEGIN
  RAISE EXCEPTION 'DG-09 archive event history is immutable; append a new event instead';
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_archive_event_insert_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
AS $function$
DECLARE
  v_actor integer;
  v_last integer;
  v_hash char(64);
  v_expected text;
BEGIN
  v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  IF v_actor IS NULL OR NEW.actor_user_id<>v_actor
     OR NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer THEN
    RAISE EXCEPTION 'DG-09 archive event actor/workspace mismatch' USING ERRCODE='42501';
  END IF;
  PERFORM 1 FROM public.ttl_dg_archives_v2
   WHERE workspace_id=NEW.workspace_id AND archive_id=NEW.archive_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'DG-09 archive event parent missing'; END IF;
  SELECT sequence_number,event_sha256 INTO v_last,v_hash
   FROM public.ttl_dg_archive_events_v2
   WHERE workspace_id=NEW.workspace_id AND archive_id=NEW.archive_id
   ORDER BY sequence_number DESC LIMIT 1;
  IF NEW.sequence_number<>COALESCE(v_last,0)+1 THEN
    RAISE EXCEPTION 'DG-09 non-contiguous archive event sequence';
  END IF;
  IF NEW.previous_event_sha256 IS DISTINCT FROM v_hash THEN
    RAISE EXCEPTION 'DG-09 archive event previous hash mismatch';
  END IF;
  v_expected:=encode(sha256(convert_to(jsonb_build_object(
    'workspace_id',NEW.workspace_id,'archive_id',NEW.archive_id::text,
    'sequence_number',NEW.sequence_number,'event_type',NEW.event_type,
    'actor_user_id',NEW.actor_user_id,'event_payload',NEW.event_payload,
    'previous_event_sha256',NEW.previous_event_sha256
  )::text,'UTF8')),'hex');
  IF NEW.event_sha256<>v_expected THEN
    RAISE EXCEPTION 'DG-09 archive event digest verification failed';
  END IF;
  RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_dg_archive_event_immutable_v2
  BEFORE UPDATE OR DELETE ON public.ttl_dg_archive_events_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_reject_archive_event_mutation_v2();
CREATE TRIGGER trg_ttl_dg_archive_event_no_truncate_v2
  BEFORE TRUNCATE ON public.ttl_dg_archive_events_v2
  FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_dg_reject_archive_event_mutation_v2();
CREATE TRIGGER trg_ttl_dg_archive_event_insert_guard_v2
  BEFORE INSERT ON public.ttl_dg_archive_events_v2
  FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_archive_event_insert_v2();

ALTER TABLE public.ttl_dg_archives_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_archives_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_archive_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_archive_events_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_dg_archives_workspace_select_v2
  ON public.ttl_dg_archives_v2 FOR SELECT TO ttl_app_runtime
  USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_archives_workspace_insert_v2
  ON public.ttl_dg_archives_v2 FOR INSERT TO ttl_app_runtime
  WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND requested_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
  );
CREATE POLICY ttl_dg_archives_workspace_update_v2
  ON public.ttl_dg_archives_v2 FOR UPDATE TO ttl_app_runtime
  USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer)
  WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND updated_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
  );
CREATE POLICY ttl_dg_archive_events_workspace_select_v2
  ON public.ttl_dg_archive_events_v2 FOR SELECT TO ttl_app_runtime
  USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_archive_events_workspace_insert_v2
  ON public.ttl_dg_archive_events_v2 FOR INSERT TO ttl_app_runtime
  WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
  );

REVOKE ALL ON TABLE public.ttl_dg_archives_v2,public.ttl_dg_archive_events_v2 FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_archive_insert_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_archive_update_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_reject_archive_event_mutation_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_archive_event_insert_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_archive_insert_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_archive_update_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_reject_archive_event_mutation_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_archive_event_insert_v2() TO ttl_app_runtime;
GRANT SELECT,INSERT ON TABLE public.ttl_dg_archives_v2 TO ttl_app_runtime;
GRANT UPDATE (
  archive_status,archive_manifest_artifact_id,archive_manifest_artifact_version,
  archive_manifest_sha256,archive_manifest_registered_at,last_inventory_run_id,
  inventory_consistency,verified_at,updated_by_user_id,updated_at,version
) ON TABLE public.ttl_dg_archives_v2 TO ttl_app_runtime;
GRANT SELECT,INSERT ON TABLE public.ttl_dg_archive_events_v2 TO ttl_app_runtime;

COMMENT ON TABLE public.ttl_dg_archives_v2 IS
  'DG-09 record-level archival register. Each archive pins one current expired DG-07 evaluation to one exact immutable AIV2/B2 object version and a separately registered signed archive manifest. Best-effort inventory is never elevated to VERIFIED.';
COMMENT ON TABLE public.ttl_dg_archive_events_v2 IS
  'DG-09 immutable, workspace-scoped, hash-chained archive execution and reconciliation receipts.';

COMMIT;
