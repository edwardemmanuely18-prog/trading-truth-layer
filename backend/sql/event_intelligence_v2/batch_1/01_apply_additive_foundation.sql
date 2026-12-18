-- TTL Event Intelligence V2 / Batch 1 apply
-- Additive schema only. No source data is copied or transformed.
-- Requires neondb_owner on the approved non-production Neon acceptance branch.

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
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_WRONG_DDL_ROLE';
    END IF;
    IF to_regclass('public.workspaces') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_BASE_SCHEMA_MISSING';
    END IF;
    SELECT oid INTO v_runtime FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF v_runtime IS NULL OR EXISTS (
        SELECT 1 FROM pg_roles WHERE oid=v_runtime AND (rolsuper OR rolbypassrls)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_RUNTIME_ROLE_UNSAFE';
    END IF;
    IF to_regclass('public.ttl_canonical_events_v2') IS NOT NULL
       OR to_regclass('public.ttl_event_source_observations_v2') IS NOT NULL
       OR to_regclass('public.ttl_event_relationships_v2') IS NOT NULL
       OR to_regclass('public.ttl_event_identity_adjudications_v2') IS NOT NULL
       OR to_regprocedure('public.ttl_event_intelligence_reject_mutation_v2()') IS NOT NULL THEN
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
    CONSTRAINT ck_ttl_canonical_events_type CHECK (length(btrim(event_type)) BETWEEN 2 AND 96),
    CONSTRAINT ck_ttl_canonical_events_title CHECK (length(btrim(title)) BETWEEN 1 AND 512),
    CONSTRAINT ck_ttl_canonical_events_status CHECK (occurrence_status IN ('OBSERVED','REPORTED','ASSERTED','INFERRED','UNRESOLVED')),
    CONSTRAINT ck_ttl_canonical_events_identity_basis CHECK (identity_basis = 'SOURCE_NATIVE_ID'),
    CONSTRAINT ck_ttl_canonical_events_identity_state CHECK (identity_state IN ('RESOLVED','CANDIDATE','DISPUTED','SUPERSEDED')),
    CONSTRAINT ck_ttl_canonical_events_source_identity CHECK (
        length(btrim(source_owner_domain)) BETWEEN 2 AND 96
        AND length(btrim(source_object_type)) BETWEEN 2 AND 64
        AND length(btrim(source_canonical_id)) BETWEEN 1 AND 512
        AND length(btrim(source_event_id)) BETWEEN 1 AND 512
        AND identity_fingerprint ~ '^sha256:[0-9a-f]{64}
    CONSTRAINT ck_ttl_canonical_events_time_precision CHECK (
        (time_precision='INSTANT' AND occurred_at IS NOT NULL AND occurrence_date IS NULL AND period_start IS NULL AND period_end IS NULL)
        OR
        (time_precision='DATE_ONLY' AND occurrence_date IS NOT NULL AND occurred_at IS NULL AND period_start IS NULL AND period_end IS NULL)
        OR
        (time_precision='INTERVAL' AND occurred_at IS NULL AND occurrence_date IS NULL AND period_start IS NOT NULL AND period_end IS NOT NULL AND period_start < period_end)
        OR
        (time_precision='UNKNOWN' AND occurred_at IS NULL AND occurrence_date IS NULL AND period_start IS NULL AND period_end IS NULL)
    ),
    CONSTRAINT ck_ttl_canonical_events_updated CHECK (updated_at IS NULL OR updated_at >= created_at),
    CONSTRAINT uq_ttl_canonical_events_workspace_fingerprint UNIQUE (workspace_id, identity_fingerprint)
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
    CONSTRAINT ck_ttl_event_source_observations_source_ref CHECK (
        length(btrim(source_owner_domain)) BETWEEN 2 AND 96
        AND length(btrim(source_object_type)) BETWEEN 2 AND 64
        AND length(btrim(source_canonical_id)) BETWEEN 1 AND 512
        AND upper(btrim(source_domain)) = upper(btrim(source_owner_domain))
    ),
    CONSTRAINT ck_ttl_event_source_observations_fingerprints CHECK (
        observation_fingerprint ~ '^sha256:[0-9a-f]{64}$'
        AND (source_identity_fingerprint IS NULL OR source_identity_fingerprint ~ '^sha256:[0-9a-f]{64}$')
    ),
    CONSTRAINT ck_ttl_event_source_observations_epistemic CHECK (
        epistemic_status IN ('OBSERVED_IN_SOURCE','REPORTED_BY_SOURCE','CORROBORATED','CONFLICTED','NOT_ESTABLISHED')
    ),
    CONSTRAINT ck_ttl_event_source_observations_time_precision CHECK (
        (time_precision='INSTANT' AND source_event_time IS NOT NULL AND source_event_date IS NULL AND source_period_start IS NULL AND source_period_end IS NULL)
        OR
        (time_precision='DATE_ONLY' AND source_event_date IS NOT NULL AND source_event_time IS NULL AND source_period_start IS NULL AND source_period_end IS NULL)
        OR
        (time_precision='INTERVAL' AND source_event_time IS NULL AND source_event_date IS NULL AND source_period_start IS NOT NULL AND source_period_end IS NOT NULL AND source_period_start < source_period_end)
        OR
        (time_precision='UNKNOWN' AND source_event_time IS NULL AND source_event_date IS NULL AND source_period_start IS NULL AND source_period_end IS NULL)
    ),
    CONSTRAINT ck_ttl_event_source_observations_availability CHECK (
        source_available_at IS NULL OR source_published_at IS NULL OR source_available_at >= source_published_at
    ),
    CONSTRAINT ck_ttl_event_source_observations_acquisition CHECK (
        acquired_at IS NULL OR acquired_at <= ingested_at
    ),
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
        AND CASE
            WHEN relationship_type IN ('INVOLVES_SUBJECT','AFFECTS_SUBJECT') THEN
                (upper(target_owner_domain)='PTL_SUBJECT_REGISTRY' AND upper(target_object_type) IN ('INSTITUTION','FUND','STRATEGY'))
                OR (upper(target_owner_domain)='INSTITUTIONAL_SOURCE_TOPOLOGY' AND upper(target_object_type)='ACCOUNT')
            WHEN relationship_type IN ('CLAIM_ASSERTS_EVENT','CLAIM_REFERENCES_EVENT') THEN
                upper(target_object_type)='CLAIM'
            WHEN relationship_type='CLASSIFIED_UNDER_PILLAR' THEN
                upper(target_object_type)='TRUST_PILLAR'
                AND upper(target_canonical_id) IN ('IDENTITY','INFRASTRUCTURE','FINANCIAL','TRADING','RISK','GOVERNANCE','DUE_DILIGENCE','TRANSPARENCY','INTEGRITY','COMPLIANCE','REPUTATION')
            WHEN relationship_type IN ('SUPPORTED_BY_EVIDENCE','CONTRADICTED_BY_EVIDENCE','CORROBORATED_BY_EVIDENCE') THEN
                upper(target_object_type)='CANONICAL_EVIDENCE'
            WHEN relationship_type='EXAMINED_BY_IIS_CASE' THEN
                upper(target_object_type)='INVESTIGATION'
            WHEN relationship_type='CONTEXTUALIZED_BY_MARKET' THEN
                upper(target_object_type)='MARKET_CONTEXT'
            WHEN relationship_type='RELATED_TO_EVENT' THEN
                upper(target_owner_domain)='EVENT_INTELLIGENCE' AND upper(target_object_type)='CANONICAL_EVENT'
            ELSE false
        END
    ),
    CONSTRAINT ck_ttl_event_relationships_related_event CHECK (
        (relationship_type='RELATED_TO_EVENT' AND related_event_id IS NOT NULL AND related_event_id::text=target_canonical_id AND related_event_id<>event_id)
        OR
        (relationship_type<>'RELATED_TO_EVENT' AND related_event_id IS NULL)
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
        OR
        (length(btrim(source_owner_domain)) BETWEEN 2 AND 96
         AND length(btrim(source_object_type)) BETWEEN 2 AND 64
         AND length(btrim(source_canonical_id)) BETWEEN 1 AND 512)
    )
);

CREATE INDEX ix_ttl_event_relationships_event
    ON public.ttl_event_relationships_v2 (workspace_id, event_id, relationship_type, effective_from DESC);
CREATE INDEX ix_ttl_event_relationships_target
    ON public.ttl_event_relationships_v2 (workspace_id, target_owner_domain, target_object_type, target_canonical_id, effective_from DESC);
CREATE INDEX ix_ttl_event_relationships_related_event
    ON public.ttl_event_relationships_v2 (workspace_id, related_event_id)
    WHERE related_event_id IS NOT NULL;

CREATE TABLE public.ttl_event_identity_adjudications_v2 (
    adjudication_id uuid NOT NULL,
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
        OR
        (length(btrim(adjudicator_owner_domain)) BETWEEN 2 AND 96
         AND length(btrim(adjudicator_object_type)) BETWEEN 2 AND 64
         AND length(btrim(adjudicator_canonical_id)) BETWEEN 1 AND 512)
    ),
    CONSTRAINT ck_ttl_event_adjudication_approval CHECK (
        (decision_state='APPROVED' AND decided_at IS NOT NULL
            AND adjudicator_owner_domain IS NOT NULL AND adjudicator_object_type IS NOT NULL AND adjudicator_canonical_id IS NOT NULL)
        OR decision_state<>'APPROVED'
    ),
    CONSTRAINT ck_ttl_event_adjudication_canonical CHECK (
        (decision='SAME_OCCURRENCE' AND (
            (decision_state='APPROVED' AND canonical_event_id IN (left_event_id,right_event_id))
            OR (decision_state<>'APPROVED' AND canonical_event_id IS NULL)
        ))
        OR
        (decision<>'SAME_OCCURRENCE' AND canonical_event_id IS NULL)
    )
);

CREATE INDEX ix_ttl_event_adjudications_left
    ON public.ttl_event_identity_adjudications_v2 (workspace_id, left_event_id, created_at DESC);
CREATE INDEX ix_ttl_event_adjudications_right
    ON public.ttl_event_identity_adjudications_v2 (workspace_id, right_event_id, created_at DESC);
CREATE INDEX ix_ttl_event_adjudications_canonical
    ON public.ttl_event_identity_adjudications_v2 (workspace_id, canonical_event_id)
    WHERE canonical_event_id IS NOT NULL;



-- Event identities, source observations, relationships and adjudications are immutable.
CREATE FUNCTION public.ttl_event_intelligence_reject_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog','public'
AS $function$
BEGIN
    RAISE EXCEPTION 'Canonical Event Intelligence records are append-only'
        USING ERRCODE='55000';
END;
$function$;

CREATE TRIGGER trg_ttl_canonical_events_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_canonical_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();
CREATE TRIGGER trg_ttl_event_source_observations_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_event_source_observations_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();
CREATE TRIGGER trg_ttl_event_relationships_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_event_relationships_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();
CREATE TRIGGER trg_ttl_event_identity_adjudications_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_event_identity_adjudications_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();

-- Workspace membership is checked on every SELECT/INSERT. The runtime role has no UPDATE/DELETE grant.
ALTER TABLE public.ttl_canonical_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_event_source_observations_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_event_relationships_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_event_identity_adjudications_v2 ENABLE ROW LEVEL SECURITY;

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

REVOKE ALL ON public.ttl_canonical_events_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON public.ttl_event_source_observations_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON public.ttl_event_relationships_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON public.ttl_event_identity_adjudications_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_event_intelligence_reject_mutation_v2() FROM PUBLIC, ttl_app_runtime;

GRANT SELECT, INSERT ON public.ttl_canonical_events_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_event_source_observations_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_event_relationships_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_event_identity_adjudications_v2 TO ttl_app_runtime;

COMMIT;

    ),
    CONSTRAINT ck_ttl_canonical_events_time_precision CHECK (
        (time_precision='INSTANT' AND occurred_at IS NOT NULL AND occurrence_date IS NULL AND period_start IS NULL AND period_end IS NULL)
        OR
        (time_precision='DATE_ONLY' AND occurrence_date IS NOT NULL AND occurred_at IS NULL AND period_start IS NULL AND period_end IS NULL)
        OR
        (time_precision='INTERVAL' AND occurred_at IS NULL AND occurrence_date IS NULL AND period_start IS NOT NULL AND period_end IS NOT NULL AND period_start < period_end)
        OR
        (time_precision='UNKNOWN' AND occurred_at IS NULL AND occurrence_date IS NULL AND period_start IS NULL AND period_end IS NULL)
    ),
    CONSTRAINT ck_ttl_canonical_events_updated CHECK (updated_at IS NULL OR updated_at >= created_at),
    CONSTRAINT uq_ttl_canonical_events_workspace_fingerprint UNIQUE (workspace_id, identity_fingerprint)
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
    CONSTRAINT ck_ttl_event_source_observations_source_ref CHECK (
        length(btrim(source_owner_domain)) BETWEEN 2 AND 96
        AND length(btrim(source_object_type)) BETWEEN 2 AND 64
        AND length(btrim(source_canonical_id)) BETWEEN 1 AND 512
        AND upper(btrim(source_domain)) = upper(btrim(source_owner_domain))
    ),
    CONSTRAINT ck_ttl_event_source_observations_fingerprints CHECK (
        observation_fingerprint ~ '^sha256:[0-9a-f]{64}$'
        AND (source_identity_fingerprint IS NULL OR source_identity_fingerprint ~ '^sha256:[0-9a-f]{64}$')
    ),
    CONSTRAINT ck_ttl_event_source_observations_epistemic CHECK (
        epistemic_status IN ('OBSERVED_IN_SOURCE','REPORTED_BY_SOURCE','CORROBORATED','CONFLICTED','NOT_ESTABLISHED')
    ),
    CONSTRAINT ck_ttl_event_source_observations_time_precision CHECK (
        (time_precision='INSTANT' AND source_event_time IS NOT NULL AND source_event_date IS NULL AND source_period_start IS NULL AND source_period_end IS NULL)
        OR
        (time_precision='DATE_ONLY' AND source_event_date IS NOT NULL AND source_event_time IS NULL AND source_period_start IS NULL AND source_period_end IS NULL)
        OR
        (time_precision='INTERVAL' AND source_event_time IS NULL AND source_event_date IS NULL AND source_period_start IS NOT NULL AND source_period_end IS NOT NULL AND source_period_start < source_period_end)
        OR
        (time_precision='UNKNOWN' AND source_event_time IS NULL AND source_event_date IS NULL AND source_period_start IS NULL AND source_period_end IS NULL)
    ),
    CONSTRAINT ck_ttl_event_source_observations_availability CHECK (
        source_available_at IS NULL OR source_published_at IS NULL OR source_available_at >= source_published_at
    ),
    CONSTRAINT ck_ttl_event_source_observations_acquisition CHECK (
        acquired_at IS NULL OR acquired_at <= ingested_at
    ),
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
        AND CASE
            WHEN relationship_type IN ('INVOLVES_SUBJECT','AFFECTS_SUBJECT') THEN
                (upper(target_owner_domain)='PTL_SUBJECT_REGISTRY' AND upper(target_object_type) IN ('INSTITUTION','FUND','STRATEGY'))
                OR (upper(target_owner_domain)='INSTITUTIONAL_SOURCE_TOPOLOGY' AND upper(target_object_type)='ACCOUNT')
            WHEN relationship_type IN ('CLAIM_ASSERTS_EVENT','CLAIM_REFERENCES_EVENT') THEN
                upper(target_object_type)='CLAIM'
            WHEN relationship_type='CLASSIFIED_UNDER_PILLAR' THEN
                upper(target_object_type)='TRUST_PILLAR'
                AND upper(target_canonical_id) IN ('IDENTITY','INFRASTRUCTURE','FINANCIAL','TRADING','RISK','GOVERNANCE','DUE_DILIGENCE','TRANSPARENCY','INTEGRITY','COMPLIANCE','REPUTATION')
            WHEN relationship_type IN ('SUPPORTED_BY_EVIDENCE','CONTRADICTED_BY_EVIDENCE','CORROBORATED_BY_EVIDENCE') THEN
                upper(target_object_type)='CANONICAL_EVIDENCE'
            WHEN relationship_type='EXAMINED_BY_IIS_CASE' THEN
                upper(target_object_type)='INVESTIGATION'
            WHEN relationship_type='CONTEXTUALIZED_BY_MARKET' THEN
                upper(target_object_type)='MARKET_CONTEXT'
            WHEN relationship_type='RELATED_TO_EVENT' THEN
                upper(target_owner_domain)='EVENT_INTELLIGENCE' AND upper(target_object_type)='CANONICAL_EVENT'
            ELSE false
        END
    ),
    CONSTRAINT ck_ttl_event_relationships_related_event CHECK (
        (relationship_type='RELATED_TO_EVENT' AND related_event_id IS NOT NULL AND related_event_id::text=target_canonical_id AND related_event_id<>event_id)
        OR
        (relationship_type<>'RELATED_TO_EVENT' AND related_event_id IS NULL)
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
        OR
        (length(btrim(source_owner_domain)) BETWEEN 2 AND 96
         AND length(btrim(source_object_type)) BETWEEN 2 AND 64
         AND length(btrim(source_canonical_id)) BETWEEN 1 AND 512)
    )
);

CREATE INDEX ix_ttl_event_relationships_event
    ON public.ttl_event_relationships_v2 (workspace_id, event_id, relationship_type, effective_from DESC);
CREATE INDEX ix_ttl_event_relationships_target
    ON public.ttl_event_relationships_v2 (workspace_id, target_owner_domain, target_object_type, target_canonical_id, effective_from DESC);
CREATE INDEX ix_ttl_event_relationships_related_event
    ON public.ttl_event_relationships_v2 (workspace_id, related_event_id)
    WHERE related_event_id IS NOT NULL;

CREATE TABLE public.ttl_event_identity_adjudications_v2 (
    adjudication_id uuid NOT NULL,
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
        OR
        (length(btrim(adjudicator_owner_domain)) BETWEEN 2 AND 96
         AND length(btrim(adjudicator_object_type)) BETWEEN 2 AND 64
         AND length(btrim(adjudicator_canonical_id)) BETWEEN 1 AND 512)
    ),
    CONSTRAINT ck_ttl_event_adjudication_approval CHECK (
        (decision_state='APPROVED' AND decided_at IS NOT NULL
            AND adjudicator_owner_domain IS NOT NULL AND adjudicator_object_type IS NOT NULL AND adjudicator_canonical_id IS NOT NULL)
        OR decision_state<>'APPROVED'
    ),
    CONSTRAINT ck_ttl_event_adjudication_canonical CHECK (
        (decision='SAME_OCCURRENCE' AND (
            (decision_state='APPROVED' AND canonical_event_id IN (left_event_id,right_event_id))
            OR (decision_state<>'APPROVED' AND canonical_event_id IS NULL)
        ))
        OR
        (decision<>'SAME_OCCURRENCE' AND canonical_event_id IS NULL)
    )
);

CREATE INDEX ix_ttl_event_adjudications_left
    ON public.ttl_event_identity_adjudications_v2 (workspace_id, left_event_id, created_at DESC);
CREATE INDEX ix_ttl_event_adjudications_right
    ON public.ttl_event_identity_adjudications_v2 (workspace_id, right_event_id, created_at DESC);
CREATE INDEX ix_ttl_event_adjudications_canonical
    ON public.ttl_event_identity_adjudications_v2 (workspace_id, canonical_event_id)
    WHERE canonical_event_id IS NOT NULL;

-- The deferred composite FK allows one transaction to insert a selected event
-- and its adjudication without mutating an already-persisted canonical event.
ALTER TABLE public.ttl_canonical_events_v2
    ADD CONSTRAINT fk_ttl_canonical_events_identity_adjudication
    FOREIGN KEY (workspace_id, identity_adjudication_id)
    REFERENCES public.ttl_event_identity_adjudications_v2 (workspace_id, adjudication_id)
    ON DELETE RESTRICT
    DEFERRABLE INITIALLY DEFERRED;

-- Event identities, source observations, relationships and adjudications are immutable.
CREATE FUNCTION public.ttl_event_intelligence_reject_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog','public'
AS $function$
BEGIN
    RAISE EXCEPTION 'Canonical Event Intelligence records are append-only'
        USING ERRCODE='55000';
END;
$function$;

CREATE TRIGGER trg_ttl_canonical_events_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_canonical_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();
CREATE TRIGGER trg_ttl_event_source_observations_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_event_source_observations_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();
CREATE TRIGGER trg_ttl_event_relationships_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_event_relationships_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();
CREATE TRIGGER trg_ttl_event_identity_adjudications_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_event_identity_adjudications_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_event_intelligence_reject_mutation_v2();

-- Workspace membership is checked on every SELECT/INSERT. The runtime role has no UPDATE/DELETE grant.
ALTER TABLE public.ttl_canonical_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_event_source_observations_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_event_relationships_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_event_identity_adjudications_v2 ENABLE ROW LEVEL SECURITY;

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

REVOKE ALL ON public.ttl_canonical_events_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON public.ttl_event_source_observations_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON public.ttl_event_relationships_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON public.ttl_event_identity_adjudications_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_event_intelligence_reject_mutation_v2() FROM PUBLIC, ttl_app_runtime;

GRANT SELECT, INSERT ON public.ttl_canonical_events_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_event_source_observations_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_event_relationships_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_event_identity_adjudications_v2 TO ttl_app_runtime;

COMMIT;
