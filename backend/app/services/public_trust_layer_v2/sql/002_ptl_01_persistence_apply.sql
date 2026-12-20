-- PTL-01 additive persistence foundation.
-- Run only after 001_ptl_01_preflight_read_only.sql has been reviewed and passes.
-- This script creates five PTL-owned tables and their workspace RLS policies.
-- It does not create/alter upstream domain tables, entitlement catalogue rows,
-- plan values, Paddle objects, subscription state or production feature flags.

BEGIN;

DO $ptl_01_preconditions$
BEGIN
    IF to_regclass('public.workspaces') IS NULL OR to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'PTL-01 required parent tables workspaces/users are missing';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN
        RAISE EXCEPTION 'PTL-01 expected runtime role ttl_app_runtime is missing';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'ttl_app_runtime' AND (rolsuper OR rolbypassrls)
    ) THEN
        RAISE EXCEPTION 'PTL-01 runtime role must not be SUPERUSER or BYPASSRLS';
    END IF;
    IF NOT has_schema_privilege('ttl_app_runtime', 'public', 'USAGE') THEN
        RAISE EXCEPTION 'PTL-01 runtime role lacks USAGE on schema public';
    END IF;
    IF current_user = 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'PTL-01 schema apply must run as a separate designated owner/operator role, not ttl_app_runtime';
    END IF;
    IF NOT has_schema_privilege(current_user, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'PTL-01 executing role lacks CREATE privilege on schema public';
    END IF;
    IF to_regprocedure('gen_random_uuid()') IS NULL THEN
        RAISE EXCEPTION 'PTL-01 gen_random_uuid() is unavailable';
    END IF;
    IF to_regclass('public.ttl_ptl_subjects_v2') IS NOT NULL
       OR to_regclass('public.ttl_ptl_subject_relationships_v2') IS NOT NULL
       OR to_regclass('public.ttl_ptl_profile_configurations_v2') IS NOT NULL
       OR to_regclass('public.ttl_ptl_publications_v2') IS NOT NULL
       OR to_regclass('public.ttl_ptl_publication_snapshots_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL-01 one or more target tables already exist; inspect the schema and do not reapply';
    END IF;
END;
$ptl_01_preconditions$;

CREATE TABLE public.ttl_ptl_subjects_v2 (
    subject_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    subject_type varchar(24) NOT NULL,
    workspace_account_id varchar(255) NULL,
    subject_code varchar(96) NOT NULL,
    display_name varchar(200) NOT NULL,
    legal_name varchar(200) NULL,
    jurisdiction varchar(120) NULL,
    website_url varchar(320) NULL,
    description text NULL,
    profile_status varchar(16) NOT NULL DEFAULT 'DRAFT',
    version integer NOT NULL DEFAULT 1,
    created_by_user_id integer NOT NULL,
    updated_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_ptl_subjects_v2 PRIMARY KEY (subject_id),
    CONSTRAINT uq_ttl_ptl_subject_workspace_id_v2 UNIQUE (workspace_id, subject_id),
    CONSTRAINT uq_ttl_ptl_subject_workspace_code_v2 UNIQUE (workspace_id, subject_code),
    CONSTRAINT fk_ttl_ptl_subject_workspace_v2 FOREIGN KEY (workspace_id)
        REFERENCES public.workspaces(id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_subject_workspace_account_v2
        FOREIGN KEY (workspace_id, workspace_account_id)
        REFERENCES public.workspace_accounts(workspace_id, workspace_account_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_subject_created_by_v2 FOREIGN KEY (created_by_user_id)
        REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_subject_updated_by_v2 FOREIGN KEY (updated_by_user_id)
        REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_subject_type_v2 CHECK (subject_type IN ('INSTITUTION','FUND','STRATEGY','ACCOUNT')),
    CONSTRAINT ck_ttl_ptl_subject_account_identity_v2 CHECK (
        (subject_type = 'ACCOUNT' AND workspace_account_id IS NOT NULL AND iec_institutional_profile_id IS NULL)
        OR (subject_type <> 'ACCOUNT' AND workspace_account_id IS NULL)
    ),
    CONSTRAINT ck_ttl_ptl_subject_profile_status_v2 CHECK (profile_status IN ('DRAFT','ACTIVE','ARCHIVED')),
    CONSTRAINT ck_ttl_ptl_subject_version_v2 CHECK (version >= 1),
    CONSTRAINT ck_ttl_ptl_subject_code_v2 CHECK (length(btrim(subject_code)) BETWEEN 1 AND 96),
    CONSTRAINT ck_ttl_ptl_subject_display_name_v2 CHECK (length(btrim(display_name)) BETWEEN 1 AND 200),
    CONSTRAINT ck_ttl_ptl_subject_website_url_v2 CHECK (
        website_url IS NULL OR website_url ~* '^https?://[^[:space:]/]+([/?#][^[:space:]]*)?$'
    ),
    CONSTRAINT ck_ttl_ptl_subject_description_v2 CHECK (
        description IS NULL OR length(description) <= 2000
    )
);
CREATE INDEX ix_ttl_ptl_subjects_workspace_type_status_v2
    ON public.ttl_ptl_subjects_v2(workspace_id, subject_type, profile_status);
CREATE UNIQUE INDEX uq_ttl_ptl_subject_workspace_account_v2
    ON public.ttl_ptl_subjects_v2(workspace_id, workspace_account_id)
    WHERE workspace_account_id IS NOT NULL;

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

CREATE TABLE public.ttl_ptl_publications_v2 (
    publication_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    subject_id uuid NOT NULL,
    publication_type varchar(32) NOT NULL DEFAULT 'SUBJECT_PROFILE',
    lifecycle_state varchar(32) NOT NULL DEFAULT 'DRAFT',
    publication_version integer NOT NULL DEFAULT 0,
    source_profile_version integer NULL DEFAULT NULL,
    audience_class varchar(32) NULL DEFAULT NULL,
    purpose_code varchar(64) NULL DEFAULT NULL,
    valid_from timestamptz NULL DEFAULT NULL,
    valid_to timestamptz NULL DEFAULT NULL,
    published_at timestamptz NULL DEFAULT NULL,
    created_by_user_id integer NOT NULL,
    updated_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_ptl_publications_v2 PRIMARY KEY (publication_id),
    CONSTRAINT uq_ttl_ptl_publication_workspace_id_v2 UNIQUE (workspace_id, publication_id),
    CONSTRAINT fk_ttl_ptl_publication_workspace_v2 FOREIGN KEY (workspace_id)
        REFERENCES public.workspaces(id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_publication_subject_v2
        FOREIGN KEY (workspace_id, subject_id)
        REFERENCES public.ttl_ptl_subjects_v2(workspace_id, subject_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_publication_created_by_v2 FOREIGN KEY (created_by_user_id)
        REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_publication_updated_by_v2 FOREIGN KEY (updated_by_user_id)
        REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_publication_type_v2 CHECK (publication_type = 'SUBJECT_PROFILE'),
    CONSTRAINT ck_ttl_ptl_publication_lifecycle_v2 CHECK (
        lifecycle_state IN ('DRAFT','DISCLOSURE_REVIEW','APPROVAL','PUBLISHED','UNDER_REVALIDATION','SUSPENDED','WITHDRAWN','SUPERSEDED','EXPIRED')
    ),
    CONSTRAINT ck_ttl_ptl_publication_version_v2 CHECK (publication_version >= 0),
    CONSTRAINT ck_ttl_ptl_publication_validity_v2 CHECK (
        valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from
    )
);
CREATE UNIQUE INDEX uq_ttl_ptl_subject_open_draft_v2
    ON public.ttl_ptl_publications_v2(workspace_id, subject_id)
    WHERE lifecycle_state = 'DRAFT';
CREATE INDEX ix_ttl_ptl_publications_workspace_state_v2
    ON public.ttl_ptl_publications_v2(workspace_id, lifecycle_state, created_at DESC);

CREATE TABLE public.ttl_ptl_publication_snapshots_v2 (
    snapshot_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    publication_id uuid NOT NULL,
    publication_version integer NOT NULL,
    snapshot_kind varchar(32) NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    snapshot_payload jsonb NOT NULL,
    snapshot_sha256 varchar(64) NOT NULL,
    created_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_ptl_publication_snapshots_v2 PRIMARY KEY (snapshot_id),
    CONSTRAINT uq_ttl_ptl_snapshot_publication_version_v2 UNIQUE (workspace_id, publication_id, publication_version),
    CONSTRAINT fk_ttl_ptl_snapshot_workspace_v2 FOREIGN KEY (workspace_id)
        REFERENCES public.workspaces(id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_snapshot_publication_v2
        FOREIGN KEY (workspace_id, publication_id)
        REFERENCES public.ttl_ptl_publications_v2(workspace_id, publication_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_snapshot_created_by_v2 FOREIGN KEY (created_by_user_id)
        REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_snapshot_publication_version_v2 CHECK (publication_version >= 1),
    CONSTRAINT ck_ttl_ptl_snapshot_schema_version_v2 CHECK (schema_version >= 1),
    CONSTRAINT ck_ttl_ptl_snapshot_kind_v2 CHECK (snapshot_kind = 'DRAFT_PREVIEW'),
    CONSTRAINT ck_ttl_ptl_snapshot_payload_object_v2 CHECK (jsonb_typeof(snapshot_payload) = 'object'),
    CONSTRAINT ck_ttl_ptl_snapshot_sha256_v2 CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$')
);
CREATE INDEX ix_ttl_ptl_snapshots_publication_created_v2
    ON public.ttl_ptl_publication_snapshots_v2(workspace_id, publication_id, created_at DESC);

-- Every PTL tenant-owned table is both enabled and forced under RLS.
ALTER TABLE public.ttl_ptl_subjects_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_subjects_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_subject_relationships_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_subject_relationships_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_profile_configurations_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_profile_configurations_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publications_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publications_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publication_snapshots_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publication_snapshots_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_ptl_subjects_workspace_scope_v2
ON public.ttl_ptl_subjects_v2 FOR ALL TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ptl_relationships_workspace_scope_v2
ON public.ttl_ptl_subject_relationships_v2 FOR ALL TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ptl_profile_configurations_workspace_scope_v2
ON public.ttl_ptl_profile_configurations_v2 FOR ALL TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ptl_publications_workspace_scope_v2
ON public.ttl_ptl_publications_v2 FOR ALL TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ptl_snapshots_workspace_select_v2
ON public.ttl_ptl_publication_snapshots_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_ptl_snapshots_workspace_insert_v2
ON public.ttl_ptl_publication_snapshots_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

-- Least privilege: grant SELECT, then only the columns required by PTL-01.
-- The API runtime cannot set subject activation, publication lifecycle, audience,
-- purpose, validity, published_at or published-projection snapshot state.
-- No runtime DELETE/TRUNCATE privileges are granted.
REVOKE ALL PRIVILEGES ON TABLE
    public.ttl_ptl_subjects_v2,
    public.ttl_ptl_subject_relationships_v2,
    public.ttl_ptl_profile_configurations_v2,
    public.ttl_ptl_publications_v2,
    public.ttl_ptl_publication_snapshots_v2
FROM PUBLIC, ttl_app_runtime;

GRANT SELECT ON TABLE
    public.ttl_ptl_subjects_v2,
    public.ttl_ptl_subject_relationships_v2,
    public.ttl_ptl_profile_configurations_v2,
    public.ttl_ptl_publications_v2,
    public.ttl_ptl_publication_snapshots_v2
TO ttl_app_runtime;

GRANT INSERT (
    subject_id, workspace_id, subject_type, workspace_account_id, subject_code, display_name,
    legal_name, jurisdiction, website_url, description,
    created_by_user_id, updated_by_user_id
) ON public.ttl_ptl_subjects_v2 TO ttl_app_runtime;
GRANT UPDATE (
    display_name, legal_name, jurisdiction, website_url, description,
    version, updated_by_user_id, updated_at
) ON public.ttl_ptl_subjects_v2 TO ttl_app_runtime;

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

GRANT INSERT (
    publication_id, workspace_id, subject_id, created_by_user_id, updated_by_user_id
) ON public.ttl_ptl_publications_v2 TO ttl_app_runtime;
GRANT UPDATE (
    publication_version, source_profile_version, updated_by_user_id, updated_at
) ON public.ttl_ptl_publications_v2 TO ttl_app_runtime;

GRANT INSERT (
    snapshot_id, workspace_id, publication_id, publication_version,
    snapshot_kind, snapshot_payload, snapshot_sha256, created_by_user_id
) ON public.ttl_ptl_publication_snapshots_v2 TO ttl_app_runtime;

COMMIT;
