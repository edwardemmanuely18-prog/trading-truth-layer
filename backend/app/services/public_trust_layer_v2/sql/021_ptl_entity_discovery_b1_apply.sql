-- TTL PTL Entity Discovery B1 — explicit Neon schema installation.
-- First-install only. Does not alter existing PTL, IEC, Evidence Registry,
-- Billing V2, Entitlements V2, IIS, or provider-acquisition tables.

BEGIN;

DO $$
DECLARE
    missing_objects text[] := ARRAY[]::text[];
    existing_targets text[] := ARRAY[]::text[];
    item text;
BEGIN
    FOREACH item IN ARRAY ARRAY[
        'public.workspaces',
        'public.users',
        'public.ttl_ptl_subjects_v2',
        'public.iec_institutional_profiles',
        'public.v2_evidence_registry'
    ] LOOP
        IF to_regclass(item) IS NULL THEN
            missing_objects := array_append(missing_objects, item);
        END IF;
    END LOOP;
    IF cardinality(missing_objects) > 0 THEN
        RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_B1_MISSING_PARENT_OBJECTS:%', array_to_string(missing_objects, ',');
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN
        RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_B1_RUNTIME_ROLE_MISSING:ttl_app_runtime';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'ttl_app_runtime'
          AND (rolsuper OR rolbypassrls)
    ) THEN
        RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_B1_RUNTIME_ROLE_BYPASSES_RLS:ttl_app_runtime';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public' AND t.relname = 'ttl_ptl_subjects_v2'
          AND c.contype IN ('u','p')
          AND pg_get_constraintdef(c.oid) LIKE '%UNIQUE (workspace_id, subject_id)%'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public' AND t.relname = 'iec_institutional_profiles'
          AND c.contype IN ('u','p')
          AND pg_get_constraintdef(c.oid) LIKE '%UNIQUE (workspace_id, institutional_profile_id)%'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public' AND t.relname = 'v2_evidence_registry'
          AND c.contype = 'p'
          AND pg_get_constraintdef(c.oid) LIKE '%PRIMARY KEY (canonical_evidence_id)%'
    ) THEN
        RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_B1_PARENT_KEY_CONTRACT_MISMATCH';
    END IF;

    FOREACH item IN ARRAY ARRAY[
        'ttl_ptl_entity_discovery_runs_v2',
        'ttl_ptl_entity_discovery_candidates_v2',
        'ttl_ptl_entity_source_identifiers_v2',
        'ttl_ptl_entity_evidence_observations_v2',
        'ttl_ptl_source_relationship_observations_v2',
        'ttl_ptl_entity_discovery_decisions_v2'
    ] LOOP
        IF to_regclass('public.' || item) IS NOT NULL THEN
            existing_targets := array_append(existing_targets, item);
        END IF;
    END LOOP;
    IF cardinality(existing_targets) > 0 THEN
        RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_B1_TARGET_ALREADY_EXISTS:%; stop and reconcile instead of rerunning', array_to_string(existing_targets, ',');
    END IF;
END $$;

CREATE TABLE public.ttl_ptl_entity_discovery_runs_v2 (
    discovery_run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    institution_subject_id uuid NOT NULL,
    iec_institutional_profile_id varchar(128) NOT NULL,
    algorithm_version varchar(32) NOT NULL,
    run_status varchar(20) NOT NULL DEFAULT 'QUEUED',
    source_connection_count integer NOT NULL DEFAULT 0,
    evidence_source_count integer NOT NULL DEFAULT 0,
    registry_records_scanned integer NOT NULL DEFAULT 0,
    candidate_count integer NOT NULL DEFAULT 0,
    conflict_count integer NOT NULL DEFAULT 0,
    unresolved_relationship_count integer NOT NULL DEFAULT 0,
    evidence_registered_at_watermark timestamptz NULL,
    evidence_id_watermark varchar(255) NULL,
    query_started_at timestamptz NULL,
    query_completed_at timestamptz NULL,
    error_code varchar(96) NULL,
    run_context_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    updated_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_ttl_ptl_ed_run_workspace_id_v2 UNIQUE (workspace_id, discovery_run_id),
    CONSTRAINT fk_ttl_ptl_ed_run_institution_workspace_v2
        FOREIGN KEY (workspace_id, institution_subject_id)
        REFERENCES public.ttl_ptl_subjects_v2(workspace_id, subject_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_run_iec_profile_workspace_v2
        FOREIGN KEY (workspace_id, iec_institutional_profile_id)
        REFERENCES public.iec_institutional_profiles(workspace_id, institutional_profile_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_ptl_ed_run_status_v2
        CHECK (run_status IN ('QUEUED','RUNNING','COMPLETED','PARTIAL','FAILED','CANCELLED')),
    CONSTRAINT ck_ttl_ptl_ed_run_algorithm_v2
        CHECK (length(trim(algorithm_version)) BETWEEN 1 AND 32),
    CONSTRAINT ck_ttl_ptl_ed_run_counts_v2
        CHECK (
            source_connection_count >= 0 AND evidence_source_count >= 0
            AND registry_records_scanned >= 0 AND candidate_count >= 0
            AND conflict_count >= 0 AND unresolved_relationship_count >= 0
        ),
    CONSTRAINT ck_ttl_ptl_ed_run_time_range_v2
        CHECK (query_completed_at IS NULL OR query_started_at IS NULL OR query_completed_at >= query_started_at)
);

CREATE TABLE public.ttl_ptl_entity_discovery_candidates_v2 (
    candidate_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    institutional_profile_id varchar(128) NOT NULL,
    entity_kind varchar(16) NOT NULL,
    identity_key_sha256 char(64) NOT NULL,
    candidate_status varchar(24) NOT NULL DEFAULT 'DISCOVERED',
    candidate_display_name varchar(200) NULL,
    candidate_legal_name varchar(200) NULL,
    name_resolution_state varchar(16) NOT NULL DEFAULT 'UNKNOWN',
    proposed_subject_id uuid NULL,
    accepted_subject_id uuid NULL,
    first_seen_run_id uuid NULL,
    last_seen_run_id uuid NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    version_number integer NOT NULL DEFAULT 1,
    candidate_context_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    updated_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_ttl_ptl_ed_candidate_scope_id_v2 UNIQUE (workspace_id, institutional_profile_id, candidate_id),
    CONSTRAINT uq_ttl_ptl_ed_candidate_identity_v2 UNIQUE (workspace_id, institutional_profile_id, entity_kind, identity_key_sha256),
    CONSTRAINT fk_ttl_ptl_ed_candidate_profile_workspace_v2
        FOREIGN KEY (workspace_id, institutional_profile_id)
        REFERENCES public.iec_institutional_profiles(workspace_id, institutional_profile_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_candidate_accepted_subject_v2
        FOREIGN KEY (workspace_id, accepted_subject_id)
        REFERENCES public.ttl_ptl_subjects_v2(workspace_id, subject_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_candidate_proposed_subject_v2
        FOREIGN KEY (workspace_id, proposed_subject_id)
        REFERENCES public.ttl_ptl_subjects_v2(workspace_id, subject_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_candidate_first_run_v2
        FOREIGN KEY (workspace_id, first_seen_run_id)
        REFERENCES public.ttl_ptl_entity_discovery_runs_v2(workspace_id, discovery_run_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_candidate_last_run_v2
        FOREIGN KEY (workspace_id, last_seen_run_id)
        REFERENCES public.ttl_ptl_entity_discovery_runs_v2(workspace_id, discovery_run_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_ptl_ed_candidate_kind_v2 CHECK (entity_kind IN ('FUND','STRATEGY')),
    CONSTRAINT ck_ttl_ptl_ed_candidate_status_v2
        CHECK (candidate_status IN ('DISCOVERED','NEEDS_REVIEW','IDENTITY_CONFLICT','MATCH_PROPOSED','LINKED','REJECTED','SUPERSEDED')),
    CONSTRAINT ck_ttl_ptl_ed_candidate_name_state_v2
        CHECK (name_resolution_state IN ('UNKNOWN','OBSERVED','CONFLICTED','REVIEWED')),
    CONSTRAINT ck_ttl_ptl_ed_candidate_identity_hash_v2
        CHECK (length(identity_key_sha256) = 64),
    CONSTRAINT ck_ttl_ptl_ed_candidate_link_target_v2
        CHECK (candidate_status <> 'LINKED' OR accepted_subject_id IS NOT NULL),
    CONSTRAINT ck_ttl_ptl_ed_candidate_version_v2 CHECK (version_number >= 1)
);

CREATE TABLE public.ttl_ptl_entity_source_identifiers_v2 (
    identifier_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    institutional_profile_id varchar(128) NOT NULL,
    candidate_id uuid NOT NULL,
    entity_kind varchar(16) NOT NULL,
    source_namespace_key varchar(255) NOT NULL,
    source_system_id varchar(128) NULL,
    source_system_key varchar(128) NULL,
    provider_id varchar(255) NULL,
    native_entity_id varchar(512) NOT NULL,
    native_entity_id_sha256 char(64) NOT NULL,
    native_entity_type varchar(128) NULL,
    source_name varchar(200) NULL,
    identifier_status varchar(16) NOT NULL DEFAULT 'OBSERVED',
    is_primary boolean NOT NULL DEFAULT false,
    first_seen_run_id uuid NULL,
    last_seen_run_id uuid NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    created_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    updated_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_ttl_ptl_ed_identifier_scope_id_v2 UNIQUE (workspace_id, institutional_profile_id, identifier_id),
    CONSTRAINT uq_ttl_ptl_ed_identifier_native_v2
        UNIQUE (workspace_id, institutional_profile_id, entity_kind, source_namespace_key, native_entity_id_sha256),
    CONSTRAINT fk_ttl_ptl_ed_identifier_profile_v2
        FOREIGN KEY (workspace_id, institutional_profile_id)
        REFERENCES public.iec_institutional_profiles(workspace_id, institutional_profile_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_identifier_candidate_v2
        FOREIGN KEY (workspace_id, institutional_profile_id, candidate_id)
        REFERENCES public.ttl_ptl_entity_discovery_candidates_v2(workspace_id, institutional_profile_id, candidate_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_identifier_first_run_v2
        FOREIGN KEY (workspace_id, first_seen_run_id)
        REFERENCES public.ttl_ptl_entity_discovery_runs_v2(workspace_id, discovery_run_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_identifier_last_run_v2
        FOREIGN KEY (workspace_id, last_seen_run_id)
        REFERENCES public.ttl_ptl_entity_discovery_runs_v2(workspace_id, discovery_run_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_ptl_ed_identifier_kind_v2 CHECK (entity_kind IN ('FUND','STRATEGY')),
    CONSTRAINT ck_ttl_ptl_ed_identifier_status_v2
        CHECK (identifier_status IN ('OBSERVED','CONFIRMED','CONFLICTED','REJECTED','RETIRED')),
    CONSTRAINT ck_ttl_ptl_ed_identifier_namespace_v2
        CHECK (length(trim(source_namespace_key)) BETWEEN 1 AND 255),
    CONSTRAINT ck_ttl_ptl_ed_identifier_native_id_v2
        CHECK (length(trim(native_entity_id)) BETWEEN 1 AND 512),
    CONSTRAINT ck_ttl_ptl_ed_identifier_native_hash_v2
        CHECK (length(native_entity_id_sha256) = 64)
);

CREATE TABLE public.ttl_ptl_entity_evidence_observations_v2 (
    observation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    institutional_profile_id varchar(128) NOT NULL,
    discovery_run_id uuid NOT NULL,
    candidate_id uuid NOT NULL,
    canonical_evidence_id varchar(255) NOT NULL,
    evidence_version integer NOT NULL,
    evidence_hash varchar(128) NOT NULL,
    provider_id varchar(255) NULL,
    source_system_id varchar(128) NULL,
    source_system_key varchar(128) NULL,
    source_node_id varchar(128) NULL,
    psc_id varchar(128) NULL,
    connection_id varchar(255) NULL,
    source_record_type varchar(128) NOT NULL,
    source_record_id varchar(512) NOT NULL,
    observed_at timestamptz NULL,
    effective_at timestamptz NULL,
    evidence_registered_at timestamptz NOT NULL,
    observation_kind varchar(24) NOT NULL,
    source_field_path varchar(512) NOT NULL,
    source_field_value text NOT NULL,
    value_fingerprint char(64) NOT NULL,
    observation_fingerprint char(64) NOT NULL,
    recorded_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_ttl_ptl_ed_evidence_observation_v2
        UNIQUE (workspace_id, discovery_run_id, observation_fingerprint),
    CONSTRAINT fk_ttl_ptl_ed_evidence_profile_v2
        FOREIGN KEY (workspace_id, institutional_profile_id)
        REFERENCES public.iec_institutional_profiles(workspace_id, institutional_profile_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_evidence_candidate_v2
        FOREIGN KEY (workspace_id, institutional_profile_id, candidate_id)
        REFERENCES public.ttl_ptl_entity_discovery_candidates_v2(workspace_id, institutional_profile_id, candidate_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_evidence_run_v2
        FOREIGN KEY (workspace_id, discovery_run_id)
        REFERENCES public.ttl_ptl_entity_discovery_runs_v2(workspace_id, discovery_run_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_evidence_registry_record_v2
        FOREIGN KEY (canonical_evidence_id)
        REFERENCES public.v2_evidence_registry(canonical_evidence_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_ptl_ed_evidence_version_v2 CHECK (evidence_version >= 1),
    CONSTRAINT ck_ttl_ptl_ed_evidence_kind_v2
        CHECK (observation_kind IN ('IDENTIFIER','DISPLAY_NAME','LEGAL_NAME','SCOPE_REFERENCE','OTHER')),
    CONSTRAINT ck_ttl_ptl_ed_evidence_record_type_v2
        CHECK (length(trim(source_record_type)) BETWEEN 1 AND 128),
    CONSTRAINT ck_ttl_ptl_ed_evidence_record_id_v2
        CHECK (length(trim(source_record_id)) BETWEEN 1 AND 512),
    CONSTRAINT ck_ttl_ptl_ed_evidence_field_path_v2
        CHECK (length(trim(source_field_path)) BETWEEN 1 AND 512),
    CONSTRAINT ck_ttl_ptl_ed_evidence_field_value_v2
        CHECK (length(trim(source_field_value)) BETWEEN 1 AND 512),
    CONSTRAINT ck_ttl_ptl_ed_evidence_value_hash_v2
        CHECK (length(value_fingerprint) = 64),
    CONSTRAINT ck_ttl_ptl_ed_evidence_observation_hash_v2
        CHECK (length(observation_fingerprint) = 64)
);

CREATE TABLE public.ttl_ptl_source_relationship_observations_v2 (
    source_relationship_observation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    institutional_profile_id varchar(128) NOT NULL,
    discovery_run_id uuid NOT NULL,
    canonical_evidence_id varchar(255) NOT NULL,
    evidence_version integer NOT NULL,
    evidence_hash varchar(128) NOT NULL,
    provider_id varchar(255) NULL,
    source_system_id varchar(128) NULL,
    source_system_key varchar(128) NOT NULL,
    source_node_id varchar(128) NULL,
    psc_id varchar(128) NULL,
    connection_id varchar(255) NULL,
    source_record_type varchar(128) NOT NULL,
    source_record_id varchar(512) NOT NULL,
    source_relationship_id varchar(128) NULL,
    relationship_type_raw varchar(128) NULL,
    parent_entity_ref varchar(512) NULL,
    child_entity_ref varchar(512) NULL,
    parent_candidate_id uuid NULL,
    child_candidate_id uuid NULL,
    relationship_id_field_path varchar(512) NULL,
    relationship_type_field_path varchar(512) NULL,
    parent_ref_field_path varchar(512) NULL,
    child_ref_field_path varchar(512) NULL,
    observed_at timestamptz NULL,
    evidence_registered_at timestamptz NOT NULL,
    observation_fingerprint char(64) NOT NULL,
    recorded_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_ttl_ptl_ed_source_rel_observation_v2
        UNIQUE (workspace_id, institutional_profile_id, discovery_run_id, observation_fingerprint),
    CONSTRAINT uq_ttl_ptl_ed_source_rel_scope_id_v2
        UNIQUE (workspace_id, institutional_profile_id, source_relationship_observation_id),
    CONSTRAINT fk_ttl_ptl_ed_source_rel_profile_v2
        FOREIGN KEY (workspace_id, institutional_profile_id)
        REFERENCES public.iec_institutional_profiles(workspace_id, institutional_profile_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_source_rel_run_v2
        FOREIGN KEY (workspace_id, discovery_run_id)
        REFERENCES public.ttl_ptl_entity_discovery_runs_v2(workspace_id, discovery_run_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_source_rel_parent_candidate_v2
        FOREIGN KEY (workspace_id, institutional_profile_id, parent_candidate_id)
        REFERENCES public.ttl_ptl_entity_discovery_candidates_v2(workspace_id, institutional_profile_id, candidate_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_source_rel_child_candidate_v2
        FOREIGN KEY (workspace_id, institutional_profile_id, child_candidate_id)
        REFERENCES public.ttl_ptl_entity_discovery_candidates_v2(workspace_id, institutional_profile_id, candidate_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_source_rel_registry_record_v2
        FOREIGN KEY (canonical_evidence_id)
        REFERENCES public.v2_evidence_registry(canonical_evidence_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_ptl_ed_source_rel_evidence_version_v2 CHECK (evidence_version >= 1),
    CONSTRAINT ck_ttl_ptl_ed_source_rel_hash_v2
        CHECK (length(observation_fingerprint) = 64),
    CONSTRAINT ck_ttl_ptl_ed_source_rel_distinct_candidates_v2
        CHECK (parent_candidate_id IS NULL OR child_candidate_id IS NULL OR parent_candidate_id <> child_candidate_id)
);

CREATE TABLE public.ttl_ptl_entity_discovery_decisions_v2 (
    decision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    institutional_profile_id varchar(128) NOT NULL,
    candidate_id uuid NULL,
    source_identifier_id uuid NULL,
    source_relationship_observation_id uuid NULL,
    decision_type varchar(40) NOT NULL,
    target_subject_id uuid NULL,
    target_candidate_id uuid NULL,
    rationale text NOT NULL,
    decision_context_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    decided_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_ttl_ptl_ed_decision_scope_id_v2 UNIQUE (workspace_id, institutional_profile_id, decision_id),
    CONSTRAINT fk_ttl_ptl_ed_decision_profile_v2
        FOREIGN KEY (workspace_id, institutional_profile_id)
        REFERENCES public.iec_institutional_profiles(workspace_id, institutional_profile_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_decision_candidate_v2
        FOREIGN KEY (workspace_id, institutional_profile_id, candidate_id)
        REFERENCES public.ttl_ptl_entity_discovery_candidates_v2(workspace_id, institutional_profile_id, candidate_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_decision_target_candidate_v2
        FOREIGN KEY (workspace_id, institutional_profile_id, target_candidate_id)
        REFERENCES public.ttl_ptl_entity_discovery_candidates_v2(workspace_id, institutional_profile_id, candidate_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_decision_target_subject_v2
        FOREIGN KEY (workspace_id, target_subject_id)
        REFERENCES public.ttl_ptl_subjects_v2(workspace_id, subject_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_decision_source_rel_v2
        FOREIGN KEY (workspace_id, institutional_profile_id, source_relationship_observation_id)
        REFERENCES public.ttl_ptl_source_relationship_observations_v2(workspace_id, institutional_profile_id, source_relationship_observation_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_ptl_ed_decision_identifier_v2
        FOREIGN KEY (workspace_id, institutional_profile_id, source_identifier_id)
        REFERENCES public.ttl_ptl_entity_source_identifiers_v2(workspace_id, institutional_profile_id, identifier_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_ptl_ed_decision_type_v2
        CHECK (decision_type IN (
            'LINK_EXISTING_SUBJECT', 'PROPOSE_SUBJECT_CREATION', 'REJECT_CANDIDATE',
            'CONFIRM_SOURCE_IDENTIFIER', 'REJECT_SOURCE_IDENTIFIER',
            'ACCEPT_SOURCE_RELATIONSHIP', 'REJECT_SOURCE_RELATIONSHIP',
            'REQUEST_CANDIDATE_MERGE'
        )),
    CONSTRAINT ck_ttl_ptl_ed_decision_target_v2
        CHECK (candidate_id IS NOT NULL OR source_relationship_observation_id IS NOT NULL OR source_identifier_id IS NOT NULL),
    CONSTRAINT ck_ttl_ptl_ed_decision_link_subject_v2
        CHECK (decision_type <> 'LINK_EXISTING_SUBJECT' OR (candidate_id IS NOT NULL AND target_subject_id IS NOT NULL)),
    CONSTRAINT ck_ttl_ptl_ed_decision_merge_target_v2
        CHECK (decision_type <> 'REQUEST_CANDIDATE_MERGE' OR (candidate_id IS NOT NULL AND target_candidate_id IS NOT NULL AND candidate_id <> target_candidate_id)),
    CONSTRAINT ck_ttl_ptl_ed_decision_rationale_v2
        CHECK (length(trim(rationale)) BETWEEN 3 AND 2000)
);

CREATE INDEX ix_ttl_ptl_ed_run_institution_created_v2
    ON public.ttl_ptl_entity_discovery_runs_v2 (workspace_id, iec_institutional_profile_id, created_at DESC);
CREATE INDEX ix_ttl_ptl_ed_run_status_created_v2
    ON public.ttl_ptl_entity_discovery_runs_v2 (workspace_id, run_status, created_at DESC);
CREATE INDEX ix_ttl_ptl_ed_candidate_institution_status_v2
    ON public.ttl_ptl_entity_discovery_candidates_v2 (workspace_id, institutional_profile_id, candidate_status, entity_kind);
CREATE INDEX ix_ttl_ptl_ed_candidate_accepted_subject_v2
    ON public.ttl_ptl_entity_discovery_candidates_v2 (workspace_id, accepted_subject_id);
CREATE INDEX ix_ttl_ptl_ed_identifier_candidate_v2
    ON public.ttl_ptl_entity_source_identifiers_v2 (workspace_id, institutional_profile_id, candidate_id);
CREATE INDEX ix_ttl_ptl_ed_evidence_candidate_v2
    ON public.ttl_ptl_entity_evidence_observations_v2 (workspace_id, institutional_profile_id, candidate_id, evidence_registered_at DESC);
CREATE INDEX ix_ttl_ptl_ed_evidence_run_v2
    ON public.ttl_ptl_entity_evidence_observations_v2 (workspace_id, discovery_run_id, evidence_registered_at DESC);
CREATE INDEX ix_ttl_ptl_ed_source_rel_run_v2
    ON public.ttl_ptl_source_relationship_observations_v2 (workspace_id, institutional_profile_id, discovery_run_id);
CREATE INDEX ix_ttl_ptl_ed_source_rel_parent_v2
    ON public.ttl_ptl_source_relationship_observations_v2 (workspace_id, institutional_profile_id, parent_candidate_id);
CREATE INDEX ix_ttl_ptl_ed_source_rel_child_v2
    ON public.ttl_ptl_source_relationship_observations_v2 (workspace_id, institutional_profile_id, child_candidate_id);
CREATE INDEX ix_ttl_ptl_ed_decision_candidate_v2
    ON public.ttl_ptl_entity_discovery_decisions_v2 (workspace_id, institutional_profile_id, candidate_id, created_at DESC);
CREATE INDEX ix_ttl_ptl_ed_decision_relationship_v2
    ON public.ttl_ptl_entity_discovery_decisions_v2 (workspace_id, institutional_profile_id, source_relationship_observation_id, created_at DESC);

-- Verify that each run belongs to a PTL Institution linked to this exact IEC profile.
CREATE OR REPLACE FUNCTION public.ttl_ptl_ed_validate_run_institution_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    resolved_subject_type text;
    resolved_profile_id text;
BEGIN
    SELECT subject_type, iec_institutional_profile_id
      INTO resolved_subject_type, resolved_profile_id
      FROM public.ttl_ptl_subjects_v2
     WHERE workspace_id = NEW.workspace_id
       AND subject_id = NEW.institution_subject_id;
    IF NOT FOUND
       OR resolved_subject_type <> 'INSTITUTION'
       OR resolved_profile_id IS DISTINCT FROM NEW.iec_institutional_profile_id THEN
        RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_INSTITUTION_SCOPE_INVALID'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_ttl_ptl_ed_validate_run_institution_v2
BEFORE INSERT OR UPDATE OF workspace_id, institution_subject_id, iec_institutional_profile_id
ON public.ttl_ptl_entity_discovery_runs_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_validate_run_institution_v2();

-- Prevent a Fund candidate from being linked to a Strategy subject and vice versa.
CREATE OR REPLACE FUNCTION public.ttl_ptl_ed_validate_candidate_subject_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    resolved_type text;
BEGIN
    IF NEW.accepted_subject_id IS NOT NULL THEN
        SELECT subject_type INTO resolved_type
          FROM public.ttl_ptl_subjects_v2
         WHERE workspace_id = NEW.workspace_id AND subject_id = NEW.accepted_subject_id;
        IF NOT FOUND OR resolved_type <> NEW.entity_kind THEN
            RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_ACCEPTED_SUBJECT_TYPE_MISMATCH'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    IF NEW.proposed_subject_id IS NOT NULL THEN
        SELECT subject_type INTO resolved_type
          FROM public.ttl_ptl_subjects_v2
         WHERE workspace_id = NEW.workspace_id AND subject_id = NEW.proposed_subject_id;
        IF NOT FOUND OR resolved_type <> NEW.entity_kind THEN
            RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_PROPOSED_SUBJECT_TYPE_MISMATCH'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_ttl_ptl_ed_validate_candidate_subject_v2
BEFORE INSERT OR UPDATE OF workspace_id, entity_kind, accepted_subject_id, proposed_subject_id
ON public.ttl_ptl_entity_discovery_candidates_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_validate_candidate_subject_v2();

-- The source identifier's entity kind must agree with its candidate.
CREATE OR REPLACE FUNCTION public.ttl_ptl_ed_validate_identifier_candidate_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    candidate_entity_kind text;
BEGIN
    SELECT entity_kind INTO candidate_entity_kind
      FROM public.ttl_ptl_entity_discovery_candidates_v2
     WHERE workspace_id = NEW.workspace_id
       AND institutional_profile_id = NEW.institutional_profile_id
       AND candidate_id = NEW.candidate_id;
    IF NOT FOUND OR candidate_entity_kind <> NEW.entity_kind THEN
        RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_IDENTIFIER_CANDIDATE_KIND_MISMATCH'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_ttl_ptl_ed_validate_identifier_candidate_v2
BEFORE INSERT OR UPDATE OF workspace_id, institutional_profile_id, candidate_id, entity_kind
ON public.ttl_ptl_entity_source_identifiers_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_validate_identifier_candidate_v2();

-- The run and candidate must always refer to the same linked IEC Institution.
CREATE OR REPLACE FUNCTION public.ttl_ptl_ed_validate_run_profile_scope_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    resolved_profile_id text;
BEGIN
    IF TG_TABLE_NAME = 'ttl_ptl_entity_discovery_candidates_v2' THEN
        IF NEW.first_seen_run_id IS NOT NULL THEN
            SELECT iec_institutional_profile_id INTO resolved_profile_id
              FROM public.ttl_ptl_entity_discovery_runs_v2
             WHERE workspace_id = NEW.workspace_id AND discovery_run_id = NEW.first_seen_run_id;
            IF NOT FOUND OR resolved_profile_id <> NEW.institutional_profile_id THEN
                RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_FIRST_RUN_PROFILE_MISMATCH' USING ERRCODE = '23514';
            END IF;
        END IF;
        IF NEW.last_seen_run_id IS NOT NULL THEN
            SELECT iec_institutional_profile_id INTO resolved_profile_id
              FROM public.ttl_ptl_entity_discovery_runs_v2
             WHERE workspace_id = NEW.workspace_id AND discovery_run_id = NEW.last_seen_run_id;
            IF NOT FOUND OR resolved_profile_id <> NEW.institutional_profile_id THEN
                RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_LAST_RUN_PROFILE_MISMATCH' USING ERRCODE = '23514';
            END IF;
        END IF;
    ELSIF TG_TABLE_NAME = 'ttl_ptl_entity_source_identifiers_v2' THEN
        IF NEW.first_seen_run_id IS NOT NULL THEN
            SELECT iec_institutional_profile_id INTO resolved_profile_id
              FROM public.ttl_ptl_entity_discovery_runs_v2
             WHERE workspace_id = NEW.workspace_id AND discovery_run_id = NEW.first_seen_run_id;
            IF NOT FOUND OR resolved_profile_id <> NEW.institutional_profile_id THEN
                RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_IDENTIFIER_FIRST_RUN_PROFILE_MISMATCH' USING ERRCODE = '23514';
            END IF;
        END IF;
        IF NEW.last_seen_run_id IS NOT NULL THEN
            SELECT iec_institutional_profile_id INTO resolved_profile_id
              FROM public.ttl_ptl_entity_discovery_runs_v2
             WHERE workspace_id = NEW.workspace_id AND discovery_run_id = NEW.last_seen_run_id;
            IF NOT FOUND OR resolved_profile_id <> NEW.institutional_profile_id THEN
                RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_IDENTIFIER_LAST_RUN_PROFILE_MISMATCH' USING ERRCODE = '23514';
            END IF;
        END IF;
    ELSE
        SELECT iec_institutional_profile_id INTO resolved_profile_id
          FROM public.ttl_ptl_entity_discovery_runs_v2
         WHERE workspace_id = NEW.workspace_id AND discovery_run_id = NEW.discovery_run_id;
        IF NOT FOUND OR resolved_profile_id <> NEW.institutional_profile_id THEN
            RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_OBSERVATION_RUN_PROFILE_MISMATCH' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_ttl_ptl_ed_candidate_run_profile_v2
BEFORE INSERT OR UPDATE OF workspace_id, institutional_profile_id, first_seen_run_id, last_seen_run_id
ON public.ttl_ptl_entity_discovery_candidates_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_validate_run_profile_scope_v2();
CREATE TRIGGER trg_ttl_ptl_ed_identifier_run_profile_v2
BEFORE INSERT OR UPDATE OF workspace_id, institutional_profile_id, first_seen_run_id, last_seen_run_id
ON public.ttl_ptl_entity_source_identifiers_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_validate_run_profile_scope_v2();
CREATE TRIGGER trg_ttl_ptl_ed_evidence_run_profile_v2
BEFORE INSERT OR UPDATE OF workspace_id, institutional_profile_id, discovery_run_id
ON public.ttl_ptl_entity_evidence_observations_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_validate_run_profile_scope_v2();
CREATE TRIGGER trg_ttl_ptl_ed_source_rel_run_profile_v2
BEFORE INSERT OR UPDATE OF workspace_id, institutional_profile_id, discovery_run_id
ON public.ttl_ptl_source_relationship_observations_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_validate_run_profile_scope_v2();

-- Verify Registry tenant, version and hash at insertion. PTL stores references,
-- never a copied canonical payload.
CREATE OR REPLACE FUNCTION public.ttl_ptl_ed_validate_registry_reference_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    registry_workspace integer;
    registry_version integer;
    registry_hash text;
BEGIN
    SELECT workspace_id, evidence_version, evidence_hash
      INTO registry_workspace, registry_version, registry_hash
      FROM public.v2_evidence_registry
     WHERE canonical_evidence_id = NEW.canonical_evidence_id;
    IF NOT FOUND
       OR registry_workspace <> NEW.workspace_id
       OR registry_version <> NEW.evidence_version
       OR registry_hash IS DISTINCT FROM NEW.evidence_hash THEN
        RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_REGISTRY_REFERENCE_MISMATCH'
            USING ERRCODE = '23503';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_ttl_ptl_ed_evidence_registry_reference_v2
BEFORE INSERT OR UPDATE OF workspace_id, canonical_evidence_id, evidence_version, evidence_hash
ON public.ttl_ptl_entity_evidence_observations_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_validate_registry_reference_v2();
CREATE TRIGGER trg_ttl_ptl_ed_source_rel_registry_reference_v2
BEFORE INSERT OR UPDATE OF workspace_id, canonical_evidence_id, evidence_version, evidence_hash
ON public.ttl_ptl_source_relationship_observations_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_validate_registry_reference_v2();

-- The source observations and reviewer decisions are append-only audit facts.
CREATE OR REPLACE FUNCTION public.ttl_ptl_ed_reject_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    -- Controlled parent deletion (e.g. workspace lifecycle disposition) may
    -- cascade through these records. Direct row deletion remains prohibited.
    IF TG_OP = 'DELETE' AND pg_trigger_depth() > 1 THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'PTL_ENTITY_DISCOVERY_IMMUTABLE_OR_DELETE_PROTECTED:%', TG_TABLE_NAME
        USING ERRCODE = '55000';
END;
$$;
CREATE TRIGGER trg_ttl_ptl_ed_run_delete_guard_v2
BEFORE DELETE ON public.ttl_ptl_entity_discovery_runs_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_reject_mutation_v2();
CREATE TRIGGER trg_ttl_ptl_ed_candidate_delete_guard_v2
BEFORE DELETE ON public.ttl_ptl_entity_discovery_candidates_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_reject_mutation_v2();
CREATE TRIGGER trg_ttl_ptl_ed_identifier_delete_guard_v2
BEFORE DELETE ON public.ttl_ptl_entity_source_identifiers_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_reject_mutation_v2();
CREATE TRIGGER trg_ttl_ptl_ed_evidence_append_only_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_entity_evidence_observations_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_reject_mutation_v2();
CREATE TRIGGER trg_ttl_ptl_ed_source_rel_append_only_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_source_relationship_observations_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_reject_mutation_v2();
CREATE TRIGGER trg_ttl_ptl_ed_decision_append_only_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_entity_discovery_decisions_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ed_reject_mutation_v2();

-- Tenant isolation: workspace context must be established by the existing V2
-- authorization/RLS middleware. Actor checks prevent spoofed actor attribution.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'ttl_ptl_entity_discovery_runs_v2',
        'ttl_ptl_entity_discovery_candidates_v2',
        'ttl_ptl_entity_source_identifiers_v2',
        'ttl_ptl_entity_evidence_observations_v2',
        'ttl_ptl_source_relationship_observations_v2',
        'ttl_ptl_entity_discovery_decisions_v2'
    ] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY %I ON public.%I AS PERMISSIVE FOR ALL TO ttl_app_runtime USING (workspace_id = NULLIF(current_setting(''ttl.workspace_id'', true), '''')::integer) WITH CHECK (workspace_id = NULLIF(current_setting(''ttl.workspace_id'', true), '''')::integer)',
            t || '_workspace_v2', t
        );
    END LOOP;
END $$;

CREATE POLICY ttl_ptl_ed_run_actor_insert_v2
    ON public.ttl_ptl_entity_discovery_runs_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
CREATE POLICY ttl_ptl_ed_run_actor_update_v2
    ON public.ttl_ptl_entity_discovery_runs_v2 AS RESTRICTIVE FOR UPDATE TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl_ed_candidate_actor_insert_v2
    ON public.ttl_ptl_entity_discovery_candidates_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
CREATE POLICY ttl_ptl_ed_candidate_actor_update_v2
    ON public.ttl_ptl_entity_discovery_candidates_v2 AS RESTRICTIVE FOR UPDATE TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl_ed_identifier_actor_insert_v2
    ON public.ttl_ptl_entity_source_identifiers_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
CREATE POLICY ttl_ptl_ed_identifier_actor_update_v2
    ON public.ttl_ptl_entity_source_identifiers_v2 AS RESTRICTIVE FOR UPDATE TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl_ed_evidence_actor_insert_v2
    ON public.ttl_ptl_entity_evidence_observations_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (recorded_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
CREATE POLICY ttl_ptl_ed_source_rel_actor_insert_v2
    ON public.ttl_ptl_source_relationship_observations_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (recorded_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
CREATE POLICY ttl_ptl_ed_decision_actor_insert_v2
    ON public.ttl_ptl_entity_discovery_decisions_v2 AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (decided_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);

REVOKE ALL ON TABLE
    public.ttl_ptl_entity_discovery_runs_v2,
    public.ttl_ptl_entity_discovery_candidates_v2,
    public.ttl_ptl_entity_source_identifiers_v2,
    public.ttl_ptl_entity_evidence_observations_v2,
    public.ttl_ptl_source_relationship_observations_v2,
    public.ttl_ptl_entity_discovery_decisions_v2
FROM PUBLIC;

GRANT SELECT, INSERT, UPDATE ON TABLE
    public.ttl_ptl_entity_discovery_runs_v2,
    public.ttl_ptl_entity_discovery_candidates_v2,
    public.ttl_ptl_entity_source_identifiers_v2
TO ttl_app_runtime;

GRANT SELECT, INSERT ON TABLE
    public.ttl_ptl_entity_evidence_observations_v2,
    public.ttl_ptl_source_relationship_observations_v2,
    public.ttl_ptl_entity_discovery_decisions_v2
TO ttl_app_runtime;

COMMIT;
