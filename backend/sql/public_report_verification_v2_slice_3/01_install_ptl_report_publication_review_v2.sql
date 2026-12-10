-- TTL Public Report Verification V2 / Slice 3
-- Additive, append-only PTL report-level publication review ledger.
-- Does not modify subject/profile publication tables or existing records.
-- Apply only after 00_preflight passes on notifications_acceptance.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

DO $install_guard$
DECLARE
    v_branch text;
    v_runtime record;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_INSTALL_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_INSTALL_WRONG_NEON_TARGET';
    END IF;
    IF to_regclass('public.ttl_ptl_report_publication_reviews_v2') IS NOT NULL
       OR to_regclass('public.ttl_ptl_report_publication_review_events_v2') IS NOT NULL
       OR to_regprocedure('public.ttl_ptl_report_review_event_guard_v2()') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_INSTALL_OBJECT_COLLISION';
    END IF;
    SELECT rolsuper, rolbypassrls INTO v_runtime
    FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF NOT FOUND OR v_runtime.rolsuper OR v_runtime.rolbypassrls THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_INSTALL_RUNTIME_ROLE_INVALID';
    END IF;
    IF to_regprocedure('public.ttl_ptl08_reject_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_INSTALL_PTL_IMMUTABILITY_GUARD_MISSING';
    END IF;
END
$install_guard$;

-- Immutable approved-summary proposal, tied to one exact PTL artifact and AIV2 version.
CREATE TABLE public.ttl_ptl_report_publication_reviews_v2 (
    workspace_id integer NOT NULL,
    review_id uuid NOT NULL,
    source_domain varchar(96) NOT NULL,
    source_type varchar(96) NOT NULL,
    source_reference varchar(256) NOT NULL,
    source_version varchar(128) NOT NULL,
    ptl_artifact_id uuid NOT NULL,
    ptl_artifact_version integer NOT NULL,
    integrity_artifact_id uuid NOT NULL,
    integrity_artifact_version integer NOT NULL,
    integrity_manifest_sha256 char(64) NOT NULL,
    source_classification varchar(16) NOT NULL,
    report_type varchar(64) NOT NULL,
    report_title varchar(240) NOT NULL,
    report_version integer NOT NULL,
    report_series_id uuid NOT NULL,
    public_summary varchar(4000) NOT NULL,
    disclosure_mode varchar(24) NOT NULL,
    projection_sha256 char(64) NOT NULL,
    submitted_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL,
    CONSTRAINT pk_ttl_ptl_report_publication_reviews_v2 PRIMARY KEY (workspace_id, review_id),
    CONSTRAINT uq_ttl_ptl_report_review_series_version_v2 UNIQUE (workspace_id, report_series_id, report_version),
    CONSTRAINT fk_ttl_ptl_report_review_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_report_review_submitter_v2
        FOREIGN KEY (submitted_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_report_review_ptl_artifact_v2
        FOREIGN KEY (workspace_id, ptl_artifact_id, ptl_artifact_version)
        REFERENCES public.ttl_ptl_artifacts_v2(workspace_id, artifact_id, artifact_version) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_report_review_aiv2_v2
        FOREIGN KEY (workspace_id, integrity_artifact_id, integrity_artifact_version)
        REFERENCES public.ttl_artifact_integrity_records_v2(workspace_id, artifact_id, artifact_version) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_report_review_source_domain_v2 CHECK (source_domain = 'PUBLIC_TRUST_LAYER'),
    CONSTRAINT ck_ttl_ptl_report_review_source_type_v2 CHECK (source_type IN ('ALLOCATOR_DUE_DILIGENCE_REPORT','INVESTIGATION_REPORT_PROJECTION')),
    CONSTRAINT ck_ttl_ptl_report_review_source_ref_v2 CHECK (
        (source_type='ALLOCATOR_DUE_DILIGENCE_REPORT' AND source_reference LIKE 'PTL_ARTIFACT:%') OR
        (source_type='INVESTIGATION_REPORT_PROJECTION' AND source_reference LIKE 'PTL_IIS_HANDOFF:IIS-RPT-DIST-%')
    ),
    CONSTRAINT ck_ttl_ptl_report_review_source_version_v2 CHECK (length(btrim(source_version)) BETWEEN 1 AND 128),
    CONSTRAINT ck_ttl_ptl_report_review_versions_v2 CHECK (ptl_artifact_version >= 1 AND integrity_artifact_version >= 1 AND report_version >= 1),
    CONSTRAINT ck_ttl_ptl_report_review_aiv2_hash_v2 CHECK (integrity_manifest_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_ptl_report_review_projection_hash_v2 CHECK (projection_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_ptl_report_review_classification_v2 CHECK (source_classification IN ('INTERNAL','CONFIDENTIAL','RESTRICTED')),
    CONSTRAINT ck_ttl_ptl_report_review_report_type_v2 CHECK (
        (source_type='ALLOCATOR_DUE_DILIGENCE_REPORT' AND report_type='ALLOCATOR_DUE_DILIGENCE_REPORT') OR
        (source_type='INVESTIGATION_REPORT_PROJECTION' AND report_type='IIS_INVESTIGATION_REPORT')
    ),
    CONSTRAINT ck_ttl_ptl_report_review_title_v2 CHECK (length(btrim(report_title)) BETWEEN 1 AND 240),
    CONSTRAINT ck_ttl_ptl_report_review_summary_v2 CHECK (length(btrim(public_summary)) BETWEEN 1 AND 4000),
    CONSTRAINT ck_ttl_ptl_report_review_disclosure_v2 CHECK (disclosure_mode IN ('SUMMARY_ONLY','REDACTED_SUMMARY'))
);

CREATE INDEX ix_ttl_ptl_report_reviews_source_v2
    ON public.ttl_ptl_report_publication_reviews_v2(workspace_id, ptl_artifact_id, ptl_artifact_version, created_at DESC);
CREATE INDEX ix_ttl_ptl_report_reviews_series_v2
    ON public.ttl_ptl_report_publication_reviews_v2(workspace_id, report_series_id, report_version DESC);

-- Hash-chained events: SUBMITTED -> DISCLOSURE_REVIEW decision -> PUBLICATION_AUTHORIZATION decision.
CREATE TABLE public.ttl_ptl_report_publication_review_events_v2 (
    workspace_id integer NOT NULL,
    event_id uuid NOT NULL,
    review_id uuid NOT NULL,
    event_sequence integer NOT NULL,
    event_type varchar(24) NOT NULL,
    approval_stage varchar(32),
    decision varchar(16),
    reason varchar(1000) NOT NULL,
    actor_user_id integer NOT NULL,
    previous_event_sha256 char(64),
    event_sha256 char(64) NOT NULL,
    created_at timestamptz NOT NULL,
    CONSTRAINT pk_ttl_ptl_report_publication_review_events_v2 PRIMARY KEY (workspace_id, event_id),
    CONSTRAINT uq_ttl_ptl_report_review_event_sequence_v2 UNIQUE (workspace_id, review_id, event_sequence),
    CONSTRAINT fk_ttl_ptl_report_review_event_review_v2
        FOREIGN KEY (workspace_id, review_id)
        REFERENCES public.ttl_ptl_report_publication_reviews_v2(workspace_id, review_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_report_review_event_actor_v2
        FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_report_review_event_sequence_v2 CHECK (event_sequence BETWEEN 1 AND 3),
    CONSTRAINT ck_ttl_ptl_report_review_event_type_v2 CHECK (event_type IN ('SUBMITTED','DECISION_RECORDED')),
    CONSTRAINT ck_ttl_ptl_report_review_event_decision_shape_v2 CHECK (
        (event_type='SUBMITTED' AND approval_stage IS NULL AND decision IS NULL) OR
        (event_type='DECISION_RECORDED' AND approval_stage IN ('DISCLOSURE_REVIEW','PUBLICATION_AUTHORIZATION') AND decision IN ('APPROVED','REJECTED'))
    ),
    CONSTRAINT ck_ttl_ptl_report_review_event_reason_v2 CHECK (length(btrim(reason)) BETWEEN 1 AND 1000),
    CONSTRAINT ck_ttl_ptl_report_review_event_hash_v2 CHECK (event_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_ptl_report_review_event_previous_hash_v2 CHECK (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE UNIQUE INDEX uq_ttl_ptl_report_review_decision_stage_v2
    ON public.ttl_ptl_report_publication_review_events_v2(workspace_id, review_id, approval_stage)
    WHERE event_type='DECISION_RECORDED';
CREATE INDEX ix_ttl_ptl_report_review_events_chain_v2
    ON public.ttl_ptl_report_publication_review_events_v2(workspace_id, review_id, event_sequence);

ALTER TABLE public.ttl_ptl_report_publication_reviews_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_report_publication_reviews_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_report_publication_review_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_report_publication_review_events_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_ptl_report_review_workspace_scope_v2
    ON public.ttl_ptl_report_publication_reviews_v2
    FOR ALL TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_ptl_report_review_submitter_insert_v2
    ON public.ttl_ptl_report_publication_reviews_v2
    AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (submitted_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);

CREATE POLICY ttl_ptl_report_review_event_workspace_scope_v2
    ON public.ttl_ptl_report_publication_review_events_v2
    FOR ALL TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_ptl_report_review_event_actor_insert_v2
    ON public.ttl_ptl_report_publication_review_events_v2
    AS RESTRICTIVE FOR INSERT TO ttl_app_runtime
    WITH CHECK (actor_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);

CREATE FUNCTION public.ttl_ptl_report_review_event_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog'
AS $guard$
DECLARE
    v_submitter integer;
    v_last_sequence integer;
    v_last_hash text;
    v_last_stage text;
    v_last_decision text;
    v_last_actor integer;
BEGIN
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('ttl.ptl_report_review_v2:' || NEW.workspace_id::text || ':' || NEW.review_id::text, 0)
    );

    SELECT submitted_by_user_id INTO v_submitter
    FROM public.ttl_ptl_report_publication_reviews_v2
    WHERE workspace_id=NEW.workspace_id AND review_id=NEW.review_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_PARENT_NOT_FOUND';
    END IF;

    SELECT event_sequence, event_sha256, approval_stage, decision, actor_user_id
      INTO v_last_sequence, v_last_hash, v_last_stage, v_last_decision, v_last_actor
    FROM public.ttl_ptl_report_publication_review_events_v2
    WHERE workspace_id=NEW.workspace_id AND review_id=NEW.review_id
    ORDER BY event_sequence DESC
    LIMIT 1;

    IF NOT FOUND THEN
        IF NEW.event_sequence <> 1 OR NEW.event_type <> 'SUBMITTED'
           OR NEW.actor_user_id <> v_submitter
           OR NEW.approval_stage IS NOT NULL OR NEW.decision IS NOT NULL
           OR NEW.previous_event_sha256 IS NOT NULL THEN
            RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_FIRST_EVENT_INVALID';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.event_sequence <> v_last_sequence + 1
       OR NEW.previous_event_sha256 IS DISTINCT FROM v_last_hash THEN
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_EVENT_CHAIN_SEQUENCE_OR_HASH_INVALID';
    END IF;
    IF NEW.event_type <> 'DECISION_RECORDED' OR NEW.actor_user_id = v_submitter THEN
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_EVENT_TYPE_OR_SUBMITTER_SEPARATION_INVALID';
    END IF;
    IF NEW.event_sequence = 2 THEN
        IF NEW.approval_stage <> 'DISCLOSURE_REVIEW' THEN
            RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_DISCLOSURE_STAGE_REQUIRED_FIRST';
        END IF;
    ELSIF NEW.event_sequence = 3 THEN
        IF v_last_sequence <> 2 OR v_last_stage <> 'DISCLOSURE_REVIEW' OR v_last_decision <> 'APPROVED'
           OR NEW.approval_stage <> 'PUBLICATION_AUTHORIZATION'
           OR NEW.actor_user_id = v_last_actor THEN
            RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_PUBLICATION_STAGE_OR_INDEPENDENCE_INVALID';
        END IF;
    ELSE
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_TERMINAL_STATE_REJECTS_MORE_EVENTS';
    END IF;
    RETURN NEW;
END;
$guard$;
ALTER FUNCTION public.ttl_ptl_report_review_event_guard_v2() OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ptl_report_review_event_guard_v2() FROM PUBLIC, ttl_app_runtime;

CREATE TRIGGER trg_ttl_ptl_report_review_event_guard_v2
    BEFORE INSERT ON public.ttl_ptl_report_publication_review_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_report_review_event_guard_v2();

CREATE TRIGGER trg_ttl_ptl_report_review_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_ptl_report_publication_reviews_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ttl_ptl_report_review_reject_truncate_v2
    BEFORE TRUNCATE ON public.ttl_ptl_report_publication_reviews_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ttl_ptl_report_review_events_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_ptl_report_publication_review_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();
CREATE TRIGGER trg_ttl_ptl_report_review_events_reject_truncate_v2
    BEFORE TRUNCATE ON public.ttl_ptl_report_publication_review_events_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ptl08_reject_mutation_v2();

REVOKE ALL PRIVILEGES ON TABLE
    public.ttl_ptl_report_publication_reviews_v2,
    public.ttl_ptl_report_publication_review_events_v2
FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE public.ttl_ptl_report_publication_reviews_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE public.ttl_ptl_report_publication_review_events_v2 TO ttl_app_runtime;

COMMENT ON TABLE public.ttl_ptl_report_publication_reviews_v2 IS
    'Independent PTL report-level publication review snapshot. Separate from PTL subject/profile publication governance; exact PTL and AIV2 artifact versions are immutable.';
COMMENT ON TABLE public.ttl_ptl_report_publication_review_events_v2 IS
    'Append-only two-stage PTL non-claim report approval ledger: disclosure review followed by independent publication authorization. Event sequence and previous-hash continuity are database-guarded.';

COMMIT;
