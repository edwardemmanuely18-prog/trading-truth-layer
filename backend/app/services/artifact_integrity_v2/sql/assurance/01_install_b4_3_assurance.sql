-- TTL Artifact Integrity V2 — B4.3 Institutional Assurance schema foundation.
-- Manual execution only. This installs governance records; it runs no assurance cases.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_advisory_xact_lock(hashtextextended('ttl.artifact-integrity.b4.3-institutional-assurance.v2', 0));

DO $guard$
DECLARE
    v_runtime_super boolean;
    v_runtime_bypass boolean;
    v_workspace_type text;
    v_existing integer;
    v_source_trigger_count integer;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'TTL_B4_3_WRONG_DATABASE: expected neondb';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_B4_3_WRONG_ROLE: expected neondb_owner';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
        RAISE EXCEPTION 'TTL_B4_3_RUNTIME_ROLE_MISSING';
    END IF;
    SELECT rolsuper, rolbypassrls INTO v_runtime_super, v_runtime_bypass
    FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF v_runtime_super IS DISTINCT FROM FALSE OR v_runtime_bypass IS DISTINCT FROM FALSE THEN
        RAISE EXCEPTION 'TTL_B4_3_RUNTIME_SUPERUSER_OR_RLS_BYPASS_FORBIDDEN';
    END IF;
    SELECT data_type INTO v_workspace_type
    FROM information_schema.columns
    WHERE table_schema='public' AND table_name='workspaces' AND column_name='id';
    IF v_workspace_type IS DISTINCT FROM 'integer' THEN
        RAISE EXCEPTION 'TTL_B4_3_WORKSPACE_ID_TYPE_MISMATCH';
    END IF;
    IF to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'TTL_B4_3_APPEND_ONLY_FUNCTION_MISSING';
    END IF;

    SELECT COUNT(*) INTO v_existing
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relname IN (
        'ttl_artifact_integrity_records_v2',
        'ttl_artifact_integrity_reconciliation_runs_v2',
        'ttl_artifact_integrity_reconciliation_findings_v2'
    );
    IF v_existing <> 3 THEN
        RAISE EXCEPTION 'TTL_B4_3_B4_2_FOUNDATION_TABLES_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname IN (
            'ttl_artifact_integrity_records_v2',
            'ttl_artifact_integrity_reconciliation_runs_v2',
            'ttl_artifact_integrity_reconciliation_findings_v2'
          )
          AND (c.relkind <> 'r' OR c.relrowsecurity IS DISTINCT FROM TRUE OR c.relforcerowsecurity IS DISTINCT FROM TRUE)
    ) THEN
        RAISE EXCEPTION 'TTL_B4_3_B4_2_FOUNDATION_RLS_FORCE_REQUIRED';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_runs_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_findings_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT') THEN
        RAISE EXCEPTION 'TTL_B4_3_RUNTIME_SOURCE_READ_PRIVILEGE_MISSING';
    END IF;
    IF has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_runs_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_runs_v2', 'DELETE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_findings_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_findings_v2', 'DELETE') THEN
        RAISE EXCEPTION 'TTL_B4_3_B4_2_SOURCE_MUTATION_PRIVILEGE_FORBIDDEN';
    END IF;
    SELECT COUNT(*) INTO v_source_trigger_count
    FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND NOT t.tgisinternal AND t.tgenabled='O'
      AND c.relname IN ('ttl_artifact_integrity_reconciliation_runs_v2','ttl_artifact_integrity_reconciliation_findings_v2')
      AND pg_get_triggerdef(t.oid) LIKE '%ttl_reject_artifact_integrity_mutation_v2%';
    IF v_source_trigger_count <> 2 THEN
        RAISE EXCEPTION 'TTL_B4_3_B4_2_APPEND_ONLY_TRIGGER_GUARD_FAILED';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname IN (
            'ttl_artifact_integrity_assurance_cases_v2',
            'ttl_artifact_integrity_assurance_case_findings_v2',
            'ttl_artifact_integrity_assurance_reviews_v2',
            'ttl_artifact_integrity_assurance_events_v2',
            'ttl_artifact_integrity_assurance_reports_v2',
            'ix_ttl_artifact_integrity_assurance_cases_created_v2',
            'ix_ttl_artifact_integrity_assurance_findings_source_v2',
            'ix_ttl_artifact_integrity_assurance_reviews_actor_v2',
            'ix_ttl_artifact_integrity_assurance_events_type_v2',
            'ix_ttl_artifact_integrity_assurance_reports_created_v2',
            'uq_ttl_artifact_integrity_assurance_event_decision_v2'
        )
    ) THEN
        RAISE EXCEPTION 'TTL_B4_3_OBJECT_COLLISION: refusing to replace existing relation or index';
    END IF;
END
$guard$;

CREATE TABLE public.ttl_artifact_integrity_assurance_cases_v2 (
    workspace_id INTEGER NOT NULL,
    assurance_case_id UUID NOT NULL DEFAULT gen_random_uuid(),
    reconciliation_run_id UUID NOT NULL,
    inventory_run_id UUID NOT NULL,
    provider_id VARCHAR(96) NOT NULL,
    source_result_status VARCHAR(16) NOT NULL,
    source_reconciliation_digest_sha256 CHAR(64) NOT NULL,
    source_finding_count BIGINT NOT NULL,
    source_finding_snapshot_sha256 CHAR(64) NOT NULL,
    scope_prefix VARCHAR(128) NOT NULL,
    opened_by_user_id INTEGER NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    creation_request_sha256 CHAR(64) NOT NULL,
    opened_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_assurance_cases_v2
        PRIMARY KEY (workspace_id, assurance_case_id),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_case_run_v2
        UNIQUE (workspace_id, reconciliation_run_id),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_case_source_identity_v2
        UNIQUE (workspace_id, assurance_case_id, reconciliation_run_id),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_case_idempotency_v2
        UNIQUE (workspace_id, idempotency_key),
    CONSTRAINT fk_ttl_artifact_integrity_assurance_case_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_integrity_assurance_case_reconciliation_v2
        FOREIGN KEY (workspace_id, reconciliation_run_id)
        REFERENCES public.ttl_artifact_integrity_reconciliation_runs_v2(workspace_id, reconciliation_run_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_assurance_case_provider_v2
        CHECK (length(btrim(provider_id)) BETWEEN 1 AND 96),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_case_status_v2
        CHECK (source_result_status IN ('COMPLETE','LIMITED')),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_case_scope_v2
        CHECK (scope_prefix = 'workspaces/' || workspace_id::text || '/'),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_case_hashes_v2
        CHECK (source_reconciliation_digest_sha256 ~ '^[0-9a-f]{64}$'
           AND source_finding_snapshot_sha256 ~ '^[0-9a-f]{64}$'
           AND creation_request_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_case_counts_v2
        CHECK (source_finding_count BETWEEN 0 AND 3000 AND opened_by_user_id > 0),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_case_idempotency_v2
        CHECK (idempotency_key ~ '^[A-Za-z0-9._:-]{8,128}$')
);

CREATE TABLE public.ttl_artifact_integrity_assurance_case_findings_v2 (
    workspace_id INTEGER NOT NULL,
    assurance_case_id UUID NOT NULL,
    reconciliation_run_id UUID NOT NULL,
    finding_id UUID NOT NULL,
    sequence_number INTEGER NOT NULL,
    source_finding_sha256 CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_assurance_case_findings_v2
        PRIMARY KEY (workspace_id, assurance_case_id, finding_id),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_case_finding_sequence_v2
        UNIQUE (workspace_id, assurance_case_id, sequence_number),
    CONSTRAINT fk_ttl_artifact_integrity_assurance_case_finding_case_source_v2
        FOREIGN KEY (workspace_id, assurance_case_id, reconciliation_run_id)
        REFERENCES public.ttl_artifact_integrity_assurance_cases_v2(workspace_id, assurance_case_id, reconciliation_run_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_integrity_assurance_case_finding_source_v2
        FOREIGN KEY (workspace_id, reconciliation_run_id, finding_id)
        REFERENCES public.ttl_artifact_integrity_reconciliation_findings_v2(workspace_id, reconciliation_run_id, finding_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_assurance_case_finding_sequence_v2
        CHECK (sequence_number > 0),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_case_finding_hash_v2
        CHECK (source_finding_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE TABLE public.ttl_artifact_integrity_assurance_reviews_v2 (
    workspace_id INTEGER NOT NULL,
    assurance_case_id UUID NOT NULL,
    review_id UUID NOT NULL DEFAULT gen_random_uuid(),
    review_number INTEGER NOT NULL,
    reviewer_user_id INTEGER NOT NULL,
    review_decision VARCHAR(32) NOT NULL,
    rationale VARCHAR(4000) NOT NULL,
    assessment_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_finding_snapshot_sha256 CHAR(64) NOT NULL,
    review_sha256 CHAR(64) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_assurance_reviews_v2
        PRIMARY KEY (workspace_id, assurance_case_id, review_id),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_review_number_v2
        UNIQUE (workspace_id, assurance_case_id, review_number),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_review_idempotency_v2
        UNIQUE (workspace_id, assurance_case_id, idempotency_key),
    CONSTRAINT fk_ttl_artifact_integrity_assurance_review_case_v2
        FOREIGN KEY (workspace_id, assurance_case_id)
        REFERENCES public.ttl_artifact_integrity_assurance_cases_v2(workspace_id, assurance_case_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_assurance_review_number_v2
        CHECK (review_number > 0 AND reviewer_user_id > 0),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_review_decision_v2
        CHECK (review_decision IN ('CONCUR','CHALLENGE','INSUFFICIENT_EVIDENCE','REQUEST_REASSESSMENT')),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_review_rationale_v2
        CHECK (length(btrim(rationale)) BETWEEN 16 AND 4000),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_review_json_v2
        CHECK (jsonb_typeof(assessment_json)='object' AND pg_column_size(assessment_json) <= 24576),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_review_hashes_v2
        CHECK (source_finding_snapshot_sha256 ~ '^[0-9a-f]{64}$' AND review_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_review_idempotency_v2
        CHECK (idempotency_key ~ '^[A-Za-z0-9._:-]{8,128}$')
);

CREATE TABLE public.ttl_artifact_integrity_assurance_events_v2 (
    workspace_id INTEGER NOT NULL,
    assurance_case_id UUID NOT NULL,
    event_id UUID NOT NULL DEFAULT gen_random_uuid(),
    sequence_number INTEGER NOT NULL,
    event_type VARCHAR(40) NOT NULL,
    actor_user_id INTEGER NOT NULL,
    related_finding_id UUID,
    related_event_id UUID,
    related_review_id UUID,
    event_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    event_payload_sha256 CHAR(64) NOT NULL,
    previous_event_sha256 CHAR(64),
    event_sha256 CHAR(64) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT pk_ttl_artifact_integrity_assurance_events_v2
        PRIMARY KEY (workspace_id, assurance_case_id, event_id),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_event_sequence_v2
        UNIQUE (workspace_id, assurance_case_id, sequence_number),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_event_idempotency_v2
        UNIQUE (workspace_id, assurance_case_id, idempotency_key),
    CONSTRAINT fk_ttl_artifact_integrity_assurance_event_case_v2
        FOREIGN KEY (workspace_id, assurance_case_id)
        REFERENCES public.ttl_artifact_integrity_assurance_cases_v2(workspace_id, assurance_case_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_integrity_assurance_event_finding_v2
        FOREIGN KEY (workspace_id, assurance_case_id, related_finding_id)
        REFERENCES public.ttl_artifact_integrity_assurance_case_findings_v2(workspace_id, assurance_case_id, finding_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_integrity_assurance_event_related_event_v2
        FOREIGN KEY (workspace_id, assurance_case_id, related_event_id)
        REFERENCES public.ttl_artifact_integrity_assurance_events_v2(workspace_id, assurance_case_id, event_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_integrity_assurance_event_review_v2
        FOREIGN KEY (workspace_id, assurance_case_id, related_review_id)
        REFERENCES public.ttl_artifact_integrity_assurance_reviews_v2(workspace_id, assurance_case_id, review_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_assurance_event_sequence_v2
        CHECK (sequence_number > 0 AND actor_user_id > 0),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_event_type_v2
        CHECK (event_type IN (
            'CASE_OPENED','REVIEW_RECORDED','DISPOSITION_PROPOSED',
            'DISPOSITION_APPROVED','DISPOSITION_REJECTED','CASE_CLOSED',
            'REPORT_SNAPSHOT_CREATED'
        )),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_event_chain_v2
        CHECK ((sequence_number=1 AND previous_event_sha256 IS NULL AND event_type='CASE_OPENED')
            OR (sequence_number>1 AND previous_event_sha256 ~ '^[0-9a-f]{64}$' AND event_type<>'CASE_OPENED')),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_event_hashes_v2
        CHECK (event_payload_sha256 ~ '^[0-9a-f]{64}$' AND event_sha256 ~ '^[0-9a-f]{64}$'
           AND (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$')),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_event_payload_v2
        CHECK (jsonb_typeof(event_payload_json)='object' AND pg_column_size(event_payload_json) <= 24576),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_event_relations_v2
        CHECK (
            (event_type='CASE_OPENED' AND related_finding_id IS NULL AND related_event_id IS NULL AND related_review_id IS NULL)
            OR (event_type='REVIEW_RECORDED' AND related_finding_id IS NULL AND related_event_id IS NULL AND related_review_id IS NOT NULL)
            OR (event_type='DISPOSITION_PROPOSED' AND related_finding_id IS NOT NULL AND related_event_id IS NULL AND related_review_id IS NULL)
            OR (event_type IN ('DISPOSITION_APPROVED','DISPOSITION_REJECTED') AND related_finding_id IS NULL AND related_event_id IS NOT NULL AND related_review_id IS NULL)
            OR (event_type IN ('CASE_CLOSED','REPORT_SNAPSHOT_CREATED') AND related_finding_id IS NULL AND related_event_id IS NULL AND related_review_id IS NULL)
        ),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_event_idempotency_v2
        CHECK (idempotency_key ~ '^[A-Za-z0-9._:-]{8,128}$')
);

CREATE UNIQUE INDEX uq_ttl_artifact_integrity_assurance_event_decision_v2
    ON public.ttl_artifact_integrity_assurance_events_v2(workspace_id, assurance_case_id, related_event_id)
    WHERE event_type IN ('DISPOSITION_APPROVED','DISPOSITION_REJECTED');

CREATE TABLE public.ttl_artifact_integrity_assurance_reports_v2 (
    workspace_id INTEGER NOT NULL,
    assurance_case_id UUID NOT NULL,
    report_id UUID NOT NULL DEFAULT gen_random_uuid(),
    version_number INTEGER NOT NULL,
    report_type VARCHAR(32) NOT NULL,
    report_document_json JSONB NOT NULL,
    report_sha256 CHAR(64) NOT NULL,
    source_snapshot_sha256 CHAR(64) NOT NULL,
    source_event_sequence_number INTEGER NOT NULL,
    source_event_sha256 CHAR(64) NOT NULL,
    created_by_user_id INTEGER NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_assurance_reports_v2
        PRIMARY KEY (workspace_id, assurance_case_id, report_id),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_report_version_v2
        UNIQUE (workspace_id, assurance_case_id, version_number),
    CONSTRAINT uq_ttl_artifact_integrity_assurance_report_idempotency_v2
        UNIQUE (workspace_id, assurance_case_id, idempotency_key),
    CONSTRAINT fk_ttl_artifact_integrity_assurance_report_case_v2
        FOREIGN KEY (workspace_id, assurance_case_id)
        REFERENCES public.ttl_artifact_integrity_assurance_cases_v2(workspace_id, assurance_case_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_assurance_report_version_v2
        CHECK (version_number > 0 AND source_event_sequence_number > 0 AND created_by_user_id > 0),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_report_type_v2
        CHECK (report_type IN ('INTERIM_ASSURANCE','FINAL_ASSURANCE','LIMITED_ASSURANCE')),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_report_hashes_v2
        CHECK (report_sha256 ~ '^[0-9a-f]{64}$'
           AND source_snapshot_sha256 ~ '^[0-9a-f]{64}$'
           AND source_event_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_report_document_v2
        CHECK (jsonb_typeof(report_document_json)='object' AND pg_column_size(report_document_json) <= 327680),
    CONSTRAINT ck_ttl_artifact_integrity_assurance_report_idempotency_v2
        CHECK (idempotency_key ~ '^[A-Za-z0-9._:-]{8,128}$')
);

CREATE INDEX ix_ttl_artifact_integrity_assurance_cases_created_v2
    ON public.ttl_artifact_integrity_assurance_cases_v2(workspace_id, opened_at DESC);
CREATE INDEX ix_ttl_artifact_integrity_assurance_findings_source_v2
    ON public.ttl_artifact_integrity_assurance_case_findings_v2(workspace_id, reconciliation_run_id, sequence_number);
CREATE INDEX ix_ttl_artifact_integrity_assurance_reviews_actor_v2
    ON public.ttl_artifact_integrity_assurance_reviews_v2(workspace_id, reviewer_user_id, created_at DESC);
CREATE INDEX ix_ttl_artifact_integrity_assurance_events_type_v2
    ON public.ttl_artifact_integrity_assurance_events_v2(workspace_id, assurance_case_id, event_type, sequence_number);
CREATE INDEX ix_ttl_artifact_integrity_assurance_reports_created_v2
    ON public.ttl_artifact_integrity_assurance_reports_v2(workspace_id, assurance_case_id, version_number DESC);

ALTER TABLE public.ttl_artifact_integrity_assurance_cases_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_assurance_cases_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_assurance_case_findings_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_assurance_case_findings_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_assurance_reviews_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_assurance_reviews_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_assurance_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_assurance_events_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_assurance_reports_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_assurance_reports_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_artifact_integrity_assurance_cases_select_v2
ON public.ttl_artifact_integrity_assurance_cases_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_assurance_cases_insert_v2
ON public.ttl_artifact_integrity_assurance_cases_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_artifact_integrity_assurance_case_findings_select_v2
ON public.ttl_artifact_integrity_assurance_case_findings_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_assurance_case_findings_insert_v2
ON public.ttl_artifact_integrity_assurance_case_findings_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_artifact_integrity_assurance_reviews_select_v2
ON public.ttl_artifact_integrity_assurance_reviews_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_assurance_reviews_insert_v2
ON public.ttl_artifact_integrity_assurance_reviews_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_artifact_integrity_assurance_events_select_v2
ON public.ttl_artifact_integrity_assurance_events_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_assurance_events_insert_v2
ON public.ttl_artifact_integrity_assurance_events_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_artifact_integrity_assurance_reports_select_v2
ON public.ttl_artifact_integrity_assurance_reports_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_assurance_reports_insert_v2
ON public.ttl_artifact_integrity_assurance_reports_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE TRIGGER trg_ttl_artifact_integrity_assurance_cases_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_assurance_cases_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_assurance_case_findings_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_assurance_case_findings_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_assurance_reviews_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_assurance_reviews_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_assurance_events_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_assurance_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_assurance_reports_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_assurance_reports_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();

REVOKE ALL PRIVILEGES ON TABLE
    public.ttl_artifact_integrity_assurance_cases_v2,
    public.ttl_artifact_integrity_assurance_case_findings_v2,
    public.ttl_artifact_integrity_assurance_reviews_v2,
    public.ttl_artifact_integrity_assurance_events_v2,
    public.ttl_artifact_integrity_assurance_reports_v2
FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE
    public.ttl_artifact_integrity_assurance_cases_v2,
    public.ttl_artifact_integrity_assurance_case_findings_v2,
    public.ttl_artifact_integrity_assurance_reviews_v2,
    public.ttl_artifact_integrity_assurance_events_v2,
    public.ttl_artifact_integrity_assurance_reports_v2
TO ttl_app_runtime;

DO $privilege_guard$
DECLARE
    v_table regclass;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'public.ttl_artifact_integrity_assurance_cases_v2'::regclass,
        'public.ttl_artifact_integrity_assurance_case_findings_v2'::regclass,
        'public.ttl_artifact_integrity_assurance_reviews_v2'::regclass,
        'public.ttl_artifact_integrity_assurance_events_v2'::regclass,
        'public.ttl_artifact_integrity_assurance_reports_v2'::regclass
    ] LOOP
        IF NOT has_table_privilege('ttl_app_runtime', v_table, 'SELECT')
           OR NOT has_table_privilege('ttl_app_runtime', v_table, 'INSERT')
           OR has_table_privilege('ttl_app_runtime', v_table, 'UPDATE')
           OR has_table_privilege('ttl_app_runtime', v_table, 'DELETE')
           OR has_table_privilege('ttl_app_runtime', v_table, 'TRUNCATE')
           OR has_table_privilege('ttl_app_runtime', v_table, 'TRIGGER')
           OR has_table_privilege('ttl_app_runtime', v_table, 'REFERENCES') THEN
            RAISE EXCEPTION 'TTL_B4_3_RUNTIME_PRIVILEGE_GUARD_FAILED: %', v_table;
        END IF;
    END LOOP;
END
$privilege_guard$;

COMMENT ON TABLE public.ttl_artifact_integrity_assurance_cases_v2 IS
    'TTL V2 B4.3 immutable assurance case anchors bound to one exact B4.2 reconciliation run in one workspace.';
COMMENT ON TABLE public.ttl_artifact_integrity_assurance_case_findings_v2 IS
    'TTL V2 B4.3 immutable links and hashes for the exact B4.2 finding snapshot reviewed by an assurance case.';
COMMENT ON TABLE public.ttl_artifact_integrity_assurance_reviews_v2 IS
    'TTL V2 B4.3 append-only independent reviews; reviewer identity cannot equal the case opener at the service boundary.';
COMMENT ON TABLE public.ttl_artifact_integrity_assurance_events_v2 IS
    'TTL V2 B4.3 append-only per-case SHA-256 event chain for review, controlled disposition, closure and report issuance.';
COMMENT ON TABLE public.ttl_artifact_integrity_assurance_reports_v2 IS
    'TTL V2 B4.3 immutable, versioned canonical JSON report snapshots bound to a case source snapshot and event-chain head.';

COMMIT;
