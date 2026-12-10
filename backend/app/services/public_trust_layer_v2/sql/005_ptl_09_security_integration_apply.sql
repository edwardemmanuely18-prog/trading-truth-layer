-- PTL-09 security, integration and domain-acceptance migration.
-- Run exactly once on Neon branch `ttl-244-isolated-acceptance`, database
-- `ttl244_acceptance`, as neondb_owner, after SQL 004 returns PASS.
-- This file is SQL only. The package installer does not execute it.

BEGIN;

-- Database and operator guard repeated inside the write transaction.
DO $ptl09_database_guard$
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTL09_APPLY_WRONG_DATABASE: expected ttl244_acceptance, got %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL09_APPLY_WRONG_ROLE: current_user=%, session_user=%', current_user, session_user;
    END IF;
END;
$ptl09_database_guard$;

-- 0) Forward-only reconciliation of the two absent PTL-01 persistence objects.
-- These definitions are copied from the original PTL-01 apply source. The three
-- existing PTL-01 tables and all six PTL-08 tables are not altered by this section.
DO $ptl09_repair_preconditions$
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTL09_APPLY_WRONG_DATABASE: expected ttl244_acceptance, got %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL09_APPLY_WRONG_ROLE: current_user=%, session_user=%', current_user, session_user;
    END IF;
    IF to_regclass('public.ttl_ptl_subjects_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publications_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publication_snapshots_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL09_APPLY_EXISTING_PTL01_BASE_TABLES_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE c.relkind IN ('r','p')
          AND c.relname IN ('ttl_ptl_subject_relationships_v2','ttl_ptl_profile_configurations_v2')
    ) THEN
        RAISE EXCEPTION 'PTL09_APPLY_REPAIR_TARGET_ALREADY_EXISTS_IN_ANY_SCHEMA: stop; do not overwrite';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid = 'public.ttl_ptl_subjects_v2'::regclass
          AND c.conname = 'uq_ttl_ptl_subject_workspace_id_v2'
          AND c.contype = 'u'
          AND pg_get_constraintdef(c.oid) = 'UNIQUE (workspace_id, subject_id)'
    ) THEN
        RAISE EXCEPTION 'PTL09_APPLY_SUBJECT_WORKSPACE_UNIQUE_KEY_MISMATCH';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_publications_v2'::regclass
          AND c.conname='uq_ttl_ptl_publication_workspace_id_v2'
          AND c.contype='u'
          AND pg_get_constraintdef(c.oid)='UNIQUE (workspace_id, publication_id)'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_recipient_grants_v2'::regclass
          AND c.conname='uq_ttl_ptl08_grant_workspace_id_v2'
          AND c.contype='u'
          AND pg_get_constraintdef(c.oid)='UNIQUE (workspace_id, grant_id)'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_publication_disclosure_snapshots_v2'::regclass
          AND c.conname='uq_ttl_ptl08_disclosure_workspace_id_v2'
          AND c.contype='u'
          AND pg_get_constraintdef(c.oid)='UNIQUE (workspace_id, snapshot_id)'
    ) THEN
        RAISE EXCEPTION 'PTL09_APPLY_REQUIRED_COMPOSITE_FOREIGN_KEY_TARGETS_MISSING';
    END IF;
    IF to_regprocedure('gen_random_uuid()') IS NULL
       OR NOT has_schema_privilege('ttl_app_runtime','public','USAGE')
       OR NOT has_schema_privilege(current_user,'public','CREATE') THEN
        RAISE EXCEPTION 'PTL09_APPLY_UUID_OR_SCHEMA_PRIVILEGE_REQUIREMENT_FAILED';
    END IF;
    IF to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_APPLY_ACCESS_LEDGER_ALREADY_EXISTS';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime')
       OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND (rolsuper OR rolbypassrls)) THEN
        RAISE EXCEPTION 'PTL09_APPLY_RUNTIME_ROLE_INVALID';
    END IF;
    IF EXISTS (
        SELECT 1 FROM unnest(ARRAY[
            'ttl_ptl_publication_disclosure_snapshots_v2',
            'ttl_ptl_publication_approvals_v2',
            'ttl_ptl_publication_revision_links_v2',
            'ttl_ptl_recipient_grants_v2',
            'ttl_ptl_recipient_grant_events_v2',
            'ttl_ptl_publication_governance_events_v2'
        ]::text[]) AS x(table_name)
        WHERE to_regclass('public.' || x.table_name) IS NULL
    ) THEN
        RAISE EXCEPTION 'PTL09_APPLY_REQUIRED_PTL08_TABLES_MISSING';
    END IF;
    IF (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND policyname IN (
        'ttl_ptl_subjects_workspace_scope_v2',
        'ttl_ptl_publications_workspace_scope_v2',
        'ttl_ptl_snapshots_workspace_select_v2',
        'ttl_ptl_snapshots_workspace_insert_v2'
    )) <> 4 THEN
        RAISE EXCEPTION 'PTL09_APPLY_BASE_WORKSPACE_POLICY_STATE_CHANGED';
    END IF;
END;
$ptl09_repair_preconditions$;

CREATE TABLE public.ttl_ptl_subject_relationships_v2 (
    relationship_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    source_subject_id uuid NOT NULL,
    target_subject_id uuid NOT NULL,
    relationship_type varchar(48) NOT NULL,
    effective_from date NOT NULL,
    effective_to date NULL DEFAULT NULL,
    created_by_user_id integer NOT NULL,
    ended_by_user_id integer NULL DEFAULT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz NULL DEFAULT NULL,
    CONSTRAINT pk_ttl_ptl_subject_relationships_v2 PRIMARY KEY (relationship_id),
    CONSTRAINT uq_ttl_ptl_relationship_workspace_id_v2 UNIQUE (workspace_id, relationship_id),
    CONSTRAINT fk_ttl_ptl_relationship_workspace_v2 FOREIGN KEY (workspace_id)
        REFERENCES public.workspaces(id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_relationship_source_workspace_v2
        FOREIGN KEY (workspace_id, source_subject_id)
        REFERENCES public.ttl_ptl_subjects_v2(workspace_id, subject_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_relationship_target_workspace_v2
        FOREIGN KEY (workspace_id, target_subject_id)
        REFERENCES public.ttl_ptl_subjects_v2(workspace_id, subject_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_relationship_created_by_v2 FOREIGN KEY (created_by_user_id)
        REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_relationship_ended_by_v2 FOREIGN KEY (ended_by_user_id)
        REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_relationship_distinct_subjects_v2 CHECK (source_subject_id <> target_subject_id),
    CONSTRAINT ck_ttl_ptl_relationship_type_v2 CHECK (
        relationship_type IN ('INSTITUTION_MANAGES_FUND','INSTITUTION_MANAGES_STRATEGY','FUND_HAS_STRATEGY')
    ),
    CONSTRAINT ck_ttl_ptl_relationship_effective_range_v2 CHECK (
        effective_to IS NULL OR effective_to >= effective_from
    )
);
CREATE UNIQUE INDEX uq_ttl_ptl_active_subject_relationship_v2
    ON public.ttl_ptl_subject_relationships_v2(workspace_id, source_subject_id, target_subject_id, relationship_type)
    WHERE effective_to IS NULL;
CREATE INDEX ix_ttl_ptl_relationship_target_v2
    ON public.ttl_ptl_subject_relationships_v2(workspace_id, target_subject_id, effective_from);

CREATE TABLE public.ttl_ptl_profile_configurations_v2 (
    configuration_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    subject_id uuid NOT NULL,
    included_sections_json jsonb NOT NULL,
    section_order_json jsonb NOT NULL,
    version integer NOT NULL DEFAULT 1,
    updated_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_ptl_profile_configurations_v2 PRIMARY KEY (configuration_id),
    CONSTRAINT uq_ttl_ptl_profile_configuration_subject_v2 UNIQUE (workspace_id, subject_id),
    CONSTRAINT fk_ttl_ptl_profile_configuration_workspace_v2 FOREIGN KEY (workspace_id)
        REFERENCES public.workspaces(id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_profile_configuration_subject_v2
        FOREIGN KEY (workspace_id, subject_id)
        REFERENCES public.ttl_ptl_subjects_v2(workspace_id, subject_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_profile_configuration_updated_by_v2 FOREIGN KEY (updated_by_user_id)
        REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_profile_configuration_version_v2 CHECK (version >= 1),
    CONSTRAINT ck_ttl_ptl_profile_configuration_sections_v2 CHECK (
        jsonb_typeof(included_sections_json) = 'array'
        AND jsonb_typeof(section_order_json) = 'array'
        AND jsonb_array_length(included_sections_json) <= 24
        AND jsonb_array_length(section_order_json) <= 24
    )
);

ALTER TABLE public.ttl_ptl_subject_relationships_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_subject_relationships_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_profile_configurations_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_profile_configurations_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_ptl_relationships_workspace_scope_v2
ON public.ttl_ptl_subject_relationships_v2 FOR ALL TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ptl_profile_configurations_workspace_scope_v2
ON public.ttl_ptl_profile_configurations_v2 FOR ALL TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

REVOKE ALL PRIVILEGES ON TABLE
    public.ttl_ptl_subject_relationships_v2,
    public.ttl_ptl_profile_configurations_v2
FROM PUBLIC, ttl_app_runtime;
GRANT SELECT ON TABLE
    public.ttl_ptl_subject_relationships_v2,
    public.ttl_ptl_profile_configurations_v2
TO ttl_app_runtime;
GRANT INSERT (
    relationship_id, workspace_id, source_subject_id, target_subject_id,
    relationship_type, effective_from, created_by_user_id
) ON public.ttl_ptl_subject_relationships_v2 TO ttl_app_runtime;
GRANT UPDATE (
    effective_to, ended_by_user_id, ended_at
) ON public.ttl_ptl_subject_relationships_v2 TO ttl_app_runtime;
GRANT INSERT (
    configuration_id, workspace_id, subject_id, included_sections_json,
    section_order_json, version, updated_by_user_id
) ON public.ttl_ptl_profile_configurations_v2 TO ttl_app_runtime;
GRANT UPDATE (
    included_sections_json, section_order_json, version, updated_by_user_id, updated_at
) ON public.ttl_ptl_profile_configurations_v2 TO ttl_app_runtime;

-- 1) Successful recipient payload-resolution ledger. No bearer token, plaintext
-- recipient reference, IP address, user-agent or external user identity is stored.
CREATE TABLE public.ttl_ptl_recipient_access_events_v2 (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    publication_id uuid NOT NULL,
    grant_id uuid NOT NULL,
    disclosure_snapshot_id uuid NOT NULL,
    publication_version integer NOT NULL CHECK (publication_version >= 1),
    audience_class varchar(32) NOT NULL,
    purpose_code varchar(64) NOT NULL,
    recipient_reference_sha256 varchar(64) NOT NULL CHECK (length(recipient_reference_sha256) = 64),
    accessed_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    CONSTRAINT fk_ttl_ptl09_access_publication_v2
        FOREIGN KEY (workspace_id, publication_id)
        REFERENCES public.ttl_ptl_publications_v2(workspace_id, publication_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl09_access_grant_v2
        FOREIGN KEY (workspace_id, grant_id)
        REFERENCES public.ttl_ptl_recipient_grants_v2(workspace_id, grant_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl09_access_snapshot_v2
        FOREIGN KEY (workspace_id, disclosure_snapshot_id)
        REFERENCES public.ttl_ptl_publication_disclosure_snapshots_v2(workspace_id, snapshot_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl09_access_audience_purpose_v2 CHECK (
        (audience_class = 'PUBLIC' AND purpose_code = 'PUBLIC_PROFILE') OR
        (audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR
        (audience_class = 'AUTHORIZED_EXTERNAL' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','REGULATORY_REQUEST','INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR
        (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR
        (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR
        (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR
        (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')
    )
);

CREATE INDEX ix_ttl_ptl09_access_workspace_publication_time_v2
    ON public.ttl_ptl_recipient_access_events_v2(workspace_id, publication_id, accessed_at DESC);
CREATE INDEX ix_ttl_ptl09_access_workspace_grant_time_v2
    ON public.ttl_ptl_recipient_access_events_v2(workspace_id, grant_id, accessed_at DESC);

ALTER TABLE public.ttl_ptl_recipient_access_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_recipient_access_events_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_ptl09_access_runtime_select_v2
ON public.ttl_ptl_recipient_access_events_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ptl09_access_definer_insert_v2
ON public.ttl_ptl_recipient_access_events_v2 FOR INSERT TO neondb_owner
WITH CHECK (
    session_user = 'ttl_app_runtime'
    AND current_user = 'neondb_owner'
    AND current_setting('ttl.ptl08_definer_access', true) = 'true'
);

CREATE TRIGGER trg_ttl_ptl09_access_events_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_recipient_access_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();

REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_recipient_access_events_v2 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_ptl_recipient_access_events_v2 TO ttl_app_runtime;

-- 2) Defence-in-depth actor attribution. Existing workspace policies remain in
-- place as permissive tenant boundaries. These restrictive policies AND the
-- existing workspace checks for each write operation.
CREATE POLICY ttl_ptl09_subject_insert_actor_v2
ON public.ttl_ptl_subjects_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
WITH CHECK (
    created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    AND updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
);
CREATE POLICY ttl_ptl09_subject_update_actor_v2
ON public.ttl_ptl_subjects_v2 AS RESTRICTIVE FOR UPDATE TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
);

CREATE POLICY ttl_ptl09_relationship_insert_actor_v2
ON public.ttl_ptl_subject_relationships_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
WITH CHECK (created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
CREATE POLICY ttl_ptl09_relationship_update_actor_v2
ON public.ttl_ptl_subject_relationships_v2 AS RESTRICTIVE FOR UPDATE TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND ended_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
);

CREATE POLICY ttl_ptl09_profile_config_insert_actor_v2
ON public.ttl_ptl_profile_configurations_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
WITH CHECK (updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
CREATE POLICY ttl_ptl09_profile_config_update_actor_v2
ON public.ttl_ptl_profile_configurations_v2 AS RESTRICTIVE FOR UPDATE TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
);

CREATE POLICY ttl_ptl09_publication_insert_actor_v2
ON public.ttl_ptl_publications_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
WITH CHECK (
    created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    AND updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
);
CREATE POLICY ttl_ptl09_publication_update_actor_v2
ON public.ttl_ptl_publications_v2 AS RESTRICTIVE FOR UPDATE TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
);

CREATE POLICY ttl_ptl09_snapshot_insert_actor_v2
ON public.ttl_ptl_publication_snapshots_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
WITH CHECK (created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);

-- 3) Extend the existing recipient resolver. The payload and access ledger row
-- are created atomically. The one-way fingerprint comes from the grant itself;
-- caller-supplied token/reference values never enter the event ledger.
CREATE OR REPLACE FUNCTION public.ttl_ptl_resolve_recipient_access_v2(
    p_token_sha256 text,
    p_recipient_reference_sha256 text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ptl09_recipient$
DECLARE
    v_payload jsonb;
    v_workspace_id integer;
    v_publication_id uuid;
    v_grant_id uuid;
    v_snapshot_id uuid;
    v_publication_version integer;
    v_audience_class varchar(32);
    v_purpose_code varchar(64);
    v_recipient_reference_sha256 varchar(64);
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN
        RETURN NULL;
    END IF;
    IF p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RETURN NULL;
    END IF;

    PERFORM set_config('ttl.ptl08_definer_access', 'true', true);
    SELECT
        d.disclosure_payload,
        g.workspace_id,
        g.publication_id,
        g.grant_id,
        g.disclosure_snapshot_id,
        g.publication_version,
        g.audience_class,
        g.purpose_code,
        g.recipient_reference_sha256
    INTO
        v_payload,
        v_workspace_id,
        v_publication_id,
        v_grant_id,
        v_snapshot_id,
        v_publication_version,
        v_audience_class,
        v_purpose_code,
        v_recipient_reference_sha256
    FROM public.ttl_ptl_recipient_grants_v2 g
    JOIN public.ttl_ptl_publications_v2 p
      ON p.workspace_id = g.workspace_id AND p.publication_id = g.publication_id
    JOIN public.ttl_ptl_publication_disclosure_snapshots_v2 d
      ON d.workspace_id = g.workspace_id AND d.snapshot_id = g.disclosure_snapshot_id
     AND d.disclosure_sha256 = g.disclosure_sha256
    JOIN public.ttl_ptl_subjects_v2 s
      ON s.workspace_id = p.workspace_id AND s.subject_id = p.subject_id
    WHERE g.token_sha256 = p_token_sha256
      AND g.expires_at > statement_timestamp()
      AND p.lifecycle_state = 'PUBLISHED'
      AND (p.valid_from IS NULL OR p.valid_from <= statement_timestamp())
      AND (p.valid_to IS NULL OR p.valid_to > statement_timestamp())
      AND p.publication_version = g.publication_version
      AND p.audience_class = g.audience_class
      AND p.purpose_code = g.purpose_code
      AND d.publication_version = g.publication_version
      AND d.audience_class = g.audience_class
      AND d.purpose_code = g.purpose_code
      AND p.source_profile_version = s.version
      AND s.profile_status = 'ACTIVE'
      AND (g.audience_class = 'PUBLIC' OR (
          p_recipient_reference_sha256 IS NOT NULL
          AND g.recipient_reference_sha256 = p_recipient_reference_sha256
      ))
      AND NOT EXISTS (
          SELECT 1 FROM public.ttl_ptl_recipient_grant_events_v2 r
          WHERE r.workspace_id = g.workspace_id AND r.grant_id = g.grant_id AND r.event_type = 'REVOKED'
      )
    LIMIT 1;

    IF v_payload IS NOT NULL THEN
        INSERT INTO public.ttl_ptl_recipient_access_events_v2 (
            workspace_id,
            publication_id,
            grant_id,
            disclosure_snapshot_id,
            publication_version,
            audience_class,
            purpose_code,
            recipient_reference_sha256
        ) VALUES (
            v_workspace_id,
            v_publication_id,
            v_grant_id,
            v_snapshot_id,
            v_publication_version,
            v_audience_class,
            v_purpose_code,
            v_recipient_reference_sha256
        );
    END IF;

    PERFORM set_config('ttl.ptl08_definer_access', '', true);
    RETURN v_payload;
END;
$ptl09_recipient$;

REVOKE ALL ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) TO ttl_app_runtime;

COMMIT;
