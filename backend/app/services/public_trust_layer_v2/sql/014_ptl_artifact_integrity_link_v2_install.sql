-- PTL V2 shared artifact-integrity linkage — ADDITIVE INSTALL
-- Execute only on ttl-02b04a-notifications-acceptance / neondb / neondb_owner.
-- No grants, RLS policies, publication permissions or existing artifact rows are changed.
BEGIN;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';

DO $preflight$
DECLARE
    v_relrowsecurity boolean;
    v_audit_rls boolean;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'STOP: execute PTL artifact-integrity migration as neondb_owner on neondb';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls AND NOT rolinherit) THEN
        RAISE EXCEPTION 'STOP: ttl_app_runtime role attributes do not match the expected restricted role';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_auth_members am
          JOIN pg_roles member_role ON member_role.oid = am.member
         WHERE member_role.rolname = 'ttl_app_runtime'
    ) THEN
        RAISE EXCEPTION 'STOP: ttl_app_runtime has an unexpected inherited/direct role membership';
    END IF;
    IF to_regclass('public.ttl_ptl_artifacts_v2') IS NULL
       OR to_regclass('public.audit_events') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_components_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_events_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_signing_keys_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_signing_key_events_v2') IS NULL THEN
        RAISE EXCEPTION 'STOP: PTL, audit or shared artifact-integrity foundation table is missing';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'ttl_ptl_artifacts_v2'
          AND column_name IN ('integrity_artifact_id','integrity_artifact_version','integrity_manifest_sha256','integrity_signing_key_id')
    ) THEN
        RAISE EXCEPTION 'STOP: one or more PTL integrity-link columns already exist; inspect the partial schema before retrying';
    END IF;
    IF to_regprocedure('public.ttl_ptl_validate_artifact_integrity_link_v2()') IS NOT NULL
       OR to_regprocedure('public.ttl_ptl_reject_artifact_integrity_link_update_v2()') IS NOT NULL
       OR EXISTS (SELECT 1 FROM pg_constraint WHERE conname IN ('ck_ttl_ptl_artifact_integrity_link_v2','fk_ttl_ptl_artifact_integrity_record_v2'))
       OR EXISTS (SELECT 1 FROM pg_class WHERE relname = 'uq_ttl_ptl_artifact_integrity_record_v2')
       OR EXISTS (SELECT 1 FROM pg_trigger WHERE tgname IN ('trg_ttl_ptl_validate_artifact_integrity_link_v2','trg_ttl_ptl_integrity_link_immutable_v2')) THEN
        RAISE EXCEPTION 'STOP: PTL artifact-integrity database object name collision detected';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_artifacts_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_artifacts_v2', 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.audit_events', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.audit_events', 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_components_v2', 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_events_v2', 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_keys_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_key_events_v2', 'SELECT') THEN
        RAISE EXCEPTION 'STOP: existing runtime ACLs are insufficient for PTL plus shared integrity registration; this migration will not add grants';
    END IF;
    SELECT c.relrowsecurity INTO v_relrowsecurity
    FROM pg_class c WHERE c.oid = 'public.ttl_ptl_artifacts_v2'::regclass;
    SELECT c.relrowsecurity INTO v_audit_rls
    FROM pg_class c WHERE c.oid = 'public.audit_events'::regclass;
    IF v_relrowsecurity IS DISTINCT FROM TRUE OR v_audit_rls IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'STOP: required existing RLS is not enabled on PTL artifacts or audit events';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_class c
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relname IN (
               'ttl_artifact_integrity_records_v2',
               'ttl_artifact_integrity_components_v2',
               'ttl_artifact_integrity_events_v2',
               'ttl_artifact_integrity_signing_keys_v2',
               'ttl_artifact_integrity_signing_key_events_v2'
           )
           AND (c.relrowsecurity IS DISTINCT FROM TRUE OR c.relforcerowsecurity IS DISTINCT FROM TRUE)
    ) THEN
        RAISE EXCEPTION 'STOP: shared artifact-integrity foundation must retain ENABLE and FORCE ROW LEVEL SECURITY on all five tables';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname = 'public' AND p.tablename = 'ttl_ptl_artifacts_v2'
          AND 'ttl_app_runtime' = ANY(p.roles) AND p.cmd = 'SELECT'
          AND lower(coalesce(p.qual,'')) LIKE '%ttl.workspace_id%'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname = 'public' AND p.tablename = 'ttl_ptl_artifacts_v2'
          AND 'ttl_app_runtime' = ANY(p.roles) AND p.cmd = 'INSERT'
          AND lower(coalesce(p.with_check,'')) LIKE '%ttl.workspace_id%'
    ) THEN
        RAISE EXCEPTION 'STOP: PTL artifact workspace-scoped SELECT/INSERT RLS policies are missing';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname = 'public' AND p.tablename = 'audit_events'
          AND 'ttl_app_runtime' = ANY(p.roles) AND p.cmd = 'SELECT'
          AND lower(coalesce(p.qual,'')) LIKE '%ttl.workspace_id%'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname = 'public' AND p.tablename = 'audit_events'
          AND 'ttl_app_runtime' = ANY(p.roles) AND p.cmd = 'INSERT'
          AND lower(coalesce(p.with_check,'')) LIKE '%ttl.workspace_id%'
    ) THEN
        RAISE EXCEPTION 'STOP: audit_events workspace-scoped SELECT/INSERT RLS policies are missing';
    END IF;
    IF (SELECT data_type FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_ptl_artifacts_v2' AND column_name='workspace_id') <> 'integer'
       OR (SELECT udt_name FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_ptl_artifacts_v2' AND column_name='artifact_id') <> 'uuid'
       OR (SELECT data_type FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_ptl_artifacts_v2' AND column_name='artifact_version') <> 'integer'
       OR (SELECT data_type FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_ptl_artifacts_v2' AND column_name='created_by_user_id') <> 'integer'
       OR (SELECT data_type FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_artifact_integrity_records_v2' AND column_name='workspace_id') <> 'integer'
       OR (SELECT udt_name FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_artifact_integrity_records_v2' AND column_name='artifact_id') <> 'uuid'
       OR (SELECT data_type FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_artifact_integrity_records_v2' AND column_name='artifact_version') <> 'integer' THEN
        RAISE EXCEPTION 'STOP: PTL/shared integrity key column types do not match the expected composite foreign key';
    END IF;
    RAISE NOTICE 'PREFLIGHT PASS: acceptance database, roles, PTL/audit workspace RLS and ACLs, shared foundation and object-name guards verified';
END
$preflight$;

ALTER TABLE public.ttl_ptl_artifacts_v2
    ADD COLUMN integrity_artifact_id UUID,
    ADD COLUMN integrity_artifact_version INTEGER,
    ADD COLUMN integrity_manifest_sha256 CHAR(64),
    ADD COLUMN integrity_signing_key_id VARCHAR(96);

ALTER TABLE public.ttl_ptl_artifacts_v2
    ADD CONSTRAINT ck_ttl_ptl_artifact_integrity_link_v2
    CHECK (
        (integrity_artifact_id IS NULL
         AND integrity_artifact_version IS NULL
         AND integrity_manifest_sha256 IS NULL
         AND integrity_signing_key_id IS NULL)
        OR
        (integrity_artifact_id IS NOT NULL
         AND integrity_artifact_version IS NOT NULL
         AND integrity_artifact_version = artifact_version
         AND integrity_artifact_version >= 1
         AND integrity_manifest_sha256 IS NOT NULL
         AND btrim(integrity_manifest_sha256) ~ '^[0-9a-f]{64}$'
         AND integrity_signing_key_id IS NOT NULL
         AND length(btrim(integrity_signing_key_id)) BETWEEN 1 AND 96)
    );

ALTER TABLE public.ttl_ptl_artifacts_v2
    ADD CONSTRAINT fk_ttl_ptl_artifact_integrity_record_v2
    FOREIGN KEY (workspace_id, integrity_artifact_id, integrity_artifact_version)
    REFERENCES public.ttl_artifact_integrity_records_v2(workspace_id, artifact_id, artifact_version)
    ON DELETE RESTRICT;

CREATE UNIQUE INDEX uq_ttl_ptl_artifact_integrity_record_v2
    ON public.ttl_ptl_artifacts_v2(workspace_id, integrity_artifact_id, integrity_artifact_version)
    WHERE integrity_artifact_id IS NOT NULL;

CREATE FUNCTION public.ttl_ptl_validate_artifact_integrity_link_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $function$
DECLARE
    v_manifest_sha256 text;
    v_signing_key_id text;
    v_content_sha256 text;
    v_byte_length bigint;
    v_storage_key text;
    v_actor_user_id integer;
    v_expected_event_type text;
BEGIN
    IF NEW.integrity_artifact_id IS NULL
       AND NEW.integrity_artifact_version IS NULL
       AND NEW.integrity_manifest_sha256 IS NULL
       AND NEW.integrity_signing_key_id IS NULL THEN
        RETURN NEW;
    END IF;

    IF NEW.integrity_artifact_id IS NULL
       OR NEW.integrity_artifact_version IS NULL
       OR NEW.integrity_manifest_sha256 IS NULL
       OR NEW.integrity_signing_key_id IS NULL THEN
        RAISE EXCEPTION 'PTL artifact integrity link must be entirely NULL or entirely populated'
            USING ERRCODE = '23514';
    END IF;

    SELECT r.manifest_sha256, r.signing_key_id, r.content_sha256,
           r.byte_length, r.storage_key, r.actor_user_id
      INTO v_manifest_sha256, v_signing_key_id, v_content_sha256,
           v_byte_length, v_storage_key, v_actor_user_id
      FROM public.ttl_artifact_integrity_records_v2 r
     WHERE r.workspace_id = NEW.workspace_id
       AND r.artifact_id = NEW.integrity_artifact_id
       AND r.artifact_version = NEW.integrity_artifact_version
       AND r.producer_domain = 'PUBLIC_TRUST_LAYER'
       AND r.producer_kind = NEW.artifact_type
       AND r.producer_artifact_ref = NEW.artifact_id::text
       AND r.producer_version = 'PTL_ARTIFACT_SERVICE/1.0.0'
       AND r.artifact_role = 'PTL_INTERNAL_ARTIFACT'
       AND r.classification = NEW.classification
       AND r.file_name = NEW.file_name
       AND r.media_type = NEW.media_type
       AND r.content_sha256 = btrim(NEW.content_sha256)
       AND r.byte_length = NEW.byte_length
       AND r.actor_user_id = NEW.created_by_user_id
       AND r.storage_immutable IS TRUE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'PTL integrity link does not resolve to the exact workspace/actor/type/final-byte shared record'
            USING ERRCODE = '23503';
    END IF;

    IF btrim(v_manifest_sha256) <> btrim(NEW.integrity_manifest_sha256)
       OR v_signing_key_id <> NEW.integrity_signing_key_id
       OR v_storage_key <> format('workspaces/%s/original/sha256/%s/%s', NEW.workspace_id, left(btrim(v_content_sha256), 2), btrim(v_content_sha256))
       OR left(NEW.storage_key, 8) <> 'ttlcas1-' THEN
        RAISE EXCEPTION 'PTL integrity manifest, signing key or immutable storage reference does not match the shared record'
            USING ERRCODE = '23514';
    END IF;

    v_expected_event_type := 'PTL_' || NEW.artifact_type || '_GENERATED';
    IF NOT EXISTS (
        SELECT 1
          FROM public.audit_events a
         WHERE a.workspace_id = NEW.workspace_id::text
           AND a.actor_id = NEW.created_by_user_id::text
           AND a.entity_type = 'PTL_ARTIFACT'
           AND a.entity_id = NEW.artifact_id::text || ':v' || NEW.artifact_version::text
           AND a.event_type = v_expected_event_type
           AND a.new_state IS NOT NULL
           AND (a.new_state::jsonb ->> 'artifact_version') = NEW.artifact_version::text
           AND (a.new_state::jsonb ->> 'publication_authorized') = 'false'
           AND (a.new_state::jsonb ->> 'external_access_enabled') = 'false'
           AND (a.new_state::jsonb ->> 'integrity_artifact_id') = NEW.integrity_artifact_id::text
           AND (a.new_state::jsonb ->> 'integrity_artifact_version') = NEW.integrity_artifact_version::text
           AND (a.new_state::jsonb ->> 'integrity_manifest_sha256') = btrim(NEW.integrity_manifest_sha256)
           AND (a.new_state::jsonb ->> 'integrity_signing_key_id') = NEW.integrity_signing_key_id
    ) THEN
        RAISE EXCEPTION 'PTL integrity link lacks its exact same-transaction generated-artifact audit event'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END
$function$;

CREATE CONSTRAINT TRIGGER trg_ttl_ptl_validate_artifact_integrity_link_v2
AFTER INSERT ON public.ttl_ptl_artifacts_v2
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION public.ttl_ptl_validate_artifact_integrity_link_v2();

CREATE FUNCTION public.ttl_ptl_reject_artifact_integrity_link_update_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $function$
BEGIN
    IF OLD.integrity_artifact_id IS DISTINCT FROM NEW.integrity_artifact_id
       OR OLD.integrity_artifact_version IS DISTINCT FROM NEW.integrity_artifact_version
       OR OLD.integrity_manifest_sha256 IS DISTINCT FROM NEW.integrity_manifest_sha256
       OR OLD.integrity_signing_key_id IS DISTINCT FROM NEW.integrity_signing_key_id THEN
        RAISE EXCEPTION 'PTL artifact integrity linkage is immutable; create a new artifact version instead'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$function$;

CREATE TRIGGER trg_ttl_ptl_integrity_link_immutable_v2
BEFORE UPDATE ON public.ttl_ptl_artifacts_v2
FOR EACH ROW
EXECUTE FUNCTION public.ttl_ptl_reject_artifact_integrity_link_update_v2();

-- No database privileges or RLS policies/settings are changed by this migration.
COMMIT;

SELECT 'PTL_ARTIFACT_INTEGRITY_LINK_INSTALL_COMMITTED' AS installation_result;
