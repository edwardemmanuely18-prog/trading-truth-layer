-- TTL Public Report Verification V2 — ADDITIVE INSTALL
-- Execute manually only after 00_preflight passes, on notifications_acceptance.
-- V1 report registry/routes/data are not referenced or modified.
-- This install creates a separate report identity registry over existing AIV2 records.

BEGIN;

DO $install_guard$
DECLARE
    v_branch text;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_INSTALL_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf' THEN
        RAISE EXCEPTION 'TTL_PRV2_INSTALL_WRONG_NEON_BRANCH';
    END IF;
    IF to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_events_v2') IS NULL
       OR to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_INSTALL_AIV2_FOUNDATION_MISSING';
    END IF;
    IF to_regclass('public.ttl_public_report_registry_v2') IS NOT NULL
       OR to_regclass('public.ttl_public_report_registry_events_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_INSTALL_TABLE_COLLISION';
    END IF;

    IF to_regprocedure('public.ttl_prv2_validate_report_artifact_link()') IS NOT NULL
       OR to_regprocedure('public.ttl_prv2_validate_report_event()') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_INSTALL_FUNCTION_COLLISION';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname='ttl_app_runtime' AND (rolsuper OR rolbypassrls)
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_INSTALL_RUNTIME_ROLE_BYPASSES_RLS';
    END IF;
END
$install_guard$;

CREATE TABLE public.ttl_public_report_registry_v2 (
    workspace_id INTEGER NOT NULL,
    report_id VARCHAR(37) NOT NULL,
    report_series_id UUID NOT NULL,
    report_type VARCHAR(64) NOT NULL,
    report_title VARCHAR(240) NOT NULL,
    report_version INTEGER NOT NULL,
    public_summary VARCHAR(4000) NOT NULL,
    disclosure_mode VARCHAR(24) NOT NULL,
    source_classification VARCHAR(16) NOT NULL,
    integrity_artifact_id UUID NOT NULL,
    integrity_artifact_version INTEGER NOT NULL,
    integrity_manifest_sha256 CHAR(64) NOT NULL,
    source_producer_domain VARCHAR(96) NOT NULL,
    source_producer_kind VARCHAR(96) NOT NULL,
    source_producer_artifact_ref VARCHAR(256) NOT NULL,
    source_producer_version VARCHAR(128) NOT NULL,
    source_artifact_role VARCHAR(64) NOT NULL,
    created_by_user_id INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_public_report_registry_v2
        PRIMARY KEY (workspace_id, report_id),
    CONSTRAINT uq_ttl_public_report_registry_report_id_v2
        UNIQUE (report_id),
    CONSTRAINT uq_ttl_public_report_registry_series_version_v2
        UNIQUE (workspace_id, report_series_id, report_version),
    CONSTRAINT fk_ttl_public_report_registry_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_public_report_registry_actor_v2
        FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_public_report_registry_aiv2_artifact_v2
        FOREIGN KEY (workspace_id, integrity_artifact_id, integrity_artifact_version)
        REFERENCES public.ttl_artifact_integrity_records_v2(workspace_id, artifact_id, artifact_version)
        ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_public_report_registry_aiv2_identity_v2
        UNIQUE (workspace_id, integrity_artifact_id, integrity_artifact_version),
    CONSTRAINT ck_ttl_public_report_registry_report_id_v2
        CHECK (report_id ~ '^RPT2-[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}$'),
    CONSTRAINT ck_ttl_public_report_registry_series_version_v2
        CHECK (report_version >= 1 AND integrity_artifact_version >= 1),
    CONSTRAINT ck_ttl_public_report_registry_type_v2
        CHECK (report_type ~ '^[A-Z][A-Z0-9_]{1,63}$'),
    CONSTRAINT ck_ttl_public_report_registry_title_v2
        CHECK (length(btrim(report_title)) BETWEEN 1 AND 240),
    CONSTRAINT ck_ttl_public_report_registry_summary_v2
        CHECK (length(btrim(public_summary)) BETWEEN 1 AND 4000),
    CONSTRAINT ck_ttl_public_report_registry_disclosure_v2
        CHECK (disclosure_mode IN ('SUMMARY_ONLY', 'REDACTED_SUMMARY')),
    CONSTRAINT ck_ttl_public_report_registry_classification_v2
        CHECK (source_classification IN ('INTERNAL', 'CONFIDENTIAL', 'RESTRICTED')),
    CONSTRAINT ck_ttl_public_report_registry_hash_v2
        CHECK (integrity_manifest_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_public_report_registry_source_identity_v2
        CHECK (
            length(btrim(source_producer_domain)) BETWEEN 1 AND 96
            AND length(btrim(source_producer_kind)) BETWEEN 1 AND 96
            AND length(btrim(source_producer_artifact_ref)) BETWEEN 1 AND 256
            AND length(btrim(source_producer_version)) BETWEEN 1 AND 128
            AND length(btrim(source_artifact_role)) BETWEEN 1 AND 64
        )
);

CREATE INDEX ix_ttl_public_report_registry_series_v2
    ON public.ttl_public_report_registry_v2(workspace_id, report_series_id, report_version DESC);
CREATE INDEX ix_ttl_public_report_registry_aiv2_v2
    ON public.ttl_public_report_registry_v2(workspace_id, integrity_artifact_id, integrity_artifact_version);

CREATE TABLE public.ttl_public_report_registry_events_v2 (
    workspace_id INTEGER NOT NULL,
    event_id UUID NOT NULL DEFAULT gen_random_uuid(),
    report_id VARCHAR(37) NOT NULL,
    event_type VARCHAR(16) NOT NULL,
    reason VARCHAR(500) NOT NULL,
    publication_authorization_ref VARCHAR(160),
    actor_user_id INTEGER NOT NULL,
    event_sha256 CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_public_report_registry_events_v2
        PRIMARY KEY (workspace_id, event_id),
    CONSTRAINT fk_ttl_public_report_registry_event_report_v2
        FOREIGN KEY (workspace_id, report_id)
        REFERENCES public.ttl_public_report_registry_v2(workspace_id, report_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_public_report_registry_event_actor_v2
        FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_public_report_registry_event_type_v2
        CHECK (event_type IN ('REGISTERED', 'PUBLISHED', 'REVOKED')),
    CONSTRAINT ck_ttl_public_report_registry_event_reason_v2
        CHECK (length(btrim(reason)) BETWEEN 1 AND 500),
    CONSTRAINT ck_ttl_public_report_registry_event_authorization_v2
        CHECK (
            (event_type = 'PUBLISHED' AND length(btrim(publication_authorization_ref)) BETWEEN 1 AND 160)
            OR (event_type <> 'PUBLISHED' AND publication_authorization_ref IS NULL)
        ),
    CONSTRAINT ck_ttl_public_report_registry_event_hash_v2
        CHECK (event_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX ix_ttl_public_report_registry_events_report_v2
    ON public.ttl_public_report_registry_events_v2(workspace_id, report_id, created_at, event_id);
CREATE UNIQUE INDEX uq_ttl_public_report_registry_registered_event_v2
    ON public.ttl_public_report_registry_events_v2(workspace_id, report_id)
    WHERE event_type = 'REGISTERED';
CREATE UNIQUE INDEX uq_ttl_public_report_registry_published_event_v2
    ON public.ttl_public_report_registry_events_v2(workspace_id, report_id)
    WHERE event_type = 'PUBLISHED';
CREATE UNIQUE INDEX uq_ttl_public_report_registry_revoked_event_v2
    ON public.ttl_public_report_registry_events_v2(workspace_id, report_id)
    WHERE event_type = 'REVOKED';

ALTER TABLE public.ttl_public_report_registry_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_public_report_registry_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_public_report_registry_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_public_report_registry_events_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_prv2_registry_workspace_select
ON public.ttl_public_report_registry_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_prv2_registry_workspace_insert
ON public.ttl_public_report_registry_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_prv2_registry_public_select
ON public.ttl_public_report_registry_v2 FOR SELECT TO ttl_app_runtime
USING (
    report_id = NULLIF(current_setting('ttl.public_report_verification_id', true), '')
    AND EXISTS (
        SELECT 1 FROM public.ttl_public_report_registry_events_v2 AS e
        WHERE e.workspace_id = ttl_public_report_registry_v2.workspace_id
          AND e.report_id = ttl_public_report_registry_v2.report_id
          AND e.event_type = 'PUBLISHED'
    )
    AND NOT EXISTS (
        SELECT 1 FROM public.ttl_public_report_registry_events_v2 AS e
        WHERE e.workspace_id = ttl_public_report_registry_v2.workspace_id
          AND e.report_id = ttl_public_report_registry_v2.report_id
          AND e.event_type = 'REVOKED'
    )
);

CREATE POLICY ttl_prv2_events_workspace_select
ON public.ttl_public_report_registry_events_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_prv2_events_workspace_insert
ON public.ttl_public_report_registry_events_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_prv2_events_public_select
ON public.ttl_public_report_registry_events_v2 FOR SELECT TO ttl_app_runtime
USING (
    report_id = NULLIF(current_setting('ttl.public_report_verification_id', true), '')
    AND event_type IN ('PUBLISHED', 'REVOKED')
);
-- Public capability: the exact RPT2 reference must resolve to an explicitly
-- published and non-revoked registry row before the linked AIV2 record is visible.
CREATE POLICY ttl_prv2_aiv2_records_public_select
ON public.ttl_artifact_integrity_records_v2 FOR SELECT TO ttl_app_runtime
USING (
    EXISTS (
        SELECT 1
        FROM public.ttl_public_report_registry_v2 AS r
        WHERE r.workspace_id = ttl_artifact_integrity_records_v2.workspace_id
          AND r.integrity_artifact_id = ttl_artifact_integrity_records_v2.artifact_id
          AND r.integrity_artifact_version = ttl_artifact_integrity_records_v2.artifact_version
          AND r.integrity_manifest_sha256 = ttl_artifact_integrity_records_v2.manifest_sha256
          AND r.report_id = NULLIF(current_setting('ttl.public_report_verification_id', true), '')
    )
);

CREATE POLICY ttl_prv2_aiv2_events_public_select
ON public.ttl_artifact_integrity_events_v2 FOR SELECT TO ttl_app_runtime
USING (
    EXISTS (
        SELECT 1
        FROM public.ttl_public_report_registry_v2 AS r
        WHERE r.workspace_id = ttl_artifact_integrity_events_v2.workspace_id
          AND r.integrity_artifact_id = ttl_artifact_integrity_events_v2.artifact_id
          AND r.integrity_artifact_version = ttl_artifact_integrity_events_v2.artifact_version
          AND r.report_id = NULLIF(current_setting('ttl.public_report_verification_id', true), '')
    )
    AND ttl_artifact_integrity_events_v2.event_type = 'REVOKED'
);

-- Enforce the registry-to-AIV2 identity link at the database boundary too.
CREATE FUNCTION public.ttl_prv2_validate_report_artifact_link()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
DECLARE
    v_record record;
BEGIN
    SELECT workspace_id, artifact_id, artifact_version, manifest_sha256,
           classification, producer_domain, producer_kind, producer_artifact_ref,
           producer_version, artifact_role
      INTO v_record
      FROM public.ttl_artifact_integrity_records_v2
     WHERE workspace_id = NEW.workspace_id
       AND artifact_id = NEW.integrity_artifact_id
       AND artifact_version = NEW.integrity_artifact_version;

    IF NOT FOUND
       OR v_record.manifest_sha256 <> NEW.integrity_manifest_sha256
       OR v_record.classification <> NEW.source_classification
       OR v_record.producer_domain <> NEW.source_producer_domain
       OR v_record.producer_kind <> NEW.source_producer_kind
       OR v_record.producer_artifact_ref <> NEW.source_producer_artifact_ref
       OR v_record.producer_version <> NEW.source_producer_version
       OR v_record.artifact_role <> NEW.source_artifact_role THEN
        RAISE EXCEPTION 'TTL_PRV2_AIV2_ARTIFACT_LINK_MISMATCH';
    END IF;
    RETURN NEW;
END;
$function$;
REVOKE ALL ON FUNCTION public.ttl_prv2_validate_report_artifact_link() FROM PUBLIC;

CREATE TRIGGER trg_ttl_public_report_registry_aiv2_link_v2
BEFORE INSERT ON public.ttl_public_report_registry_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_prv2_validate_report_artifact_link();

CREATE FUNCTION public.ttl_prv2_validate_report_event()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
DECLARE
    v_registered boolean;
    v_published boolean;
    v_revoked boolean;
    v_integrity_revoked boolean;
    v_artifact_id uuid;
    v_artifact_version integer;
BEGIN
    PERFORM pg_advisory_xact_lock(
        hashtextextended(
            'ttl.public_report_registry_v2:' || NEW.workspace_id::text || ':' || NEW.report_id,
            0
        )
    );

    SELECT
        EXISTS (SELECT 1 FROM public.ttl_public_report_registry_events_v2 e
                WHERE e.workspace_id = NEW.workspace_id AND e.report_id = NEW.report_id
                  AND e.event_type = 'REGISTERED'),
        EXISTS (SELECT 1 FROM public.ttl_public_report_registry_events_v2 e
                WHERE e.workspace_id = NEW.workspace_id AND e.report_id = NEW.report_id
                  AND e.event_type = 'PUBLISHED'),
        EXISTS (SELECT 1 FROM public.ttl_public_report_registry_events_v2 e
                WHERE e.workspace_id = NEW.workspace_id AND e.report_id = NEW.report_id
                  AND e.event_type = 'REVOKED')
      INTO v_registered, v_published, v_revoked;

    IF NEW.event_type = 'REGISTERED' THEN
        IF v_registered OR v_published OR v_revoked THEN
            RAISE EXCEPTION 'TTL_PRV2_REPORT_REGISTERED_EVENT_ORDER_INVALID';
        END IF;
    ELSIF NEW.event_type = 'PUBLISHED' THEN
        IF NOT v_registered OR v_published OR v_revoked THEN
            RAISE EXCEPTION 'TTL_PRV2_REPORT_PUBLICATION_EVENT_ORDER_INVALID';
        END IF;
        SELECT integrity_artifact_id, integrity_artifact_version
          INTO v_artifact_id, v_artifact_version
          FROM public.ttl_public_report_registry_v2
         WHERE workspace_id = NEW.workspace_id AND report_id = NEW.report_id;
        SELECT EXISTS (SELECT 1 FROM public.ttl_artifact_integrity_events_v2 e
                       WHERE e.workspace_id = NEW.workspace_id
                         AND e.artifact_id = v_artifact_id
                         AND e.artifact_version = v_artifact_version
                         AND e.event_type = 'REVOKED')
          INTO v_integrity_revoked;
        IF v_integrity_revoked THEN
            RAISE EXCEPTION 'TTL_PRV2_CANNOT_PUBLISH_REVOKED_AIV2_ARTIFACT';
        END IF;
    ELSIF NEW.event_type = 'REVOKED' THEN
        IF NOT v_published OR v_revoked THEN
            RAISE EXCEPTION 'TTL_PRV2_REPORT_REVOCATION_EVENT_ORDER_INVALID';
        END IF;
    END IF;
    RETURN NEW;
END;
$function$;
REVOKE ALL ON FUNCTION public.ttl_prv2_validate_report_event() FROM PUBLIC;

CREATE TRIGGER trg_ttl_public_report_registry_event_order_v2
BEFORE INSERT ON public.ttl_public_report_registry_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_prv2_validate_report_event();

CREATE TRIGGER trg_ttl_public_report_registry_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_public_report_registry_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_public_report_registry_events_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_public_report_registry_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();

REVOKE ALL PRIVILEGES ON TABLE
    public.ttl_public_report_registry_v2,
    public.ttl_public_report_registry_events_v2
FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE
    public.ttl_public_report_registry_v2
TO ttl_app_runtime;
GRANT INSERT ON TABLE
    public.ttl_public_report_registry_events_v2
TO ttl_app_runtime;
-- Runtime can inspect lifecycle type/timestamp only. Actor, reason,
-- publication authority reference and event digest remain non-SELECTable.
GRANT SELECT (workspace_id, event_id, report_id, event_type, created_at)
ON public.ttl_public_report_registry_events_v2 TO ttl_app_runtime;

DO $post_install_guard$
DECLARE
    v_bad integer;
BEGIN
    SELECT count(*) INTO v_bad
    FROM (VALUES
        ('ttl_public_report_registry_v2'),
        ('ttl_public_report_registry_events_v2')
    ) AS expected(name)
    JOIN pg_class c ON c.relname = expected.name
    JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
    WHERE NOT c.relrowsecurity OR NOT c.relforcerowsecurity;
    IF v_bad <> 0 THEN
        RAISE EXCEPTION 'TTL_PRV2_INSTALL_RLS_POSTCONDITION_FAILED';
    END IF;

    IF has_table_privilege('ttl_app_runtime', 'public.ttl_public_report_registry_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_public_report_registry_v2', 'DELETE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_public_report_registry_events_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_public_report_registry_events_v2', 'DELETE') THEN
        RAISE EXCEPTION 'TTL_PRV2_INSTALL_RUNTIME_PRIVILEGE_TOO_BROAD';
    END IF;
END
$post_install_guard$;

COMMENT ON TABLE public.ttl_public_report_registry_v2 IS
    'TTL V2 public report identity registry. Each row maps one immutable public report version to one exact AIV2 artifact version; it contains only an approved public summary projection.';
COMMENT ON TABLE public.ttl_public_report_registry_events_v2 IS
    'TTL V2 append-only publication lifecycle for public report identities. Public resolution requires PUBLISHED and is suppressed permanently by REVOKED.';

COMMIT;
