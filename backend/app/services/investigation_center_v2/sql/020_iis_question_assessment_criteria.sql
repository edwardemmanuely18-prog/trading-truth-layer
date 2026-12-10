-- TTL IIS Assessment Criteria Governance - additive, immutable criteria revisions.
-- Requires 020_iis_question_assessment_criteria_preflight.sql to pass.
-- No existing question, scope, workplan or decision rows are rewritten.

BEGIN;

DO $$
DECLARE
    source_table CONSTANT TEXT := 'ttl_iis_workplans_v2';
    table_name TEXT;
    source_policy RECORD;
    target_policy_name TEXT;
    roles_sql TEXT;
    using_sql TEXT;
    check_sql TEXT;
    source_rls BOOLEAN;
    source_force_rls BOOLEAN;
    source_policy_count INTEGER;
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
       OR to_regclass('public.ttl_iis_scope_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_questions_v2') IS NULL
       OR to_regclass('public.ttl_iis_workplans_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_idempotency_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS assessment criteria prerequisites are incomplete; run the read-only preflight';
    END IF;

    IF to_regclass('public.ttl_iis_question_criteria_revisions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_question_criteria_reviews_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_question_criteria_decisions_v2') IS NOT NULL
       OR to_regprocedure('public.ttl_iis_guard_assessment_criteria_revision_v2()') IS NOT NULL
       OR to_regprocedure('public.ttl_iis_reject_assessment_criteria_ledger_mutation_v2()') IS NOT NULL
       OR to_regprocedure('public.ttl_iis_guard_assessment_criteria_ledger_insert_v2()') IS NOT NULL THEN
        RAISE EXCEPTION 'An IIS assessment-criteria table or guard function already exists; reconcile before applying';
    END IF;

    SELECT c.relrowsecurity, c.relforcerowsecurity
      INTO source_rls, source_force_rls
    FROM pg_class c
    WHERE c.oid=to_regclass('public.' || source_table);
    SELECT COUNT(*) INTO source_policy_count
    FROM pg_policies p WHERE p.schemaname='public' AND p.tablename=source_table;
    IF COALESCE(source_rls, false) IS NOT TRUE OR source_policy_count < 1 THEN
        RAISE EXCEPTION 'Existing IIS workplan RLS/policies are not present; refusing to create criteria tables without a source isolation policy';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
        RAISE EXCEPTION 'Required application role ttl_app_runtime does not exist; refusing to create IIS criteria tables';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_policies p
        WHERE p.schemaname='public'
          AND p.tablename='ttl_iis_workplans_v2'
          AND p.cmd='UPDATE'
          AND 'ttl_app_runtime'::name = ANY(p.roles)
          AND p.qual ILIKE '%workspace_id%'
          AND p.qual ILIKE '%ttl.workspace_id%'
          AND p.with_check ILIKE '%workspace_id%'
          AND p.with_check ILIKE '%ttl.workspace_id%'
    ) THEN
        RAISE EXCEPTION 'The existing workspace-scoped ttl_app_runtime UPDATE RLS policy on IIS workplans is missing or does not match the required workspace scope';
    END IF;

    IF has_table_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'UPDATE') THEN
        RAISE EXCEPTION 'ttl_app_runtime already has table-level workplan UPDATE; reconcile the existing privilege boundary before applying the additive grant';
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns c
        WHERE c.table_schema='public' AND c.table_name='ttl_iis_workplans_v2'
          AND c.column_name <> ALL(ARRAY[
              'status','submitted_by_user_id','submitted_at','updated_at',
              'reviewed_by_user_id','reviewed_at','review_rationale',
              'decided_by_user_id','decided_at','decision_rationale'
          ])
          AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', c.column_name, 'UPDATE')
    ) THEN
        RAISE EXCEPTION 'ttl_app_runtime already has UPDATE on a non-lifecycle workplan column; refusing to broaden or normalize privileges automatically';
    END IF;

    IF NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'status', 'UPDATE WITH GRANT OPTION')
       OR NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'submitted_by_user_id', 'UPDATE WITH GRANT OPTION')
       OR NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'submitted_at', 'UPDATE WITH GRANT OPTION')
       OR NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'updated_at', 'UPDATE WITH GRANT OPTION')
       OR NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'reviewed_by_user_id', 'UPDATE WITH GRANT OPTION')
       OR NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'reviewed_at', 'UPDATE WITH GRANT OPTION')
       OR NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'review_rationale', 'UPDATE WITH GRANT OPTION')
       OR NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'decided_by_user_id', 'UPDATE WITH GRANT OPTION')
       OR NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'decided_at', 'UPDATE WITH GRANT OPTION')
       OR NOT has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'decision_rationale', 'UPDATE WITH GRANT OPTION') THEN
        RAISE EXCEPTION 'Current migration role cannot grant the required workplan lifecycle column UPDATE privileges to ttl_app_runtime';
    END IF;

    IF NOT has_table_privilege(current_user, 'public.ttl_iis_workplans_v2', 'SELECT')
       OR NOT has_table_privilege(current_user, 'public.ttl_iis_workplans_v2', 'INSERT')
       OR NOT has_table_privilege(current_user, 'public.ttl_iis_workplans_v2', 'UPDATE')
       OR NOT has_table_privilege(current_user, 'public.ttl_investigation_events_v2', 'INSERT')
       OR NOT has_table_privilege(current_user, 'public.ttl_iis_idempotency_v2', 'SELECT')
       OR NOT has_table_privilege(current_user, 'public.ttl_iis_idempotency_v2', 'INSERT')
       OR NOT has_schema_privilege(current_user, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'Current role lacks the IIS workplan/event/idempotency privileges or schema creation authority required for this additive extension';
    END IF;
END $$;

CREATE TABLE public.ttl_iis_question_criteria_revisions_v2 (
    revision_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_hash CHAR(64) NOT NULL,
    question_record_hash CHAR(64) NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    workplan_id TEXT NOT NULL,
    workplan_version_number INTEGER NOT NULL,
    workplan_hash CHAR(64) NOT NULL,
    version_number INTEGER NOT NULL,
    supersedes_revision_id TEXT,
    status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
    criteria_payload_json JSONB NOT NULL,
    revision_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    submitted_by_user_id VARCHAR(128),
    submitted_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_criteria_revision_case_question_scope_identity
        UNIQUE (workspace_id, investigation_id, question_id, scope_version_id, revision_id),
    -- The review and decision ledgers reference this exact three-column key.
    -- revision_id is globally unique, but PostgreSQL requires an exact unique
    -- constraint for the composite foreign-key target.
    CONSTRAINT uq_iis_criteria_revision_case_identity
        UNIQUE (workspace_id, investigation_id, revision_id),
    CONSTRAINT uq_iis_criteria_revision_version
        UNIQUE (workspace_id, investigation_id, question_id, scope_version_id, version_number),
    CONSTRAINT fk_iis_criteria_revision_case
        FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES public.ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_criteria_revision_scope
        FOREIGN KEY (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES public.ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_criteria_revision_question
        FOREIGN KEY (workspace_id, investigation_id, scope_version_id, question_id)
        REFERENCES public.ttl_iis_questions_v2(workspace_id, investigation_id, scope_version_id, question_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_criteria_revision_workplan
        FOREIGN KEY (workspace_id, investigation_id, workplan_id, workplan_version_number)
        REFERENCES public.ttl_iis_workplans_v2(workspace_id, investigation_id, workplan_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_criteria_revision_supersedes
        FOREIGN KEY (workspace_id, investigation_id, question_id, scope_version_id, supersedes_revision_id)
        REFERENCES public.ttl_iis_question_criteria_revisions_v2(workspace_id, investigation_id, question_id, scope_version_id, revision_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_criteria_revision_version CHECK (version_number > 0 AND mandate_version > 0 AND workplan_version_number > 0),
    CONSTRAINT ck_iis_criteria_revision_status CHECK (status IN ('DRAFT','SUBMITTED','REVIEWED','RETURNED','APPROVED','REJECTED','SUPERSEDED')),
    CONSTRAINT ck_iis_criteria_revision_hash CHECK (revision_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_criteria_source_hashes CHECK (scope_hash ~ '^[0-9a-f]{64}$' AND question_record_hash ~ '^[0-9a-f]{64}$' AND workplan_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_criteria_revision_payload CHECK (
        jsonb_typeof(criteria_payload_json)='object'
        AND jsonb_typeof(criteria_payload_json->'criteria')='array'
        AND jsonb_typeof(criteria_payload_json->'rationale')='string'
        AND jsonb_array_length(criteria_payload_json->'criteria') BETWEEN 1 AND 25
    )
);

CREATE INDEX ix_iis_criteria_revision_question_history
    ON public.ttl_iis_question_criteria_revisions_v2(workspace_id, investigation_id, question_id, scope_version_id, version_number DESC);
CREATE INDEX ix_iis_criteria_revision_workplan_status
    ON public.ttl_iis_question_criteria_revisions_v2(workspace_id, investigation_id, workplan_id, status, created_at DESC);
CREATE UNIQUE INDEX uq_iis_criteria_one_open_revision_per_workplan
    ON public.ttl_iis_question_criteria_revisions_v2(workspace_id, investigation_id, question_id, scope_version_id, workplan_id)
    WHERE status IN ('DRAFT','SUBMITTED','REVIEWED');
CREATE UNIQUE INDEX uq_iis_criteria_one_approved_revision_per_question_scope
    ON public.ttl_iis_question_criteria_revisions_v2(workspace_id, investigation_id, question_id, scope_version_id)
    WHERE status='APPROVED';

CREATE TABLE public.ttl_iis_question_criteria_reviews_v2 (
    review_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    reviewer_user_id VARCHAR(128) NOT NULL,
    review_decision VARCHAR(24) NOT NULL,
    rationale TEXT NOT NULL,
    revision_hash CHAR(64) NOT NULL,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_criteria_review_one_per_revision UNIQUE (workspace_id, investigation_id, revision_id),
    CONSTRAINT fk_iis_criteria_review_revision
        FOREIGN KEY (workspace_id, investigation_id, revision_id)
        REFERENCES public.ttl_iis_question_criteria_revisions_v2(workspace_id, investigation_id, revision_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_criteria_review_decision CHECK (review_decision IN ('RECOMMEND','RETURN')),
    CONSTRAINT ck_iis_criteria_review_hash CHECK (revision_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_criteria_review_rationale CHECK (length(btrim(rationale)) BETWEEN 16 AND 5000)
);
CREATE INDEX ix_iis_criteria_reviews_case_time
    ON public.ttl_iis_question_criteria_reviews_v2(workspace_id, investigation_id, reviewed_at DESC);

CREATE TABLE public.ttl_iis_question_criteria_decisions_v2 (
    decision_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    approver_user_id VARCHAR(128) NOT NULL,
    decision VARCHAR(16) NOT NULL,
    rationale TEXT NOT NULL,
    revision_hash CHAR(64) NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_criteria_decision_one_per_revision UNIQUE (workspace_id, investigation_id, revision_id),
    CONSTRAINT fk_iis_criteria_decision_revision
        FOREIGN KEY (workspace_id, investigation_id, revision_id)
        REFERENCES public.ttl_iis_question_criteria_revisions_v2(workspace_id, investigation_id, revision_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_criteria_decision_value CHECK (decision IN ('APPROVE','REJECT')),
    CONSTRAINT ck_iis_criteria_decision_hash CHECK (revision_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_criteria_decision_rationale CHECK (length(btrim(rationale)) BETWEEN 16 AND 5000)
);
CREATE INDEX ix_iis_criteria_decisions_case_time
    ON public.ttl_iis_question_criteria_decisions_v2(workspace_id, investigation_id, decided_at DESC);

-- INSERT-time controls: the application service owns authorization and case-role
-- checks; these database guards independently enforce lifecycle sequencing, exact
-- revision-hash binding, actor separation, rationale quality and database timestamps.
CREATE FUNCTION public.ttl_iis_guard_assessment_criteria_ledger_insert_v2()
RETURNS TRIGGER AS $$
DECLARE
    revision_state RECORD;
    review_state RECORD;
BEGIN
    IF TG_TABLE_NAME='ttl_iis_question_criteria_revisions_v2' THEN
        IF NEW.status IS DISTINCT FROM 'DRAFT'
           OR NEW.submitted_by_user_id IS NOT NULL
           OR NEW.submitted_at IS NOT NULL
           OR btrim(COALESCE(NEW.created_by_user_id, '')) = '' THEN
            RAISE EXCEPTION 'New IIS assessment-criteria revisions must begin as an attributable DRAFT with no submission provenance';
        END IF;
        NEW.created_at := NOW();
        NEW.updated_at := NEW.created_at;
        RETURN NEW;
    ELSIF TG_TABLE_NAME='ttl_iis_question_criteria_reviews_v2' THEN
        SELECT status, revision_hash, created_by_user_id, submitted_by_user_id
          INTO revision_state
        FROM public.ttl_iis_question_criteria_revisions_v2
        WHERE workspace_id=NEW.workspace_id
          AND investigation_id=NEW.investigation_id
          AND revision_id=NEW.revision_id
        FOR KEY SHARE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'IIS criteria review must reference an existing revision';
        END IF;
        IF revision_state.status IS DISTINCT FROM 'SUBMITTED'
           OR revision_state.revision_hash IS DISTINCT FROM NEW.revision_hash THEN
            RAISE EXCEPTION 'IIS criteria review must reference the exact hash of an existing SUBMITTED revision';
        END IF;
        IF NEW.reviewer_user_id IS NOT DISTINCT FROM revision_state.created_by_user_id
           OR NEW.reviewer_user_id IS NOT DISTINCT FROM revision_state.submitted_by_user_id THEN
            RAISE EXCEPTION 'IIS criteria review must be performed by an actor independent of the author and submitter';
        END IF;
        IF length(btrim(COALESCE(NEW.rationale, ''))) NOT BETWEEN 16 AND 5000 THEN
            RAISE EXCEPTION 'IIS criteria review rationale must contain 16 to 5000 non-whitespace characters';
        END IF;
        NEW.reviewed_at := NOW();
        RETURN NEW;
    ELSIF TG_TABLE_NAME='ttl_iis_question_criteria_decisions_v2' THEN
        SELECT status, revision_hash, created_by_user_id, submitted_by_user_id
          INTO revision_state
        FROM public.ttl_iis_question_criteria_revisions_v2
        WHERE workspace_id=NEW.workspace_id
          AND investigation_id=NEW.investigation_id
          AND revision_id=NEW.revision_id
        FOR KEY SHARE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'IIS criteria decision must reference an existing revision';
        END IF;
        IF revision_state.status IS DISTINCT FROM 'REVIEWED'
           OR revision_state.revision_hash IS DISTINCT FROM NEW.revision_hash THEN
            RAISE EXCEPTION 'IIS criteria decision must reference the exact hash of an existing REVIEWED revision';
        END IF;

        SELECT reviewer_user_id, review_decision, revision_hash
          INTO review_state
        FROM public.ttl_iis_question_criteria_reviews_v2
        WHERE workspace_id=NEW.workspace_id
          AND investigation_id=NEW.investigation_id
          AND revision_id=NEW.revision_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'IIS criteria decision requires an existing review ledger entry';
        END IF;
        IF review_state.review_decision IS DISTINCT FROM 'RECOMMEND'
           OR review_state.revision_hash IS DISTINCT FROM NEW.revision_hash THEN
            RAISE EXCEPTION 'IIS criteria decision requires a matching independent RECOMMEND review for the exact revision hash';
        END IF;
        IF NEW.approver_user_id IS NOT DISTINCT FROM revision_state.created_by_user_id
           OR NEW.approver_user_id IS NOT DISTINCT FROM revision_state.submitted_by_user_id
           OR NEW.approver_user_id IS NOT DISTINCT FROM review_state.reviewer_user_id THEN
            RAISE EXCEPTION 'IIS criteria approver must be independent of the author, submitter and reviewer';
        END IF;
        IF length(btrim(COALESCE(NEW.rationale, ''))) NOT BETWEEN 16 AND 5000 THEN
            RAISE EXCEPTION 'IIS criteria decision rationale must contain 16 to 5000 non-whitespace characters';
        END IF;
        NEW.decided_at := NOW();
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'Unexpected IIS assessment-criteria insert-guard target: %', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis_assessment_criteria_revision_insert_guard
    BEFORE INSERT ON public.ttl_iis_question_criteria_revisions_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_iis_guard_assessment_criteria_ledger_insert_v2();
CREATE TRIGGER trg_iis_assessment_criteria_review_insert_guard
    BEFORE INSERT ON public.ttl_iis_question_criteria_reviews_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_iis_guard_assessment_criteria_ledger_insert_v2();
CREATE TRIGGER trg_iis_assessment_criteria_decision_insert_guard
    BEFORE INSERT ON public.ttl_iis_question_criteria_decisions_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_iis_guard_assessment_criteria_ledger_insert_v2();

-- Payload/provenance is immutable. Only explicitly governed lifecycle transitions are mutable.
CREATE FUNCTION public.ttl_iis_guard_assessment_criteria_revision_v2()
RETURNS TRIGGER AS $$
DECLARE
    allowed_transition BOOLEAN := FALSE;
    linked_review RECORD;
    linked_decision RECORD;
BEGIN
    IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'IIS assessment-criteria revisions are immutable and cannot be deleted';
    END IF;

    IF NEW.revision_id IS DISTINCT FROM OLD.revision_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.question_id IS DISTINCT FROM OLD.question_id
       OR NEW.scope_version_id IS DISTINCT FROM OLD.scope_version_id
       OR NEW.scope_hash IS DISTINCT FROM OLD.scope_hash
       OR NEW.question_record_hash IS DISTINCT FROM OLD.question_record_hash
       OR NEW.mandate_id IS DISTINCT FROM OLD.mandate_id
       OR NEW.mandate_version IS DISTINCT FROM OLD.mandate_version
       OR NEW.workplan_id IS DISTINCT FROM OLD.workplan_id
       OR NEW.workplan_version_number IS DISTINCT FROM OLD.workplan_version_number
       OR NEW.workplan_hash IS DISTINCT FROM OLD.workplan_hash
       OR NEW.version_number IS DISTINCT FROM OLD.version_number
       OR NEW.supersedes_revision_id IS DISTINCT FROM OLD.supersedes_revision_id
       OR NEW.criteria_payload_json IS DISTINCT FROM OLD.criteria_payload_json
       OR NEW.revision_hash IS DISTINCT FROM OLD.revision_hash
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'IIS assessment-criteria content and provenance are immutable; create a new revision';
    END IF;

    IF NEW.status IS DISTINCT FROM OLD.status THEN
        allowed_transition :=
            (OLD.status='DRAFT' AND NEW.status IN ('SUBMITTED','SUPERSEDED')) OR
            (OLD.status='SUBMITTED' AND NEW.status IN ('REVIEWED','RETURNED','SUPERSEDED')) OR
            (OLD.status='REVIEWED' AND NEW.status IN ('APPROVED','REJECTED','SUPERSEDED')) OR
            (OLD.status='APPROVED' AND NEW.status='SUPERSEDED');
        IF NOT allowed_transition THEN
            RAISE EXCEPTION 'Invalid IIS assessment-criteria lifecycle transition: % -> %', OLD.status, NEW.status;
        END IF;

        IF OLD.status='DRAFT' AND NEW.status='SUBMITTED'
           AND NEW.submitted_by_user_id IS DISTINCT FROM OLD.created_by_user_id THEN
            RAISE EXCEPTION 'Only the criteria revision author may submit the revision';
        ELSIF OLD.status='SUBMITTED' AND NEW.status IN ('REVIEWED','RETURNED') THEN
            SELECT review_decision, reviewer_user_id, revision_hash
              INTO linked_review
            FROM public.ttl_iis_question_criteria_reviews_v2
            WHERE workspace_id=NEW.workspace_id
              AND investigation_id=NEW.investigation_id
              AND revision_id=NEW.revision_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'IIS criteria lifecycle transition requires an independent review ledger entry';
            END IF;
            IF linked_review.revision_hash IS DISTINCT FROM NEW.revision_hash
               OR (NEW.status='REVIEWED' AND linked_review.review_decision IS DISTINCT FROM 'RECOMMEND')
               OR (NEW.status='RETURNED' AND linked_review.review_decision IS DISTINCT FROM 'RETURN') THEN
                RAISE EXCEPTION 'IIS criteria lifecycle transition requires a matching independent review ledger entry';
            END IF;
        ELSIF OLD.status='REVIEWED' AND NEW.status IN ('APPROVED','REJECTED') THEN
            SELECT decision, revision_hash
              INTO linked_decision
            FROM public.ttl_iis_question_criteria_decisions_v2
            WHERE workspace_id=NEW.workspace_id
              AND investigation_id=NEW.investigation_id
              AND revision_id=NEW.revision_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'IIS criteria lifecycle transition requires a final decision ledger entry';
            END IF;
            IF linked_decision.revision_hash IS DISTINCT FROM NEW.revision_hash
               OR (NEW.status='APPROVED' AND linked_decision.decision IS DISTINCT FROM 'APPROVE')
               OR (NEW.status='REJECTED' AND linked_decision.decision IS DISTINCT FROM 'REJECT') THEN
                RAISE EXCEPTION 'IIS criteria lifecycle transition requires a matching final decision ledger entry';
            END IF;
        END IF;
    END IF;

    IF (NEW.submitted_by_user_id IS DISTINCT FROM OLD.submitted_by_user_id
        OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at)
       AND NOT (OLD.status='DRAFT' AND NEW.status='SUBMITTED'
                AND OLD.submitted_by_user_id IS NULL AND OLD.submitted_at IS NULL
                AND NEW.submitted_by_user_id IS NOT NULL AND NEW.submitted_at IS NOT NULL) THEN
        RAISE EXCEPTION 'IIS assessment-criteria submission provenance is write-once';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis_assessment_criteria_revision_immutable
    BEFORE UPDATE OR DELETE ON public.ttl_iis_question_criteria_revisions_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_iis_guard_assessment_criteria_revision_v2();

CREATE FUNCTION public.ttl_iis_reject_assessment_criteria_ledger_mutation_v2()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS assessment-criteria review and decision history is append-only';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_iis_assessment_criteria_review_append_only
    BEFORE UPDATE OR DELETE ON public.ttl_iis_question_criteria_reviews_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_iis_reject_assessment_criteria_ledger_mutation_v2();
CREATE TRIGGER trg_iis_assessment_criteria_decision_append_only
    BEFORE UPDATE OR DELETE ON public.ttl_iis_question_criteria_decisions_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_iis_reject_assessment_criteria_ledger_mutation_v2();

-- Preserve the existing IIS workspace isolation policy set. The new tables expose
-- the same workspace_id/investigation_id security keys as the source workplan table.
DO $$
DECLARE
    source_table CONSTANT TEXT := 'ttl_iis_workplans_v2';
    target_table TEXT;
    source_policy RECORD;
    roles_sql TEXT;
    using_sql TEXT;
    check_sql TEXT;
    target_policy_name TEXT;
    target_short_name TEXT;
BEGIN
    FOREACH target_table IN ARRAY ARRAY[
        'ttl_iis_question_criteria_revisions_v2',
        'ttl_iis_question_criteria_reviews_v2',
        'ttl_iis_question_criteria_decisions_v2'
    ] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', target_table);
        IF (SELECT c.relforcerowsecurity FROM pg_class c WHERE c.oid=to_regclass('public.' || source_table)) THEN
            EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', target_table);
        END IF;

        FOR source_policy IN
            SELECT policyname, permissive, roles, cmd, qual, with_check
            FROM pg_policies
            WHERE schemaname='public' AND tablename=source_table
            ORDER BY policyname
        LOOP
            SELECT string_agg(
                       CASE WHEN lower(role_name::TEXT)='public'
                            THEN 'PUBLIC'
                            ELSE quote_ident(role_name::TEXT)
                       END,
                       ', ' ORDER BY role_name::TEXT
                   )
              INTO roles_sql
            FROM unnest(source_policy.roles) AS r(role_name);
            using_sql := CASE WHEN source_policy.qual IS NOT NULL
                              THEN format(' USING (%s)', source_policy.qual) ELSE '' END;
            check_sql := CASE WHEN source_policy.with_check IS NOT NULL
                              THEN format(' WITH CHECK (%s)', source_policy.with_check) ELSE '' END;
            target_short_name := CASE target_table
                WHEN 'ttl_iis_question_criteria_revisions_v2' THEN 'revision'
                WHEN 'ttl_iis_question_criteria_reviews_v2' THEN 'review'
                ELSE 'decision'
            END;
            target_policy_name := 'iis_acr_' || target_short_name || '_' || substr(md5(source_policy.policyname), 1, 16);
            EXECUTE format('CREATE POLICY %I ON public.%I AS %s FOR %s TO %s%s%s',
                target_policy_name, target_table, source_policy.permissive,
                source_policy.cmd, roles_sql, using_sql, check_sql);
        END LOOP;
    END LOOP;
END $$;

-- Explicit least-privilege access for the application runtime.
-- The column-scoped workplan UPDATE grant makes the existing workspace-scoped
-- UPDATE policy effective for SELECT ... FOR UPDATE and the existing lifecycle
-- transitions only. Approved plan payload and integrity/hash columns are excluded.
-- This grant changes privileges only; it does not update or rewrite workplan rows.
GRANT UPDATE (
    status, submitted_by_user_id, submitted_at, updated_at,
    reviewed_by_user_id, reviewed_at, review_rationale,
    decided_by_user_id, decided_at, decision_rationale
) ON TABLE public.ttl_iis_workplans_v2 TO ttl_app_runtime;

-- Revisions support draft creation, reads, and governed status/submission updates.
-- Only lifecycle metadata columns can be updated; payload and provenance hashes remain immutable.
GRANT SELECT, INSERT ON TABLE public.ttl_iis_question_criteria_revisions_v2 TO ttl_app_runtime;
GRANT UPDATE (status, submitted_by_user_id, submitted_at, updated_at)
    ON TABLE public.ttl_iis_question_criteria_revisions_v2 TO ttl_app_runtime;

-- Review and decision ledgers are append-only; runtime can read and append only.
GRANT SELECT, INSERT
    ON TABLE public.ttl_iis_question_criteria_reviews_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT
    ON TABLE public.ttl_iis_question_criteria_decisions_v2 TO ttl_app_runtime;

-- Validate the exact effective privilege boundary before committing any DDL.
-- If a default, PUBLIC, inherited or role-membership grant makes access broader
-- than intended, the exception rolls back the entire additive migration.
DO $$
BEGIN
    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'INSERT')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'UPDATE') THEN
        RAISE EXCEPTION 'Runtime workplan SELECT/INSERT or column-scoped UPDATE privilege boundary is not as expected';
    END IF;

    IF NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'status', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'submitted_by_user_id', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'submitted_at', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'updated_at', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'reviewed_by_user_id', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'reviewed_at', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'review_rationale', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'decided_by_user_id', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'decided_at', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'decision_rationale', 'UPDATE') THEN
        RAISE EXCEPTION 'One or more required workplan lifecycle UPDATE columns are not granted';
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns c
        WHERE c.table_schema='public' AND c.table_name='ttl_iis_workplans_v2'
          AND c.column_name <> ALL(ARRAY[
              'status','submitted_by_user_id','submitted_at','updated_at',
              'reviewed_by_user_id','reviewed_at','review_rationale',
              'decided_by_user_id','decided_at','decision_rationale'
          ])
          AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', c.column_name, 'UPDATE')
    ) THEN
        RAISE EXCEPTION 'Runtime received UPDATE on an out-of-scope workplan column; rolling back';
    END IF;

    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'INSERT')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'DELETE') THEN
        RAISE EXCEPTION 'Criteria revision table-level privilege boundary is not as expected';
    END IF;
    IF NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'status', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'submitted_by_user_id', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'submitted_at', 'UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'updated_at', 'UPDATE') THEN
        RAISE EXCEPTION 'Criteria revision lifecycle UPDATE columns are not fully granted';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns c
        WHERE c.table_schema='public' AND c.table_name='ttl_iis_question_criteria_revisions_v2'
          AND c.column_name <> ALL(ARRAY['status','submitted_by_user_id','submitted_at','updated_at'])
          AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', c.column_name, 'UPDATE')
    ) THEN
        RAISE EXCEPTION 'Runtime received UPDATE on an immutable criteria revision column; rolling back';
    END IF;

    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'INSERT')
       OR has_any_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'DELETE') THEN
        RAISE EXCEPTION 'Criteria review ledger must remain SELECT/INSERT only; rolling back';
    END IF;

    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'INSERT')
       OR has_any_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'DELETE') THEN
        RAISE EXCEPTION 'Criteria decision ledger must remain SELECT/INSERT only; rolling back';
    END IF;
END $$;

COMMIT;
