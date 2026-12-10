-- IIS-08-03 shared artifact-integrity linkage.
-- Additive only: preserves every historical IIS report artifact row and existing control.
BEGIN;
SET LOCAL search_path TO public;
SET LOCAL lock_timeout TO '5s';
SET LOCAL statement_timeout TO '45s';

DO $guard$
DECLARE
    v_table_oid oid;
    v_event_oid oid;
    v_integrity_oid oid;
    v_component_oid oid;
    v_integrity_event_oid oid;
    v_signing_key_oid oid;
BEGIN
    v_table_oid := to_regclass('public.ttl_iis_report_artifacts_v2');
    v_event_oid := to_regclass('public.ttl_investigation_events_v2');
    v_integrity_oid := to_regclass('public.ttl_artifact_integrity_records_v2');
    v_component_oid := to_regclass('public.ttl_artifact_integrity_components_v2');
    v_integrity_event_oid := to_regclass('public.ttl_artifact_integrity_events_v2');
    v_signing_key_oid := to_regclass('public.ttl_artifact_integrity_signing_keys_v2');
    IF v_table_oid IS NULL THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_PRECONDITION: IIS report artifact table is missing';
    END IF;
    IF v_event_oid IS NULL THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_PRECONDITION: IIS case event table is missing';
    END IF;
    IF v_integrity_oid IS NULL OR v_component_oid IS NULL OR v_integrity_event_oid IS NULL OR v_signing_key_oid IS NULL THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_PRECONDITION: one or more Batch 1 integrity tables are missing';
    END IF;
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_DATABASE: execute against neondb';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_ROLE: execute as neondb_owner';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_RUNTIME_ROLE: ttl_app_runtime must exist without superuser or BYPASSRLS';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE c.oid=v_table_oid AND n.nspname='public' AND c.relrowsecurity
          AND pg_get_userbyid(c.relowner)='neondb_owner'
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_IIS_RLS: IIS artifact table must remain neondb_owner-owned with RLS enabled';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE c.oid=v_event_oid AND n.nspname='public' AND c.relrowsecurity
          AND pg_get_userbyid(c.relowner)='neondb_owner'
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_EVENT_RLS: IIS case event table must remain neondb_owner-owned with RLS enabled';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM unnest(ARRAY[v_integrity_oid,v_component_oid,v_integrity_event_oid,v_signing_key_oid]) AS target(oid)
        LEFT JOIN pg_class c ON c.oid=target.oid
        WHERE c.oid IS NULL OR NOT c.relrowsecurity OR NOT c.relforcerowsecurity
           OR pg_get_userbyid(c.relowner) <> 'neondb_owner'
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_REGISTRY_RLS: all Batch 1 tables must retain FORCE RLS and neondb_owner ownership';
    END IF;

    -- Match the current IIS runtime ACL model. The API role inserts through the
    -- existing workspace-scoped RLS policy; this migration adds no table grants.
    IF NOT has_table_privilege('ttl_app_runtime', v_table_oid, 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', v_table_oid, 'INSERT')
       OR has_table_privilege('ttl_app_runtime', v_table_oid, 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', v_table_oid, 'DELETE')
       OR has_table_privilege('ttl_app_runtime', v_table_oid, 'TRUNCATE') THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_IIS_ACL: expected API SELECT/INSERT only on IIS artifact table; no UPDATE/DELETE/TRUNCATE';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime', v_event_oid, 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', v_event_oid, 'INSERT') THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_EVENT_ACL: runtime SELECT/INSERT on case event table is required';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime', v_integrity_oid, 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', v_integrity_oid, 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', v_component_oid, 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', v_integrity_event_oid, 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', v_signing_key_oid, 'SELECT') THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_SHARED_ACL: Batch 1 runtime SELECT/INSERT privileges are incomplete';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public' AND p.tablename='ttl_iis_report_artifacts_v2'
          AND 'ttl_app_runtime'=ANY(p.roles) AND p.cmd IN ('INSERT','ALL')
          AND position('ttl.workspace_id' IN coalesce(p.with_check,'')) > 0
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public' AND p.tablename='ttl_iis_report_artifacts_v2'
          AND 'ttl_app_runtime'=ANY(p.roles) AND p.cmd IN ('SELECT','ALL')
          AND position('ttl.workspace_id' IN coalesce(p.qual,'')) > 0
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_IIS_POLICY: workspace-scoped INSERT and SELECT policies are required';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public' AND p.tablename='ttl_iis_report_artifacts_v2'
          AND ('ttl_app_runtime'=ANY(p.roles) OR 'public'=ANY(p.roles))
          AND p.cmd IN ('INSERT','ALL')
          AND position('ttl.workspace_id' IN coalesce(p.with_check,'')) = 0
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_IIS_POLICY: an applicable unscoped INSERT/ALL policy exists';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public' AND p.tablename='ttl_iis_report_artifacts_v2'
          AND ('ttl_app_runtime'=ANY(p.roles) OR 'public'=ANY(p.roles))
          AND p.cmd IN ('SELECT','ALL')
          AND position('ttl.workspace_id' IN coalesce(p.qual,'')) = 0
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_IIS_POLICY: an applicable unscoped SELECT/ALL policy exists';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public' AND p.tablename='ttl_investigation_events_v2'
          AND 'ttl_app_runtime'=ANY(p.roles) AND p.cmd IN ('INSERT','ALL')
          AND position('ttl.workspace_id' IN coalesce(p.with_check,'')) > 0
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public' AND p.tablename='ttl_investigation_events_v2'
          AND 'ttl_app_runtime'=ANY(p.roles) AND p.cmd IN ('SELECT','ALL')
          AND position('ttl.workspace_id' IN coalesce(p.qual,'')) > 0
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_EVENT_POLICY: workspace-scoped case-event INSERT and SELECT are required';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public' AND p.tablename='ttl_investigation_events_v2'
          AND ('ttl_app_runtime'=ANY(p.roles) OR 'public'=ANY(p.roles))
          AND p.cmd IN ('INSERT','ALL')
          AND position('ttl.workspace_id' IN coalesce(p.with_check,'')) = 0
    ) OR EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public' AND p.tablename='ttl_investigation_events_v2'
          AND ('ttl_app_runtime'=ANY(p.roles) OR 'public'=ANY(p.roles))
          AND p.cmd IN ('SELECT','ALL')
          AND position('ttl.workspace_id' IN coalesce(p.qual,'')) = 0
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_EVENT_POLICY: an applicable unscoped case-event policy exists';
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_iis_report_artifacts_v2'
          AND column_name IN (
              'integrity_artifact_id','integrity_artifact_version',
              'integrity_manifest_sha256','integrity_signing_key_id'
          )
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_COLUMN_COLLISION: refusing to replace an existing column';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid=v_table_oid
          AND conname IN ('ck_iis0803_artifact_integrity_link_v2','fk_iis0803_artifact_integrity_record_v2')
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_CONSTRAINT_COLLISION: refusing to replace an existing constraint';
    END IF;
    IF to_regclass('public.uq_iis0803_artifact_integrity_record_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_INDEX_COLLISION: refusing to replace an existing index';
    END IF;
    IF to_regprocedure('public.ttl_iis0803_validate_artifact_integrity_link_v2()') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_FUNCTION_COLLISION: refusing to replace an existing function';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid=v_table_oid AND tgname='trg_iis0803_validate_artifact_integrity_link_v2'
          AND NOT tgisinternal
    ) THEN
        RAISE EXCEPTION 'TTL_IIS_ARTIFACT_INTEGRITY_TRIGGER_COLLISION: refusing to replace an existing trigger';
    END IF;
END
$guard$;

ALTER TABLE public.ttl_iis_report_artifacts_v2
    ADD COLUMN integrity_artifact_id UUID,
    ADD COLUMN integrity_artifact_version INTEGER,
    ADD COLUMN integrity_manifest_sha256 CHAR(64),
    ADD COLUMN integrity_signing_key_id VARCHAR(96);

ALTER TABLE public.ttl_iis_report_artifacts_v2
    ADD CONSTRAINT ck_iis0803_artifact_integrity_link_v2 CHECK (
        (
            integrity_artifact_id IS NULL
            AND integrity_artifact_version IS NULL
            AND integrity_manifest_sha256 IS NULL
            AND integrity_signing_key_id IS NULL
        )
        OR
        (
            integrity_artifact_id IS NOT NULL
            AND integrity_artifact_version IS NOT NULL
            AND integrity_artifact_version = version_number
            AND integrity_artifact_version >= 1
            AND integrity_manifest_sha256 IS NOT NULL
            AND integrity_manifest_sha256 ~ '^[0-9a-f]{64}$'
            AND integrity_signing_key_id IS NOT NULL
            AND length(btrim(integrity_signing_key_id)) BETWEEN 1 AND 96
        )
    );

ALTER TABLE public.ttl_iis_report_artifacts_v2
    ADD CONSTRAINT fk_iis0803_artifact_integrity_record_v2
    FOREIGN KEY (workspace_id, integrity_artifact_id, integrity_artifact_version)
    REFERENCES public.ttl_artifact_integrity_records_v2 (workspace_id, artifact_id, artifact_version)
    ON DELETE RESTRICT;

CREATE UNIQUE INDEX uq_iis0803_artifact_integrity_record_v2
    ON public.ttl_iis_report_artifacts_v2(workspace_id, integrity_artifact_id, integrity_artifact_version)
    WHERE integrity_artifact_id IS NOT NULL;

CREATE FUNCTION public.ttl_iis0803_validate_artifact_integrity_link_v2() RETURNS TRIGGER AS $$
DECLARE v_record public.ttl_artifact_integrity_records_v2%ROWTYPE;
BEGIN
    -- Historical/legacy artifacts remain valid with all four link fields NULL.
    IF NEW.integrity_artifact_id IS NULL THEN
        RETURN NEW;
    END IF;

    SELECT * INTO v_record
      FROM public.ttl_artifact_integrity_records_v2
     WHERE workspace_id=NEW.workspace_id
       AND artifact_id=NEW.integrity_artifact_id
       AND artifact_version=NEW.integrity_artifact_version;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'IIS_ARTIFACT_INTEGRITY_LINK_MISSING: shared artifact record does not exist in this workspace';
    END IF;
    IF v_record.producer_domain IS DISTINCT FROM 'INSTITUTIONAL_INVESTIGATION'
       OR v_record.producer_kind IS DISTINCT FROM 'IIS_REPORT_PDF'
       OR v_record.producer_artifact_ref IS DISTINCT FROM NEW.artifact_id
       OR v_record.producer_version IS DISTINCT FROM 'IIS-08-03/1.0.0'
       OR v_record.artifact_role IS DISTINCT FROM 'IIS_INTERNAL_REVIEW_REPORT'
       OR v_record.artifact_version IS DISTINCT FROM NEW.version_number
       OR v_record.actor_user_id::text IS DISTINCT FROM NEW.created_by_user_id::text
       OR v_record.file_name IS DISTINCT FROM NEW.file_name
       OR v_record.media_type IS DISTINCT FROM NEW.media_type
       OR v_record.classification IS DISTINCT FROM NEW.classification
       OR v_record.byte_length IS DISTINCT FROM NEW.byte_length
       OR v_record.content_sha256 IS DISTINCT FROM NEW.content_sha256
       OR v_record.producer_metadata_json->>'iis_investigation_id' IS DISTINCT FROM NEW.investigation_id
       OR v_record.producer_metadata_json->>'iis_report_id' IS DISTINCT FROM NEW.report_id
       OR (v_record.producer_metadata_json->>'iis_version_number')::integer IS DISTINCT FROM NEW.version_number
       OR v_record.producer_metadata_json->>'iis_document_id' IS DISTINCT FROM NEW.document_id
       OR v_record.producer_metadata_json->>'iis_document_sha256' IS DISTINCT FROM NEW.document_sha256
       OR v_record.producer_metadata_json->>'iis_contract_hash' IS DISTINCT FROM NEW.contract_hash
       OR v_record.producer_metadata_json->>'iis_source_snapshot_sha256' IS DISTINCT FROM NEW.source_snapshot_sha256
       OR v_record.producer_metadata_json->>'iis_audience' IS DISTINCT FROM NEW.audience
       OR v_record.producer_metadata_json->>'iis_disclosure_layer' IS DISTINCT FROM NEW.disclosure_layer
       OR v_record.producer_metadata_json->>'iis_artifact_status' IS DISTINCT FROM NEW.artifact_status
       OR v_record.manifest_sha256 IS DISTINCT FROM NEW.integrity_manifest_sha256
       OR v_record.signing_key_id IS DISTINCT FROM NEW.integrity_signing_key_id
       OR v_record.storage_immutable IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'IIS_ARTIFACT_INTEGRITY_LINK_MISMATCH: shared signed record does not bind to the exact IIS PDF artifact';
    END IF;
    -- The pre-existing deferred IIS event-pair trigger checks the domain
    -- artifact identity/content fields. This additional check binds the four
    -- new integrity references to that same append-only event in this transaction.
    IF NOT EXISTS (
        SELECT 1
        FROM public.ttl_investigation_events_v2 e
        WHERE e.workspace_id=NEW.workspace_id
          AND e.investigation_id=NEW.investigation_id
          AND e.aggregate_type='CASE'
          AND e.aggregate_id=NEW.investigation_id
          AND e.event_type='INVESTIGATION_REPORT_ARTIFACT_RENDERED'
          AND e.actor_id=NEW.created_by_user_id
          AND e.payload_json->>'artifact_id'=NEW.artifact_id
          AND e.payload_json->>'integrity_artifact_id'=NEW.integrity_artifact_id::text
          AND e.payload_json->>'integrity_artifact_version'=NEW.integrity_artifact_version::text
          AND e.payload_json->>'integrity_manifest_sha256'=NEW.integrity_manifest_sha256
          AND e.payload_json->>'integrity_signing_key_id'=NEW.integrity_signing_key_id
    ) THEN
        RAISE EXCEPTION 'IIS_ARTIFACT_INTEGRITY_EVENT_LINK_MISMATCH: artifact event does not bind to the exact shared integrity record';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY INVOKER SET search_path TO 'pg_catalog', 'public';

CREATE TRIGGER trg_iis0803_validate_artifact_integrity_link_v2
    BEFORE INSERT ON public.ttl_iis_report_artifacts_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_iis0803_validate_artifact_integrity_link_v2();

COMMENT ON COLUMN public.ttl_iis_report_artifacts_v2.integrity_artifact_id IS
    'Nullable for historical legacy artifacts; new IIS PDFs in integrity ENFORCE mode link to the shared immutable artifact record.';
COMMENT ON COLUMN public.ttl_iis_report_artifacts_v2.integrity_manifest_sha256 IS
    'SHA-256 of the canonical signed shared artifact manifest; never a QR locator or public URL.';

COMMIT;
