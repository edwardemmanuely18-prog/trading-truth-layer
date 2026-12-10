-- TTL PTL Governance Schema & Immutability Repair 1.0.0
-- GUARDED ADDITIVE APPLY. Intended target: isolated acceptance branch br-round-dust-al1pfdjf / database neondb.
-- Run only after 001 preflight PASS and manual confirmation of the selected Neon branch.
-- Creates seven absent PTL governance tables, workspace RLS policies, least-privilege
-- runtime grants and append-only mutation guards. Does not modify existing tables/data.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

DO $ptl_gov_apply_guard$
DECLARE
    v_runtime_super boolean;
    v_runtime_bypass boolean;
    v_owner_bypass boolean;
    v_present text[];
    v_name text;
    v_owner text;
    v_rls boolean;
    v_force_rls boolean;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_GOV_APPLY_WRONG_DATABASE: expected neondb, got %', current_database();
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_GOV_APPLY_WRONG_ROLE';
    END IF;

    SELECT rolsuper, rolbypassrls INTO v_runtime_super, v_runtime_bypass
      FROM pg_catalog.pg_roles WHERE rolname = 'ttl_app_runtime';
    IF NOT FOUND OR v_runtime_super IS TRUE OR v_runtime_bypass IS TRUE THEN
        RAISE EXCEPTION 'PTL_GOV_APPLY_RUNTIME_ROLE_SECURITY_ATTRIBUTES_INVALID';
    END IF;
    SELECT rolbypassrls INTO v_owner_bypass
      FROM pg_catalog.pg_roles WHERE rolname = 'neondb_owner';
    IF NOT FOUND OR v_owner_bypass IS NOT TRUE THEN
        RAISE EXCEPTION 'PTL_GOV_APPLY_OWNER_BYPASSRLS_REQUIRED_FOR_CONTROLLED_DEFINER_ACCESS';
    END IF;
    IF NOT pg_catalog.has_schema_privilege(current_user, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'PTL_GOV_APPLY_SCHEMA_CREATE_MISSING';
    END IF;
    IF pg_catalog.to_regclass('public.workspaces') IS NULL
       OR pg_catalog.to_regclass('public.users') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_subjects_v2') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_publications_v2') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_publication_snapshots_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_GOV_APPLY_REQUIRED_PARENT_TABLE_MISSING';
    END IF;

    FOR v_name IN
        SELECT x.table_name FROM (VALUES
            ('ttl_ptl_subjects_v2'),
            ('ttl_ptl_publications_v2'),
            ('ttl_ptl_publication_snapshots_v2')
        ) AS x(table_name)
    LOOP
        SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity
          INTO v_owner, v_rls, v_force_rls
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relname = v_name AND c.relkind = 'r';
        IF NOT FOUND OR v_owner <> 'neondb_owner' OR v_rls IS NOT TRUE OR v_force_rls IS NOT TRUE THEN
            RAISE EXCEPTION 'PTL_GOV_APPLY_PARENT_OWNER_OR_RLS_CONTRACT_INVALID: %', v_name;
        END IF;
    END LOOP;

    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_constraint c
        WHERE c.conrelid = 'public.ttl_ptl_subjects_v2'::regclass
          AND c.conname = 'uq_ttl_ptl_subject_workspace_id_v2'
          AND c.contype = 'u'
          AND pg_catalog.pg_get_constraintdef(c.oid) ILIKE 'UNIQUE (workspace_id, subject_id)'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_constraint c
        WHERE c.conrelid = 'public.ttl_ptl_publications_v2'::regclass
          AND c.conname = 'uq_ttl_ptl_publication_workspace_id_v2'
          AND c.contype = 'u'
          AND pg_catalog.pg_get_constraintdef(c.oid) ILIKE 'UNIQUE (workspace_id, publication_id)'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class ix ON ix.oid = i.indexrelid
        JOIN pg_catalog.pg_class tbl ON tbl.oid = i.indrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = tbl.relnamespace
        WHERE n.nspname = 'public'
          AND tbl.relname = 'ttl_ptl_publication_snapshots_v2'
          AND ix.relname = 'uq_ttl_ptl08_source_snapshot_ref_v2'
          AND i.indisunique IS TRUE AND i.indisvalid IS TRUE
          AND pg_catalog.pg_get_indexdef(i.indexrelid) ILIKE
              '%(workspace_id, publication_id, publication_version, snapshot_id, snapshot_sha256)%'
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_APPLY_PARENT_COMPOSITE_KEY_CONTRACT_INVALID';
    END IF;

    SELECT array_agg(x.table_name ORDER BY x.table_name)
      INTO v_present
      FROM (VALUES
        ('ttl_ptl_publication_disclosure_snapshots_v2'),
        ('ttl_ptl_publication_approvals_v2'),
        ('ttl_ptl_publication_revision_links_v2'),
        ('ttl_ptl_recipient_grants_v2'),
        ('ttl_ptl_recipient_grant_events_v2'),
        ('ttl_ptl_publication_governance_events_v2'),
        ('ttl_ptl_recipient_access_events_v2')
      ) AS x(table_name)
     WHERE pg_catalog.to_regclass('public.' || x.table_name) IS NOT NULL;
    IF v_present IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_GOV_APPLY_PARTIAL_OR_EXISTING_SCHEMA_FOUND: %; transaction aborted', v_present;
    END IF;
    IF pg_catalog.to_regprocedure('public.ttl_ptl08_reject_mutation_v2()') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_GOV_APPLY_IMMUTABILITY_FUNCTION_ALREADY_EXISTS';
    END IF;

    RAISE NOTICE 'PTL_GOV_APPLY_GUARD_PASS';
END;
$ptl_gov_apply_guard$;

-- 1. Immutable, audience-specific disclosure snapshots.
CREATE TABLE public.ttl_ptl_publication_disclosure_snapshots_v2 (
    snapshot_id uuid NOT NULL DEFAULT pg_catalog.gen_random_uuid(),
    workspace_id integer NOT NULL,
    publication_id uuid NOT NULL,
    publication_version integer NOT NULL,
    source_snapshot_id uuid NOT NULL,
    source_snapshot_sha256 varchar(64) NOT NULL,
    audience_class varchar(32) NOT NULL,
    purpose_code varchar(64) NOT NULL,
    policy_version varchar(40) NOT NULL,
    permitted_fields jsonb NOT NULL,
    redacted_fields jsonb NOT NULL,
    disclosure_payload jsonb NOT NULL,
    disclosure_sha256 varchar(64) NOT NULL,
    created_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT ttl_ptl_publication_disclosure_snapshots_v2_pkey PRIMARY KEY (snapshot_id),
    CONSTRAINT fk_ttl_ptl08_disclosure_publication_v2
        FOREIGN KEY (workspace_id, publication_id)
        REFERENCES public.ttl_ptl_publications_v2 (workspace_id, publication_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl08_disclosure_source_snapshot_v2
        FOREIGN KEY (workspace_id, publication_id, publication_version, source_snapshot_id, source_snapshot_sha256)
        REFERENCES public.ttl_ptl_publication_snapshots_v2
            (workspace_id, publication_id, publication_version, snapshot_id, snapshot_sha256)
        ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_ptl08_disclosure_workspace_id_v2 UNIQUE (workspace_id, snapshot_id),
    CONSTRAINT uq_ttl_ptl08_disclosure_hash_ref_v2 UNIQUE (workspace_id, snapshot_id, disclosure_sha256),
    CONSTRAINT uq_ttl_ptl08_disclosure_policy_scope_v2
        UNIQUE (workspace_id, publication_id, publication_version, audience_class, purpose_code),
    CONSTRAINT ck_ttl_ptl08_disclosure_version_v2 CHECK (publication_version >= 1),
    CONSTRAINT ck_ttl_ptl08_disclosure_source_hash_v2 CHECK (length(source_snapshot_sha256) = 64),
    CONSTRAINT ck_ttl_ptl08_disclosure_hash_v2 CHECK (length(disclosure_sha256) = 64),
    CONSTRAINT ck_ttl_ptl08_disclosure_audience_purpose_v2 CHECK (
        (audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR
        (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR
        (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR
        (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR
        (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')
    ),
    CONSTRAINT fk_ttl_ptl08_disclosure_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl08_disclosure_creator_v2
        FOREIGN KEY (created_by_user_id) REFERENCES public.users (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ttl_ptl08_disclosure_publication_v2
    ON public.ttl_ptl_publication_disclosure_snapshots_v2 (workspace_id, publication_id, publication_version);

-- 2. Independent, append-only approval decisions bound to the disclosure hash.
CREATE TABLE public.ttl_ptl_publication_approvals_v2 (
    approval_id uuid NOT NULL DEFAULT pg_catalog.gen_random_uuid(),
    workspace_id integer NOT NULL,
    publication_id uuid NOT NULL,
    publication_version integer NOT NULL,
    disclosure_snapshot_id uuid NOT NULL,
    disclosure_sha256 varchar(64) NOT NULL,
    approval_stage varchar(32) NOT NULL,
    decision varchar(16) NOT NULL,
    decision_reason varchar(2000),
    actor_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT ttl_ptl_publication_approvals_v2_pkey PRIMARY KEY (approval_id),
    CONSTRAINT fk_ttl_ptl08_approval_publication_v2
        FOREIGN KEY (workspace_id, publication_id)
        REFERENCES public.ttl_ptl_publications_v2 (workspace_id, publication_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl08_approval_snapshot_hash_v2
        FOREIGN KEY (workspace_id, disclosure_snapshot_id, disclosure_sha256)
        REFERENCES public.ttl_ptl_publication_disclosure_snapshots_v2
            (workspace_id, snapshot_id, disclosure_sha256) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_ptl08_approval_stage_snapshot_v2
        UNIQUE (workspace_id, publication_id, disclosure_snapshot_id, approval_stage),
    CONSTRAINT ck_ttl_ptl08_approval_stage_v2
        CHECK (approval_stage IN ('INSTITUTIONAL_ATTESTATION','TTL_PUBLICATION_APPROVAL')),
    CONSTRAINT ck_ttl_ptl08_approval_decision_v2 CHECK (decision IN ('APPROVED','REJECTED')),
    CONSTRAINT ck_ttl_ptl08_approval_version_v2 CHECK (publication_version >= 1),
    CONSTRAINT ck_ttl_ptl08_approval_hash_v2 CHECK (length(disclosure_sha256) = 64),
    CONSTRAINT ck_ttl_ptl08_rejection_reason_v2
        CHECK (decision <> 'REJECTED' OR length(btrim(decision_reason)) > 0),
    CONSTRAINT fk_ttl_ptl08_approval_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl08_approval_actor_v2
        FOREIGN KEY (actor_user_id) REFERENCES public.users (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ttl_ptl08_approvals_publication_v2
    ON public.ttl_ptl_publication_approvals_v2 (workspace_id, publication_id, publication_version);

-- 3. Immutable link from a new DRAFT publication to the prior publication.
CREATE TABLE public.ttl_ptl_publication_revision_links_v2 (
    revision_id uuid NOT NULL DEFAULT pg_catalog.gen_random_uuid(),
    workspace_id integer NOT NULL,
    new_publication_id uuid NOT NULL,
    previous_publication_id uuid NOT NULL,
    revision_reason varchar(2000) NOT NULL,
    created_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT ttl_ptl_publication_revision_links_v2_pkey PRIMARY KEY (revision_id),
    CONSTRAINT fk_ttl_ptl08_revision_new_publication_v2
        FOREIGN KEY (workspace_id, new_publication_id)
        REFERENCES public.ttl_ptl_publications_v2 (workspace_id, publication_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl08_revision_previous_publication_v2
        FOREIGN KEY (workspace_id, previous_publication_id)
        REFERENCES public.ttl_ptl_publications_v2 (workspace_id, publication_id) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_ptl08_revision_new_v2 UNIQUE (workspace_id, new_publication_id),
    CONSTRAINT uq_ttl_ptl08_revision_previous_v2 UNIQUE (workspace_id, previous_publication_id),
    CONSTRAINT ck_ttl_ptl08_revision_distinct_v2 CHECK (new_publication_id <> previous_publication_id),
    CONSTRAINT fk_ttl_ptl08_revision_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl08_revision_creator_v2
        FOREIGN KEY (created_by_user_id) REFERENCES public.users (id) ON DELETE RESTRICT
);

-- 4. Append-only opaque recipient grants; only a one-way token hash is stored.
CREATE TABLE public.ttl_ptl_recipient_grants_v2 (
    grant_id uuid NOT NULL DEFAULT pg_catalog.gen_random_uuid(),
    workspace_id integer NOT NULL,
    publication_id uuid NOT NULL,
    publication_version integer NOT NULL,
    disclosure_snapshot_id uuid NOT NULL,
    disclosure_sha256 varchar(64) NOT NULL,
    audience_class varchar(32) NOT NULL,
    purpose_code varchar(64) NOT NULL,
    recipient_reference_sha256 varchar(64) NOT NULL,
    token_sha256 varchar(64) NOT NULL,
    issued_by_user_id integer NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT ttl_ptl_recipient_grants_v2_pkey PRIMARY KEY (grant_id),
    CONSTRAINT fk_ttl_ptl08_grant_publication_v2
        FOREIGN KEY (workspace_id, publication_id)
        REFERENCES public.ttl_ptl_publications_v2 (workspace_id, publication_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl08_grant_snapshot_hash_v2
        FOREIGN KEY (workspace_id, disclosure_snapshot_id, disclosure_sha256)
        REFERENCES public.ttl_ptl_publication_disclosure_snapshots_v2
            (workspace_id, snapshot_id, disclosure_sha256) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_ptl08_grant_workspace_id_v2 UNIQUE (workspace_id, grant_id),
    CONSTRAINT ttl_ptl_recipient_grants_v2_token_sha256_key UNIQUE (token_sha256),
    CONSTRAINT ck_ttl_ptl08_grant_version_v2 CHECK (publication_version >= 1),
    CONSTRAINT ck_ttl_ptl08_grant_disclosure_hash_v2 CHECK (length(disclosure_sha256) = 64),
    CONSTRAINT ck_ttl_ptl08_grant_recipient_hash_v2 CHECK (length(recipient_reference_sha256) = 64),
    CONSTRAINT ck_ttl_ptl08_grant_token_hash_v2 CHECK (length(token_sha256) = 64),
    CONSTRAINT ck_ttl_ptl08_grant_audience_purpose_v2 CHECK (
        (audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR
        (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR
        (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR
        (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR
        (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')
    ),
    CONSTRAINT fk_ttl_ptl08_grant_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl08_grant_issuer_v2
        FOREIGN KEY (issued_by_user_id) REFERENCES public.users (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ttl_ptl08_grants_publication_v2
    ON public.ttl_ptl_recipient_grants_v2 (workspace_id, publication_id, expires_at);

-- 5. Append-only revocation ledger for recipient grants.
CREATE TABLE public.ttl_ptl_recipient_grant_events_v2 (
    event_id uuid NOT NULL DEFAULT pg_catalog.gen_random_uuid(),
    workspace_id integer NOT NULL,
    grant_id uuid NOT NULL,
    event_type varchar(16) NOT NULL,
    reason varchar(2000) NOT NULL,
    actor_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT ttl_ptl_recipient_grant_events_v2_pkey PRIMARY KEY (event_id),
    CONSTRAINT fk_ttl_ptl08_grant_event_grant_v2
        FOREIGN KEY (workspace_id, grant_id)
        REFERENCES public.ttl_ptl_recipient_grants_v2 (workspace_id, grant_id) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_ptl08_grant_event_type_v2 UNIQUE (workspace_id, grant_id, event_type),
    CONSTRAINT ck_ttl_ptl08_grant_event_type_v2 CHECK (event_type = 'REVOKED'),
    CONSTRAINT ck_ttl_ptl08_grant_event_reason_v2 CHECK (length(btrim(reason)) > 0),
    CONSTRAINT fk_ttl_ptl08_grant_event_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl08_grant_event_actor_v2
        FOREIGN KEY (actor_user_id) REFERENCES public.users (id) ON DELETE RESTRICT
);

-- 6. Append-only, per-publication hash-chained governance event ledger.
CREATE TABLE public.ttl_ptl_publication_governance_events_v2 (
    event_id uuid NOT NULL DEFAULT pg_catalog.gen_random_uuid(),
    workspace_id integer NOT NULL,
    publication_id uuid NOT NULL,
    event_sequence integer NOT NULL,
    event_type varchar(48) NOT NULL,
    actor_user_id integer NOT NULL,
    disclosure_snapshot_id uuid,
    recipient_grant_id uuid,
    event_payload jsonb NOT NULL,
    previous_event_sha256 varchar(64),
    event_sha256 varchar(64) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT ttl_ptl_publication_governance_events_v2_pkey PRIMARY KEY (event_id),
    CONSTRAINT fk_ttl_ptl08_event_publication_v2
        FOREIGN KEY (workspace_id, publication_id)
        REFERENCES public.ttl_ptl_publications_v2 (workspace_id, publication_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl08_event_snapshot_v2
        FOREIGN KEY (workspace_id, disclosure_snapshot_id)
        REFERENCES public.ttl_ptl_publication_disclosure_snapshots_v2 (workspace_id, snapshot_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl08_event_grant_v2
        FOREIGN KEY (workspace_id, recipient_grant_id)
        REFERENCES public.ttl_ptl_recipient_grants_v2 (workspace_id, grant_id) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_ptl08_event_sequence_v2 UNIQUE (workspace_id, publication_id, event_sequence),
    CONSTRAINT ck_ttl_ptl08_event_sequence_v2 CHECK (event_sequence >= 1),
    CONSTRAINT ck_ttl_ptl08_event_hash_v2 CHECK (length(event_sha256) = 64),
    CONSTRAINT ck_ttl_ptl08_event_previous_hash_v2 CHECK (previous_event_sha256 IS NULL OR length(previous_event_sha256) = 64),
    CONSTRAINT fk_ttl_ptl08_event_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl08_event_actor_v2
        FOREIGN KEY (actor_user_id) REFERENCES public.users (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ttl_ptl08_events_publication_v2
    ON public.ttl_ptl_publication_governance_events_v2 (workspace_id, publication_id, event_sequence);

-- 7. Append-only successful recipient disclosure access ledger.
-- Deliberately does not store bearer tokens, plaintext recipient references, IPs or user agents.
CREATE TABLE public.ttl_ptl_recipient_access_events_v2 (
    event_id uuid NOT NULL DEFAULT pg_catalog.gen_random_uuid(),
    workspace_id integer NOT NULL,
    publication_id uuid NOT NULL,
    grant_id uuid NOT NULL,
    disclosure_snapshot_id uuid NOT NULL,
    publication_version integer NOT NULL,
    audience_class varchar(32) NOT NULL,
    purpose_code varchar(64) NOT NULL,
    recipient_reference_sha256 varchar(64) NOT NULL,
    accessed_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT ttl_ptl_recipient_access_events_v2_pkey PRIMARY KEY (event_id),
    CONSTRAINT fk_ttl_ptl09_access_publication_v2
        FOREIGN KEY (workspace_id, publication_id)
        REFERENCES public.ttl_ptl_publications_v2 (workspace_id, publication_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl09_access_grant_v2
        FOREIGN KEY (workspace_id, grant_id)
        REFERENCES public.ttl_ptl_recipient_grants_v2 (workspace_id, grant_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl09_access_snapshot_v2
        FOREIGN KEY (workspace_id, disclosure_snapshot_id)
        REFERENCES public.ttl_ptl_publication_disclosure_snapshots_v2 (workspace_id, snapshot_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl09_access_publication_version_v2 CHECK (publication_version >= 1),
    CONSTRAINT ck_ttl_ptl09_access_recipient_hash_v2 CHECK (length(recipient_reference_sha256) = 64),
    CONSTRAINT ck_ttl_ptl09_access_audience_purpose_v2 CHECK (
        (audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR
        (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR
        (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR
        (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR
        (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')
    ),
    CONSTRAINT fk_ttl_ptl09_access_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces (id) ON DELETE CASCADE
);
CREATE INDEX ix_ttl_ptl09_access_workspace_publication_time_v2
    ON public.ttl_ptl_recipient_access_events_v2 (workspace_id, publication_id, accessed_at);
CREATE INDEX ix_ttl_ptl09_access_workspace_grant_time_v2
    ON public.ttl_ptl_recipient_access_events_v2 (workspace_id, grant_id, accessed_at);

-- Ownership is explicit. All seven tables are new and have no historical rows.
ALTER TABLE public.ttl_ptl_publication_disclosure_snapshots_v2 OWNER TO neondb_owner;
ALTER TABLE public.ttl_ptl_publication_approvals_v2 OWNER TO neondb_owner;
ALTER TABLE public.ttl_ptl_publication_revision_links_v2 OWNER TO neondb_owner;
ALTER TABLE public.ttl_ptl_recipient_grants_v2 OWNER TO neondb_owner;
ALTER TABLE public.ttl_ptl_recipient_grant_events_v2 OWNER TO neondb_owner;
ALTER TABLE public.ttl_ptl_publication_governance_events_v2 OWNER TO neondb_owner;
ALTER TABLE public.ttl_ptl_recipient_access_events_v2 OWNER TO neondb_owner;

-- 8. Workspace RLS on every new relation; forced even for table owner.
ALTER TABLE public.ttl_ptl_publication_disclosure_snapshots_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publication_disclosure_snapshots_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publication_approvals_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publication_approvals_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publication_revision_links_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publication_revision_links_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_recipient_grants_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_recipient_grants_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_recipient_grant_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_recipient_grant_events_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publication_governance_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_publication_governance_events_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_recipient_access_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_recipient_access_events_v2 FORCE ROW LEVEL SECURITY;

-- 9. Explicitly remove default/PUBLIC/runtime grants before assigning least privilege.
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_publication_disclosure_snapshots_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_publication_approvals_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_publication_revision_links_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_recipient_grants_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_recipient_grant_events_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_publication_governance_events_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_recipient_access_events_v2 FROM PUBLIC, ttl_app_runtime;

GRANT SELECT ON TABLE public.ttl_ptl_publication_disclosure_snapshots_v2 TO ttl_app_runtime;
GRANT INSERT (snapshot_id, workspace_id, publication_id, publication_version, source_snapshot_id, source_snapshot_sha256,
              audience_class, purpose_code, policy_version, permitted_fields, redacted_fields, disclosure_payload,
              disclosure_sha256, created_by_user_id)
    ON TABLE public.ttl_ptl_publication_disclosure_snapshots_v2 TO ttl_app_runtime;

GRANT SELECT ON TABLE public.ttl_ptl_publication_approvals_v2 TO ttl_app_runtime;
GRANT INSERT (approval_id, workspace_id, publication_id, publication_version, disclosure_snapshot_id, disclosure_sha256,
              approval_stage, decision, decision_reason, actor_user_id)
    ON TABLE public.ttl_ptl_publication_approvals_v2 TO ttl_app_runtime;

GRANT SELECT ON TABLE public.ttl_ptl_publication_revision_links_v2 TO ttl_app_runtime;
GRANT INSERT (revision_id, workspace_id, new_publication_id, previous_publication_id, revision_reason, created_by_user_id)
    ON TABLE public.ttl_ptl_publication_revision_links_v2 TO ttl_app_runtime;

GRANT SELECT ON TABLE public.ttl_ptl_recipient_grants_v2 TO ttl_app_runtime;
GRANT INSERT (grant_id, workspace_id, publication_id, publication_version, disclosure_snapshot_id, disclosure_sha256,
              audience_class, purpose_code, recipient_reference_sha256, token_sha256, issued_by_user_id, expires_at)
    ON TABLE public.ttl_ptl_recipient_grants_v2 TO ttl_app_runtime;

GRANT SELECT ON TABLE public.ttl_ptl_recipient_grant_events_v2 TO ttl_app_runtime;
GRANT INSERT (event_id, workspace_id, grant_id, event_type, reason, actor_user_id)
    ON TABLE public.ttl_ptl_recipient_grant_events_v2 TO ttl_app_runtime;

GRANT SELECT ON TABLE public.ttl_ptl_publication_governance_events_v2 TO ttl_app_runtime;
GRANT INSERT (event_id, workspace_id, publication_id, event_sequence, event_type, actor_user_id,
              disclosure_snapshot_id, recipient_grant_id, event_payload, previous_event_sha256, event_sha256)
    ON TABLE public.ttl_ptl_publication_governance_events_v2 TO ttl_app_runtime;

-- The recipient-access ledger is SELECT-only for runtime. The separate SECURITY DEFINER
-- recipient resolver inserts successful access records as neondb_owner.
GRANT SELECT ON TABLE public.ttl_ptl_recipient_access_events_v2 TO ttl_app_runtime;

-- 10. Permissive workspace policies plus restrictive actor-attribution INSERT policies.
CREATE POLICY ttl_ptl08_disclosure_workspace_scope_v2
    ON public.ttl_ptl_publication_disclosure_snapshots_v2
    FOR ALL TO ttl_app_runtime
    USING (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_ptl08_disclosure_actor_insert_v2
    ON public.ttl_ptl_publication_disclosure_snapshots_v2
    AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (created_by_user_id = NULLIF(pg_catalog.current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl08_approval_workspace_scope_v2
    ON public.ttl_ptl_publication_approvals_v2
    FOR ALL TO ttl_app_runtime
    USING (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_ptl08_approval_actor_insert_v2
    ON public.ttl_ptl_publication_approvals_v2
    AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (actor_user_id = NULLIF(pg_catalog.current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl08_revision_workspace_scope_v2
    ON public.ttl_ptl_publication_revision_links_v2
    FOR ALL TO ttl_app_runtime
    USING (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_ptl08_revision_actor_insert_v2
    ON public.ttl_ptl_publication_revision_links_v2
    AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (created_by_user_id = NULLIF(pg_catalog.current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl08_grant_workspace_scope_v2
    ON public.ttl_ptl_recipient_grants_v2
    FOR ALL TO ttl_app_runtime
    USING (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_ptl08_grant_actor_insert_v2
    ON public.ttl_ptl_recipient_grants_v2
    AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (issued_by_user_id = NULLIF(pg_catalog.current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl08_grant_event_workspace_scope_v2
    ON public.ttl_ptl_recipient_grant_events_v2
    FOR ALL TO ttl_app_runtime
    USING (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_ptl08_grant_event_actor_insert_v2
    ON public.ttl_ptl_recipient_grant_events_v2
    AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (actor_user_id = NULLIF(pg_catalog.current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl08_event_workspace_scope_v2
    ON public.ttl_ptl_publication_governance_events_v2
    FOR ALL TO ttl_app_runtime
    USING (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_ptl08_event_actor_insert_v2
    ON public.ttl_ptl_publication_governance_events_v2
    AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (actor_user_id = NULLIF(pg_catalog.current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl09_access_workspace_select_v2
    ON public.ttl_ptl_recipient_access_events_v2
    FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer);

-- 11. Shared immutable-row/immutable-table trigger guard. UPDATE, DELETE and TRUNCATE fail.
CREATE FUNCTION public.ttl_ptl08_reject_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog'
AS $ptl_ptl08_immutable$
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'PTL_APPEND_ONLY_MUTATION_REJECTED: operation % on %.%',
            TG_OP, TG_TABLE_SCHEMA, TG_TABLE_NAME
            USING ERRCODE = '55000';
    END IF;
    RAISE EXCEPTION 'PTL_APPEND_ONLY_UNSUPPORTED_TRIGGER_OPERATION: %', TG_OP
        USING ERRCODE = '55000';
    RETURN NULL;
END;
$ptl_ptl08_immutable$;
ALTER FUNCTION public.ttl_ptl08_reject_mutation_v2() OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ptl08_reject_mutation_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ptl08_reject_mutation_v2() FROM ttl_app_runtime;
COMMENT ON FUNCTION public.ttl_ptl08_reject_mutation_v2() IS
    'PTL-08/09 append-only guard: rejects UPDATE, DELETE and TRUNCATE on PTL governance ledgers.';

-- Attach both row-level UPDATE/DELETE and statement-level TRUNCATE guards to all seven append-only relations.
CREATE TRIGGER trg_ptl08_disclosure_reject_update_delete_v2
    BEFORE UPDATE OR DELETE ON public.ttl_ptl_publication_disclosure_snapshots_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ptl08_disclosure_reject_truncate_v2
    BEFORE TRUNCATE ON public.ttl_ptl_publication_disclosure_snapshots_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();

CREATE TRIGGER trg_ptl08_approval_reject_update_delete_v2
    BEFORE UPDATE OR DELETE ON public.ttl_ptl_publication_approvals_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ptl08_approval_reject_truncate_v2
    BEFORE TRUNCATE ON public.ttl_ptl_publication_approvals_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();

CREATE TRIGGER trg_ptl08_revision_reject_update_delete_v2
    BEFORE UPDATE OR DELETE ON public.ttl_ptl_publication_revision_links_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ptl08_revision_reject_truncate_v2
    BEFORE TRUNCATE ON public.ttl_ptl_publication_revision_links_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();

CREATE TRIGGER trg_ptl08_grant_reject_update_delete_v2
    BEFORE UPDATE OR DELETE ON public.ttl_ptl_recipient_grants_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ptl08_grant_reject_truncate_v2
    BEFORE TRUNCATE ON public.ttl_ptl_recipient_grants_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();

CREATE TRIGGER trg_ptl08_grant_event_reject_update_delete_v2
    BEFORE UPDATE OR DELETE ON public.ttl_ptl_recipient_grant_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ptl08_grant_event_reject_truncate_v2
    BEFORE TRUNCATE ON public.ttl_ptl_recipient_grant_events_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();

CREATE TRIGGER trg_ptl08_event_reject_update_delete_v2
    BEFORE UPDATE OR DELETE ON public.ttl_ptl_publication_governance_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ptl08_event_reject_truncate_v2
    BEFORE TRUNCATE ON public.ttl_ptl_publication_governance_events_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();

CREATE TRIGGER trg_ptl09_access_reject_update_delete_v2
    BEFORE UPDATE OR DELETE ON public.ttl_ptl_recipient_access_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ptl09_access_reject_truncate_v2
    BEFORE TRUNCATE ON public.ttl_ptl_recipient_access_events_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();

COMMIT;

SELECT 'PTL_GOVERNANCE_SCHEMA_AND_IMMUTABILITY_INSTALLED' AS installation_result,
       current_database() AS database_name,
       current_user AS operator_role;
