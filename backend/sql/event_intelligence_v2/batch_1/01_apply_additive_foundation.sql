-- TTL Event Intelligence V2 / Batch 1 additive foundation
-- Creates only the four event-intelligence tables and append-only triggers.
-- No existing source records are copied, transformed, or modified.
-- Run only after the read-only preflight passes on the approved non-production
-- Neon acceptance branch, using neondb_owner.

BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '60s';

DO $guard$
DECLARE
    v_runtime oid;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_WRONG_DATABASE';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_WRONG_DDL_ROLE';
    END IF;
    IF to_regclass('public.workspaces') IS NULL OR to_regclass('public.workspace_memberships') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_BASE_SCHEMA_MISSING';
    END IF;
    SELECT oid INTO v_runtime FROM pg_roles
    WHERE rolname='ttl_app_runtime'
      AND rolcanlogin
      AND NOT rolsuper
      AND NOT rolbypassrls
      AND NOT rolcreatedb
      AND NOT rolcreaterole
      AND NOT rolinherit;
    IF v_runtime IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_RUNTIME_ROLE_UNSAFE';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime','public.workspace_memberships','SELECT') THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_MEMBERSHIP_SELECT_MISSING';
    END IF;
    IF to_regclass('public.ttl_canonical_events_v2') IS NOT NULL
       OR to_regclass('public.ttl_event_source_observations_v2') IS NOT NULL
       OR to_regclass('public.ttl_event_relationships_v2') IS NOT NULL
       OR to_regclass('public.ttl_event_identity_adjudications_v2') IS NOT NULL
       OR to_regprocedure('public.ttl_event_intelligence_reject_mutation_v2()') IS NOT NULL
       OR to_regprocedure('public.ttl_event_intelligence_validate_revision_v2()') IS NOT NULL
       OR EXISTS (
            SELECT 1
            FROM (VALUES
                ('ix_ttl_canonical_events_workspace_occurred'),
                ('ix_ttl_canonical_events_workspace_type'),
                ('ix_ttl_canonical_events_workspace_identity_state'),
                ('uq_ttl_canonical_events_workspace_fingerprint'),
                ('uq_ttl_canonical_events_workspace_source_native'),
                ('ix_ttl_event_source_observations_event'),
                ('ix_ttl_event_source_observations_source'),
                ('ix_ttl_event_source_observations_identity'),
                ('uq_ttl_event_source_observations_fingerprint'),
                ('uq_ttl_event_source_observations_source_key'),
                ('ix_ttl_event_relationships_event'),
                ('ix_ttl_event_relationships_target'),
                ('ix_ttl_event_relationships_related_event'),
                ('uq_ttl_event_relationships_one_successor'),
                ('uq_ttl_event_relationships_one_root'),
                ('ix_ttl_event_adjudications_left'),
                ('ix_ttl_event_adjudications_right'),
                ('ix_ttl_event_adjudications_canonical'),
                ('uq_ttl_event_adjudications_one_successor'),
                ('uq_ttl_event_adjudications_one_root_pair')
            ) AS expected(name)
            WHERE to_regclass('public.' || expected.name) IS NOT NULL
       ) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_OBJECTS_ALREADY_EXIST_RECONCILE_BEFORE_APPLY';
    END IF;
END;
$guard$;


CREATE TABLE public.ttl_canonical_events_v2 (
    event_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    event_type varchar(96) NOT NULL,
    title varchar(512) NOT NULL,
    description varchar(4000),
    occurrence_status varchar(16) NOT NULL,
    identity_basis varchar(32) NOT NULL DEFAULT 'SOURCE_NATIVE_ID',
    identity_state varchar(16) NOT NULL DEFAULT 'RESOLVED',
    source_owner_domain varchar(96) NOT NULL,
    source_object_type varchar(64) NOT NULL,
    source_canonical_id varchar(512) NOT NULL,
    source_event_id varchar(512) NOT NULL,
    identity_fingerprint varchar(71) NOT NULL,
    time_precision varchar(16) NOT NULL DEFAULT 'UNKNOWN',
    occurred_at timestamptz,
    occurrence_date date,
    period_start timestamptz,
    period_end timestamptz,
    source_timezone varchar(96),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz,
    CONSTRAINT pk_ttl_canonical_events_v2 PRIMARY KEY (workspace_id, event_id),
    CONSTRAINT ck_ttl_canonical_events_type CHECK (
        length(btrim(event_type)) BETWEEN 2 AND 96 AND event_type=upper(btrim(event_type))
    ),
    CONSTRAINT ck_ttl_canonical_events_title CHECK (length(btrim(title)) BETWEEN 1 AND 512),
    CONSTRAINT ck_ttl_canonical_events_status CHECK (occurrence_status IN ('OBSERVED','REPORTED','ASSERTED','INFERRED','UNRESOLVED')),
    CONSTRAINT ck_ttl_canonical_events_identity_basis CHECK (identity_basis = 'SOURCE_NATIVE_ID'),
    CONSTRAINT ck_ttl_canonical_events_identity_state CHECK (identity_state IN ('RESOLVED','CANDIDATE','DISPUTED','SUPERSEDED')),
    CONSTRAINT ck_ttl_canonical_events_source_identity CHECK (
        length(btrim(source_owner_domain)) BETWEEN 2 AND 96
        AND length(btrim(source_object_type)) BETWEEN 2 AND 64
        AND length(btrim(source_canonical_id)) BETWEEN 1 AND 512
        AND length(btrim(source_event_id)) BETWEEN 1 AND 512
        AND source_owner_domain = upper(btrim(source_owner_domain))
        AND source_object_type = upper(btrim(source_object_type))
        AND source_canonical_id = btrim(source_canonical_id)
        AND source_event_id = btrim(source_event_id)
        AND identity_fingerprint ~ '^sha256:[0-9a-f]{64}$'
    ),
    CONSTRAINT ck_ttl_canonical_events_time_precision CHECK (
        (time_precision='INSTANT' AND occurred_at IS NOT NULL AND occurrence_date IS NULL AND period_start IS NULL AND period_end IS NULL)
        OR (time_precision='DATE_ONLY' AND occurrence_date IS NOT NULL AND occurred_at IS NULL AND period_start IS NULL AND period_end IS NULL)
        OR (time_precision='INTERVAL' AND occurred_at IS NULL AND occurrence_date IS NULL AND period_start IS NOT NULL AND period_end IS NOT NULL AND period_start < period_end)
        OR (time_precision='UNKNOWN' AND occurred_at IS NULL AND occurrence_date IS NULL AND period_start IS NULL AND period_end IS NULL)
    ),
    CONSTRAINT ck_ttl_canonical_events_updated CHECK (updated_at IS NULL OR updated_at >= created_at),
    CONSTRAINT uq_ttl_canonical_events_workspace_fingerprint UNIQUE (workspace_id, identity_fingerprint),
    CONSTRAINT uq_ttl_canonical_events_workspace_source_native UNIQUE (
        workspace_id, source_owner_domain, source_object_type, source_canonical_id, source_event_id
    )
);

CREATE INDEX ix_ttl_canonical_events_workspace_occurred
    ON public.ttl_canonical_events_v2 (workspace_id, occurred_at DESC NULLS LAST, created_at DESC);
CREATE INDEX ix_ttl_canonical_events_workspace_type
    ON public.ttl_canonical_events_v2 (workspace_id, event_type, created_at DESC);
CREATE INDEX ix_ttl_canonical_events_workspace_identity_state
    ON public.ttl_canonical_events_v2 (workspace_id, identity_state, created_at DESC);

CREATE TABLE public.ttl_event_source_observations_v2 (
    observation_id uuid NOT NULL,
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    event_id uuid NOT NULL,
    source_owner_domain varchar(96) NOT NULL,
    source_object_type varchar(64) NOT NULL,
    source_canonical_id varchar(512) NOT NULL,
    source_version varchar(128),
    source_snapshot_id varchar(512),
    source_domain varchar(96) NOT NULL,
    source_event_id varchar(512),
    observation_idempotency_key varchar(256) NOT NULL,
    observation_fingerprint varchar(71) NOT NULL,
    source_identity_fingerprint varchar(71),
    event_type varchar(96) NOT NULL,
    epistemic_status varchar(32) NOT NULL,
    time_precision varchar(16) NOT NULL,
    source_event_time timestamptz,
    source_event_date date,
    source_period_start timestamptz,
    source_period_end timestamptz,
    source_timezone varchar(96),
    source_published_at timestamptz,
    source_available_at timestamptz,
    source_observed_at timestamptz,
    source_vintage varchar(256),
    source_vintage_date date,
    acquired_at timestamptz,
    ingested_at timestamptz NOT NULL,
    source_hash varchar(64),
    limitations text[] NOT NULL DEFAULT ARRAY[]::text[],
    CONSTRAINT pk_ttl_event_source_observations_v2 PRIMARY KEY (workspace_id, observation_id),
    CONSTRAINT fk_ttl_event_source_observations_event FOREIGN KEY (workspace_id, event_id)
        REFERENCES public.ttl_canonical_events_v2(workspace_id, event_id) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_event_source_observations_fingerprint UNIQUE (workspace_id, observation_fingerprint),
    CONSTRAINT uq_ttl_event_source_observations_source_key UNIQUE NULLS NOT DISTINCT (
        workspace_id, source_owner_domain, source_object_type, source_canonical_id,
        source_version, source_snapshot_id, observation_idempotency_key
    ),
    CONSTRAINT ck_ttl_event_source_observations_source_ref CHECK (
        length(btrim(source_owner_domain)) BETWEEN 2 AND 96
        AND length(btrim(source_object_type)) BETWEEN 2 AND 64
        AND length(btrim(source_canonical_id)) BETWEEN 1 AND 512
        AND source_owner_domain = upper(btrim(source_owner_domain))
        AND source_object_type = upper(btrim(source_object_type))
        AND source_canonical_id = btrim(source_canonical_id)
        AND source_version IS NOT DISTINCT FROM NULLIF(btrim(source_version), '')
        AND source_snapshot_id IS NOT DISTINCT FROM NULLIF(btrim(source_snapshot_id), '')
        AND source_domain = upper(btrim(source_domain))
        AND source_event_id IS NOT DISTINCT FROM NULLIF(btrim(source_event_id), '')
        AND length(btrim(observation_idempotency_key)) BETWEEN 8 AND 256
        AND observation_idempotency_key = btrim(observation_idempotency_key)
        AND length(btrim(event_type)) BETWEEN 2 AND 96
        AND upper(btrim(source_domain)) = upper(btrim(source_owner_domain))
    ),
    CONSTRAINT ck_ttl_event_source_observations_fingerprints CHECK (
        observation_fingerprint ~ '^sha256:[0-9a-f]{64}$'
        AND (source_identity_fingerprint IS NULL OR source_identity_fingerprint ~ '^sha256:[0-9a-f]{64}$')
    ),
    CONSTRAINT ck_ttl_event_source_observations_epistemic CHECK (
        length(btrim(event_type)) BETWEEN 2 AND 96
        AND event_type=upper(btrim(event_type))
        AND epistemic_status IN ('OBSERVED_IN_SOURCE','REPORTED_BY_SOURCE','CORROBORATED','CONFLICTED','NOT_ESTABLISHED')
    ),
    CONSTRAINT ck_ttl_event_source_observations_time_precision CHECK (
        (time_precision='INSTANT' AND source_event_time IS NOT NULL AND source_event_date IS NULL AND source_period_start IS NULL AND source_period_end IS NULL)
        OR (time_precision='DATE_ONLY' AND source_event_date IS NOT NULL AND source_event_time IS NULL AND source_period_start IS NULL AND source_period_end IS NULL)
        OR (time_precision='INTERVAL' AND source_event_time IS NULL AND source_event_date IS NULL AND source_period_start IS NOT NULL AND source_period_end IS NOT NULL AND source_period_start < source_period_end)
        OR (time_precision='UNKNOWN' AND source_event_time IS NULL AND source_event_date IS NULL AND source_period_start IS NULL AND source_period_end IS NULL)
    ),
    CONSTRAINT ck_ttl_event_source_observations_availability CHECK (
        source_available_at IS NULL OR source_published_at IS NULL OR source_available_at >= source_published_at
    ),
    CONSTRAINT ck_ttl_event_source_observations_acquisition CHECK (acquired_at IS NULL OR acquired_at <= ingested_at),
    CONSTRAINT ck_ttl_event_source_observations_hash CHECK (source_hash IS NULL OR source_hash ~ '^[0-9a-fA-F]{64}$')
);

CREATE INDEX ix_ttl_event_source_observations_event
    ON public.ttl_event_source_observations_v2 (workspace_id, event_id, ingested_at DESC);
CREATE INDEX ix_ttl_event_source_observations_source
    ON public.ttl_event_source_observations_v2 (workspace_id, source_owner_domain, source_object_type, source_canonical_id, ingested_at DESC);
CREATE INDEX ix_ttl_event_source_observations_identity
    ON public.ttl_event_source_observations_v2 (workspace_id, source_identity_fingerprint)
    WHERE source_identity_fingerprint IS NOT NULL;

CREATE TABLE public.ttl_event_relationships_v2 (
    relationship_id uuid NOT NULL,
    supersedes_relationship_id uuid,
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    event_id uuid NOT NULL,
    relationship_type varchar(32) NOT NULL,
    target_owner_domain varchar(96) NOT NULL,
    target_object_type varchar(64) NOT NULL,
    target_canonical_id varchar(512) NOT NULL,
    target_version varchar(128),
    target_snapshot_id varchar(512),
    related_event_id uuid,
    relationship_state varchar(16) NOT NULL DEFAULT 'ACTIVE',
    effective_from timestamptz NOT NULL,
    effective_to timestamptz,
    basis varchar(40) NOT NULL,
    source_owner_domain varchar(96),
    source_object_type varchar(64),
    source_canonical_id varchar(512),
    source_version varchar(128),
    source_snapshot_id varchar(512),
    limitations text[] NOT NULL DEFAULT ARRAY[]::text[],
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_event_relationships_v2 PRIMARY KEY (workspace_id, relationship_id),
    CONSTRAINT fk_ttl_event_relationships_event FOREIGN KEY (workspace_id, event_id)
        REFERENCES public.ttl_canonical_events_v2(workspace_id, event_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_event_relationships_supersedes FOREIGN KEY (workspace_id, supersedes_relationship_id)
        REFERENCES public.ttl_event_relationships_v2(workspace_id, relationship_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_event_relationships_not_self_supersede
        CHECK (supersedes_relationship_id IS NULL OR supersedes_relationship_id <> relationship_id),
    CONSTRAINT fk_ttl_event_relationships_related_event FOREIGN KEY (workspace_id, related_event_id)
        REFERENCES public.ttl_canonical_events_v2(workspace_id, event_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_event_relationships_type CHECK (relationship_type IN (
        'INVOLVES_SUBJECT','AFFECTS_SUBJECT','CLAIM_ASSERTS_EVENT','CLAIM_REFERENCES_EVENT',
        'CLASSIFIED_UNDER_PILLAR','SUPPORTED_BY_EVIDENCE','CONTRADICTED_BY_EVIDENCE',
        'CORROBORATED_BY_EVIDENCE','EXAMINED_BY_IIS_CASE','CONTEXTUALIZED_BY_MARKET','RELATED_TO_EVENT'
    )),
    CONSTRAINT ck_ttl_event_relationships_target CHECK (
        length(btrim(target_owner_domain)) BETWEEN 2 AND 96
        AND length(btrim(target_object_type)) BETWEEN 2 AND 64
        AND length(btrim(target_canonical_id)) BETWEEN 1 AND 512
        AND target_owner_domain = upper(btrim(target_owner_domain))
        AND target_object_type = upper(btrim(target_object_type))
        AND target_canonical_id = btrim(target_canonical_id)
        AND target_version IS NOT DISTINCT FROM NULLIF(btrim(target_version), '')
        AND target_snapshot_id IS NOT DISTINCT FROM NULLIF(btrim(target_snapshot_id), '')
        AND CASE
            WHEN relationship_type IN ('INVOLVES_SUBJECT','AFFECTS_SUBJECT') THEN
                ((target_owner_domain='PTL_SUBJECT_REGISTRY' AND target_object_type IN ('FUND','STRATEGY'))
                OR (target_owner_domain='IEC_INSTITUTIONAL_PROFILE' AND target_object_type='INSTITUTION')
                OR (target_owner_domain='INSTITUTIONAL_SOURCE_TOPOLOGY' AND target_object_type='ACCOUNT'))
            WHEN relationship_type IN ('CLAIM_ASSERTS_EVENT','CLAIM_REFERENCES_EVENT') THEN
                target_owner_domain='CLAIM_OPERATIONS' AND target_object_type='CLAIM'
            WHEN relationship_type='CLASSIFIED_UNDER_PILLAR' THEN
                target_owner_domain='CLAIM_OPERATIONS' AND target_object_type='TRUST_PILLAR'
                AND upper(target_canonical_id) IN ('IDENTITY','INFRASTRUCTURE','FINANCIAL','TRADING','RISK','GOVERNANCE','DUE_DILIGENCE','TRANSPARENCY','INTEGRITY','COMPLIANCE','REPUTATION')
            WHEN relationship_type IN ('SUPPORTED_BY_EVIDENCE','CONTRADICTED_BY_EVIDENCE','CORROBORATED_BY_EVIDENCE') THEN
                target_owner_domain='EVIDENCE_REGISTRY' AND target_object_type='CANONICAL_EVIDENCE'
            WHEN relationship_type='EXAMINED_BY_IIS_CASE' THEN
                target_owner_domain='INVESTIGATION_CENTER' AND target_object_type='INVESTIGATION'
            WHEN relationship_type='CONTEXTUALIZED_BY_MARKET' THEN
                target_owner_domain='MARKET_ENVIRONMENT' AND target_object_type='MARKET_CONTEXT'
            WHEN relationship_type='RELATED_TO_EVENT' THEN
                target_owner_domain='EVENT_INTELLIGENCE' AND target_object_type='CANONICAL_EVENT'
            ELSE false
        END
    ),
    CONSTRAINT ck_ttl_event_relationships_related_event CHECK (
        (relationship_type='RELATED_TO_EVENT' AND related_event_id IS NOT NULL AND related_event_id::text=target_canonical_id AND related_event_id<>event_id)
        OR (relationship_type<>'RELATED_TO_EVENT' AND related_event_id IS NULL)
    ),
    CONSTRAINT ck_ttl_event_relationships_state CHECK (relationship_state IN ('ACTIVE','ENDED','REVOKED','SUPERSEDED')),
    CONSTRAINT ck_ttl_event_relationships_effective CHECK (effective_to IS NULL OR effective_to > effective_from),
    CONSTRAINT ck_ttl_event_relationships_ended CHECK (relationship_state<>'ENDED' OR effective_to IS NOT NULL),
    CONSTRAINT ck_ttl_event_relationships_basis CHECK (basis IN (
        'EXACT_CANONICAL_REFERENCE','EXACT_CLAIM_SCOPE','EXACT_SOURCE_LINEAGE',
        'GOVERNED_ADJUDICATION','HUMAN_REVIEW','SOURCE_REPORTED_LINK'
    )),
    CONSTRAINT ck_ttl_event_relationships_source_ref CHECK (
        (source_owner_domain IS NULL AND source_object_type IS NULL AND source_canonical_id IS NULL AND source_version IS NULL AND source_snapshot_id IS NULL)
        OR (
            length(btrim(source_owner_domain)) BETWEEN 2 AND 96
            AND length(btrim(source_object_type)) BETWEEN 2 AND 64
            AND length(btrim(source_canonical_id)) BETWEEN 1 AND 512
            AND source_owner_domain = upper(btrim(source_owner_domain))
            AND source_object_type = upper(btrim(source_object_type))
            AND source_canonical_id = btrim(source_canonical_id)
            AND source_version IS NOT DISTINCT FROM NULLIF(btrim(source_version), '')
            AND source_snapshot_id IS NOT DISTINCT FROM NULLIF(btrim(source_snapshot_id), '')
        )
    )
);

CREATE INDEX ix_ttl_event_relationships_event
    ON public.ttl_event_relationships_v2 (workspace_id, event_id, relationship_type, effective_from DESC);
CREATE INDEX ix_ttl_event_relationships_target
    ON public.ttl_event_relationships_v2 (workspace_id, target_owner_domain, target_object_type, target_canonical_id, effective_from DESC);
CREATE INDEX ix_ttl_event_relationships_related_event
    ON public.ttl_event_relationships_v2 (workspace_id, related_event_id) WHERE related_event_id IS NOT NULL;
CREATE UNIQUE INDEX uq_ttl_event_relationships_one_successor
    ON public.ttl_event_relationships_v2 (workspace_id, supersedes_relationship_id)
    WHERE supersedes_relationship_id IS NOT NULL;
CREATE UNIQUE INDEX uq_ttl_event_relationships_one_root
    ON public.ttl_event_relationships_v2 (
        workspace_id, event_id, relationship_type, target_owner_domain,
        target_object_type, target_canonical_id, target_version, target_snapshot_id,
        effective_from, basis, source_owner_domain, source_object_type, source_canonical_id,
        source_version, source_snapshot_id
    ) NULLS NOT DISTINCT
    WHERE supersedes_relationship_id IS NULL;

CREATE TABLE public.ttl_event_identity_adjudications_v2 (
    adjudication_id uuid NOT NULL,
    supersedes_adjudication_id uuid,
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    left_event_id uuid NOT NULL,
    right_event_id uuid NOT NULL,
    decision varchar(24) NOT NULL,
    decision_state varchar(16) NOT NULL DEFAULT 'PROPOSED',
    canonical_event_id uuid,
    basis varchar(32) NOT NULL,
    rationale varchar(4000) NOT NULL,
    decided_at timestamptz,
    adjudicator_owner_domain varchar(96),
    adjudicator_object_type varchar(64),
    adjudicator_canonical_id varchar(512),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_event_identity_adjudications_v2 PRIMARY KEY (workspace_id, adjudication_id),
    CONSTRAINT fk_ttl_event_adjudication_supersedes FOREIGN KEY (workspace_id, supersedes_adjudication_id)
        REFERENCES public.ttl_event_identity_adjudications_v2(workspace_id, adjudication_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_event_adjudications_not_self_supersede
        CHECK (supersedes_adjudication_id IS NULL OR supersedes_adjudication_id <> adjudication_id),
    CONSTRAINT fk_ttl_event_adjudication_left FOREIGN KEY (workspace_id, left_event_id)
        REFERENCES public.ttl_canonical_events_v2(workspace_id, event_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_event_adjudication_right FOREIGN KEY (workspace_id, right_event_id)
        REFERENCES public.ttl_canonical_events_v2(workspace_id, event_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_event_adjudication_canonical FOREIGN KEY (workspace_id, canonical_event_id)
        REFERENCES public.ttl_canonical_events_v2(workspace_id, event_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_event_adjudication_distinct CHECK (left_event_id <> right_event_id),
    CONSTRAINT ck_ttl_event_adjudication_order CHECK (left_event_id < right_event_id),
    CONSTRAINT ck_ttl_event_adjudication_decision CHECK (decision IN ('SAME_OCCURRENCE','DISTINCT_OCCURRENCES','UNRESOLVED')),
    CONSTRAINT ck_ttl_event_adjudication_state CHECK (decision_state IN ('PROPOSED','APPROVED','REJECTED','REVOKED')),
    CONSTRAINT ck_ttl_event_adjudication_basis CHECK (basis IN ('SOURCE_CROSSWALK','AUTHORITATIVE_REFERENCE','HUMAN_REVIEW','INDEPENDENT_CORROBORATION')),
    CONSTRAINT ck_ttl_event_adjudication_rationale CHECK (length(btrim(rationale)) BETWEEN 12 AND 4000),
    CONSTRAINT ck_ttl_event_adjudication_actor CHECK (
        (adjudicator_owner_domain IS NULL AND adjudicator_object_type IS NULL AND adjudicator_canonical_id IS NULL)
        OR (
            length(btrim(adjudicator_owner_domain)) BETWEEN 2 AND 96
            AND length(btrim(adjudicator_object_type)) BETWEEN 2 AND 64
            AND length(btrim(adjudicator_canonical_id)) BETWEEN 1 AND 512
            AND adjudicator_owner_domain = upper(btrim(adjudicator_owner_domain))
            AND adjudicator_object_type = upper(btrim(adjudicator_object_type))
            AND adjudicator_canonical_id = btrim(adjudicator_canonical_id)
        )
    ),
    CONSTRAINT ck_ttl_event_adjudication_approval CHECK (
        (decision_state IN ('APPROVED','REJECTED','REVOKED')
            AND decided_at IS NOT NULL AND adjudicator_owner_domain IS NOT NULL
            AND adjudicator_object_type IS NOT NULL AND adjudicator_canonical_id IS NOT NULL)
        OR decision_state='PROPOSED'
    ),
    CONSTRAINT ck_ttl_event_adjudication_canonical CHECK (
        (decision='SAME_OCCURRENCE' AND
            ((decision_state='APPROVED' AND canonical_event_id IN (left_event_id,right_event_id))
             OR (decision_state<>'APPROVED' AND canonical_event_id IS NULL)))
        OR (decision<>'SAME_OCCURRENCE' AND canonical_event_id IS NULL)
    )
);

CREATE INDEX ix_ttl_event_adjudications_left ON public.ttl_event_identity_adjudications_v2 (workspace_id, left_event_id, created_at DESC);
CREATE INDEX ix_ttl_event_adjudications_right ON public.ttl_event_identity_adjudications_v2 (workspace_id, right_event_id, created_at DESC);
CREATE INDEX ix_ttl_event_adjudications_canonical ON public.ttl_event_identity_adjudications_v2 (workspace_id, canonical_event_id) WHERE canonical_event_id IS NOT NULL;
CREATE UNIQUE INDEX uq_ttl_event_adjudications_one_successor
    ON public.ttl_event_identity_adjudications_v2 (workspace_id, supersedes_adjudication_id)
    WHERE supersedes_adjudication_id IS NOT NULL;
CREATE UNIQUE INDEX uq_ttl_event_adjudications_one_root_pair
    ON public.ttl_event_identity_adjudications_v2 (workspace_id, left_event_id, right_event_id)
    WHERE supersedes_adjudication_id IS NULL;



CREATE FUNCTION public.ttl_event_intelligence_reject_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog'
AS $function$
BEGIN
    RAISE EXCEPTION 'Canonical Event Intelligence records are append-only'
        USING ERRCODE='55000';
END;
$function$;
ALTER FUNCTION public.ttl_event_intelligence_reject_mutation_v2() OWNER TO neondb_owner;

ALTER TABLE public.ttl_canonical_events_v2 ENABLE ROW LEVEL SECURITY;
CREATE POLICY ttl_canonical_events_workspace_scope_v2
ON public.ttl_canonical_events_v2
FOR ALL TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_canonical_events_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_canonical_events_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
);
CREATE TRIGGER trg_ttl_canonical_events_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_canonical_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();


ALTER TABLE public.ttl_event_source_observations_v2 ENABLE ROW LEVEL SECURITY;
CREATE POLICY ttl_event_source_observations_workspace_scope_v2
ON public.ttl_event_source_observations_v2
FOR ALL TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_event_source_observations_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_event_source_observations_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
);
CREATE TRIGGER trg_ttl_event_source_observations_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_event_source_observations_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();


ALTER TABLE public.ttl_event_relationships_v2 ENABLE ROW LEVEL SECURITY;
CREATE POLICY ttl_event_relationships_workspace_scope_v2
ON public.ttl_event_relationships_v2
FOR ALL TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_event_relationships_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_event_relationships_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
);
CREATE TRIGGER trg_ttl_event_relationships_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_event_relationships_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();


ALTER TABLE public.ttl_event_identity_adjudications_v2 ENABLE ROW LEVEL SECURITY;
CREATE POLICY ttl_event_identity_adjudications_workspace_scope_v2
ON public.ttl_event_identity_adjudications_v2
FOR ALL TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_event_identity_adjudications_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_event_identity_adjudications_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
);
CREATE TRIGGER trg_ttl_event_identity_adjudications_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_event_identity_adjudications_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();

CREATE FUNCTION public.ttl_event_intelligence_validate_revision_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
AS $function$
DECLARE
    v_prior record;
BEGIN
    IF TG_TABLE_NAME = 'ttl_event_relationships_v2' THEN
        IF NEW.supersedes_relationship_id IS NULL THEN RETURN NEW; END IF;
        SELECT * INTO v_prior
        FROM public.ttl_event_relationships_v2
        WHERE workspace_id=NEW.workspace_id
          AND relationship_id=NEW.supersedes_relationship_id
        FOR KEY SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Event relationship predecessor was not found in this workspace'
                USING ERRCODE='23503';
        END IF;
        IF v_prior.event_id <> NEW.event_id
           OR v_prior.relationship_type <> NEW.relationship_type
           OR v_prior.target_owner_domain <> NEW.target_owner_domain
           OR v_prior.target_object_type <> NEW.target_object_type
           OR v_prior.target_canonical_id <> NEW.target_canonical_id
           OR v_prior.target_version IS DISTINCT FROM NEW.target_version
           OR v_prior.target_snapshot_id IS DISTINCT FROM NEW.target_snapshot_id
           OR v_prior.source_owner_domain IS DISTINCT FROM NEW.source_owner_domain
           OR v_prior.source_object_type IS DISTINCT FROM NEW.source_object_type
           OR v_prior.source_canonical_id IS DISTINCT FROM NEW.source_canonical_id
           OR v_prior.source_version IS DISTINCT FROM NEW.source_version
           OR v_prior.source_snapshot_id IS DISTINCT FROM NEW.source_snapshot_id
           OR v_prior.basis <> NEW.basis
           OR v_prior.effective_from <> NEW.effective_from THEN
            RAISE EXCEPTION 'Event relationship revision must preserve predecessor semantic identity'
                USING ERRCODE='23514';
        END IF;
        IF EXISTS (
            SELECT 1 FROM public.ttl_event_relationships_v2
            WHERE workspace_id=NEW.workspace_id
              AND supersedes_relationship_id=NEW.supersedes_relationship_id
        ) THEN
            RAISE EXCEPTION 'Event relationship predecessor already has a successor'
                USING ERRCODE='23505';
        END IF;
        RETURN NEW;
    ELSIF TG_TABLE_NAME = 'ttl_event_identity_adjudications_v2' THEN
        IF NEW.supersedes_adjudication_id IS NULL THEN RETURN NEW; END IF;
        SELECT * INTO v_prior
        FROM public.ttl_event_identity_adjudications_v2
        WHERE workspace_id=NEW.workspace_id
          AND adjudication_id=NEW.supersedes_adjudication_id
        FOR KEY SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Event adjudication predecessor was not found in this workspace'
                USING ERRCODE='23503';
        END IF;
        IF v_prior.left_event_id <> NEW.left_event_id
           OR v_prior.right_event_id <> NEW.right_event_id THEN
            RAISE EXCEPTION 'Event adjudication revision must preserve predecessor event pair'
                USING ERRCODE='23514';
        END IF;
        IF EXISTS (
            SELECT 1 FROM public.ttl_event_identity_adjudications_v2
            WHERE workspace_id=NEW.workspace_id
              AND supersedes_adjudication_id=NEW.supersedes_adjudication_id
        ) THEN
            RAISE EXCEPTION 'Event adjudication predecessor already has a successor'
                USING ERRCODE='23505';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Unsupported event revision table: %', TG_TABLE_NAME
        USING ERRCODE='0A000';
END;
$function$;
ALTER FUNCTION public.ttl_event_intelligence_validate_revision_v2() OWNER TO neondb_owner;

CREATE TRIGGER trg_ttl_event_relationships_validate_revision_v2
    BEFORE INSERT ON public.ttl_event_relationships_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_validate_revision_v2();
CREATE TRIGGER trg_ttl_event_adjudications_validate_revision_v2
    BEFORE INSERT ON public.ttl_event_identity_adjudications_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_validate_revision_v2();

REVOKE ALL ON FUNCTION public.ttl_event_intelligence_validate_revision_v2() FROM PUBLIC, ttl_app_runtime;



REVOKE ALL ON public.ttl_canonical_events_v2 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_canonical_events_v2 TO ttl_app_runtime;


REVOKE ALL ON public.ttl_event_source_observations_v2 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_event_source_observations_v2 TO ttl_app_runtime;


REVOKE ALL ON public.ttl_event_relationships_v2 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_event_relationships_v2 TO ttl_app_runtime;


REVOKE ALL ON public.ttl_event_identity_adjudications_v2 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_event_identity_adjudications_v2 TO ttl_app_runtime;

REVOKE ALL ON FUNCTION public.ttl_event_intelligence_reject_mutation_v2() FROM PUBLIC, ttl_app_runtime;

COMMIT;
