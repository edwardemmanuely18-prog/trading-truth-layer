-- DG-05 additive schema. Does not modify DG-03 draft versions or enable disposition.
-- Execute only on the approved Data Governance acceptance branch after preflight.

BEGIN;

CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_dg_retention_policy_record_scope_v2
    ON public.ttl_dg_retention_policies_v2 (workspace_id, policy_id, record_type_code);

CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_dg_retention_version_identity_v2
    ON public.ttl_dg_retention_policy_versions_v2
       (workspace_id, policy_id, version_number, policy_version_id);

CREATE TABLE IF NOT EXISTS public.ttl_dg_retention_policy_submissions_v2 (
    submission_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    policy_id uuid NOT NULL,
    policy_version_id uuid NOT NULL,
    version_number integer NOT NULL,
    policy_author_user_id integer NOT NULL,
    submitted_by_user_id integer NOT NULL,
    submission_reason varchar(500) NOT NULL,
    submission_sha256 char(64) NOT NULL,
    submitted_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ttl_dg_retention_submission_policy_v2
        FOREIGN KEY (workspace_id, policy_id)
        REFERENCES public.ttl_dg_retention_policies_v2(workspace_id, policy_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_retention_submission_version_v2
        FOREIGN KEY (workspace_id, policy_id, version_number, policy_version_id)
        REFERENCES public.ttl_dg_retention_policy_versions_v2(workspace_id, policy_id, version_number, policy_version_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_retention_submission_author_v2
        FOREIGN KEY (policy_author_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_retention_submission_actor_v2
        FOREIGN KEY (submitted_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_dg_retention_submission_policy_version_v2
        UNIQUE (workspace_id, policy_id, policy_version_id),
    CONSTRAINT uq_ttl_dg_retention_submission_ref_v2
        UNIQUE (workspace_id, policy_id, submission_id),
    CONSTRAINT uq_ttl_dg_retention_submission_actor_ref_v2
        UNIQUE (workspace_id, policy_id, submission_id, policy_author_user_id, submitted_by_user_id),
    CONSTRAINT uq_ttl_dg_retention_submission_activation_ref_v2
        UNIQUE (workspace_id, policy_id, submission_id, policy_version_id, version_number, policy_author_user_id, submitted_by_user_id),
    CONSTRAINT ck_ttl_dg_retention_submission_reason_v2
        CHECK (char_length(btrim(submission_reason)) >= 5),
    CONSTRAINT ck_ttl_dg_retention_submission_hash_v2
        CHECK (submission_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_dg_retention_submission_actor_independent_v2
        CHECK (submitted_by_user_id <> policy_author_user_id)
);

CREATE TABLE IF NOT EXISTS public.ttl_dg_retention_policy_decisions_v2 (
    decision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    policy_id uuid NOT NULL,
    submission_id uuid NOT NULL,
    policy_author_user_id integer NOT NULL,
    submitted_by_user_id integer NOT NULL,
    decided_by_user_id integer NOT NULL,
    decision_code varchar(24) NOT NULL,
    decision_reason varchar(1000) NOT NULL,
    decided_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ttl_dg_retention_decision_submission_actor_v2
        FOREIGN KEY (workspace_id, policy_id, submission_id, policy_author_user_id, submitted_by_user_id)
        REFERENCES public.ttl_dg_retention_policy_submissions_v2
            (workspace_id, policy_id, submission_id, policy_author_user_id, submitted_by_user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_retention_decision_actor_v2
        FOREIGN KEY (decided_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_dg_retention_decision_submission_v2
        UNIQUE (workspace_id, submission_id),
    CONSTRAINT uq_ttl_dg_retention_decision_activation_ref_v2
        UNIQUE (workspace_id, policy_id, submission_id, decision_id, decision_code, decided_by_user_id),
    CONSTRAINT ck_ttl_dg_retention_decision_code_v2
        CHECK (decision_code IN ('APPROVED','REJECTED','CHANGES_REQUESTED')),
    CONSTRAINT ck_ttl_dg_retention_decision_reason_v2
        CHECK (char_length(btrim(decision_reason)) >= 5),
    CONSTRAINT ck_ttl_dg_retention_independent_decision_v2
        CHECK (decided_by_user_id <> policy_author_user_id AND decided_by_user_id <> submitted_by_user_id)
);

CREATE TABLE IF NOT EXISTS public.ttl_dg_retention_policy_activation_events_v2 (
    activation_event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    policy_id uuid NOT NULL,
    record_type_code varchar(64) NOT NULL,
    submission_id uuid NOT NULL,
    decision_id uuid NOT NULL,
    decision_code varchar(24) NOT NULL DEFAULT 'APPROVED',
    policy_version_id uuid NOT NULL,
    version_number integer NOT NULL,
    policy_author_user_id integer NOT NULL,
    submitted_by_user_id integer NOT NULL,
    decided_by_user_id integer NOT NULL,
    activated_by_user_id integer NOT NULL,
    supersedes_policy_id uuid NULL,
    supersedes_activation_event_id uuid NULL,
    activation_reason varchar(500) NOT NULL,
    activated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ttl_dg_retention_activation_policy_record_type_v2
        FOREIGN KEY (workspace_id, policy_id, record_type_code)
        REFERENCES public.ttl_dg_retention_policies_v2(workspace_id, policy_id, record_type_code) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_retention_activation_submission_v2
        FOREIGN KEY (workspace_id, policy_id, submission_id, policy_version_id, version_number, policy_author_user_id, submitted_by_user_id)
        REFERENCES public.ttl_dg_retention_policy_submissions_v2
            (workspace_id, policy_id, submission_id, policy_version_id, version_number, policy_author_user_id, submitted_by_user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_retention_activation_approval_v2
        FOREIGN KEY (workspace_id, policy_id, submission_id, decision_id, decision_code, decided_by_user_id)
        REFERENCES public.ttl_dg_retention_policy_decisions_v2
            (workspace_id, policy_id, submission_id, decision_id, decision_code, decided_by_user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_retention_activation_actor_v2
        FOREIGN KEY (activated_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_retention_activation_supersedes_v2
        FOREIGN KEY (workspace_id, supersedes_policy_id, supersedes_activation_event_id)
        REFERENCES public.ttl_dg_retention_policy_activation_events_v2
            (workspace_id, policy_id, activation_event_id) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_dg_retention_activation_policy_version_v2
        UNIQUE (workspace_id, policy_id, policy_version_id),
    CONSTRAINT uq_ttl_dg_retention_activation_event_ref_v2
        UNIQUE (workspace_id, policy_id, activation_event_id),
    CONSTRAINT uq_ttl_dg_retention_activation_current_ref_v2
        UNIQUE (workspace_id, record_type_code, policy_id, activation_event_id, policy_version_id, version_number, activated_by_user_id),
    CONSTRAINT ck_ttl_dg_retention_activation_approved_v2
        CHECK (decision_code = 'APPROVED'),
    CONSTRAINT ck_ttl_dg_retention_activation_reason_v2
        CHECK (char_length(btrim(activation_reason)) >= 5),
    CONSTRAINT ck_ttl_dg_retention_activation_independent_v2
        CHECK (activated_by_user_id <> policy_author_user_id AND activated_by_user_id <> submitted_by_user_id),
    CONSTRAINT ck_ttl_dg_retention_activation_actor_separation_v3
        CHECK (
            policy_author_user_id <> submitted_by_user_id
            AND activated_by_user_id <> policy_author_user_id
            AND activated_by_user_id <> submitted_by_user_id
            AND activated_by_user_id <> decided_by_user_id
        ),
    CONSTRAINT ck_ttl_dg_retention_supersedes_pair_v2
        CHECK ((supersedes_policy_id IS NULL) = (supersedes_activation_event_id IS NULL))
);

-- Additive actor-separation guards also cover installations where the DG-05
-- lifecycle tables were created by an earlier package version. Existing rows
-- are validated; any violation aborts this transaction without rewriting data.
DO $dg05_actor_separation_constraints$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_dg_retention_policy_submissions_v2'::regclass
          AND conname='ck_ttl_dg_retention_submission_actor_independent_v2'
    ) THEN
        ALTER TABLE public.ttl_dg_retention_policy_submissions_v2
            ADD CONSTRAINT ck_ttl_dg_retention_submission_actor_independent_v2
            CHECK (submitted_by_user_id <> policy_author_user_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_dg_retention_policy_activation_events_v2'::regclass
          AND conname='ck_ttl_dg_retention_activation_actor_separation_v3'
    ) THEN
        ALTER TABLE public.ttl_dg_retention_policy_activation_events_v2
            ADD CONSTRAINT ck_ttl_dg_retention_activation_actor_separation_v3
            CHECK (
                policy_author_user_id <> submitted_by_user_id
                AND activated_by_user_id <> policy_author_user_id
                AND activated_by_user_id <> submitted_by_user_id
                AND activated_by_user_id <> decided_by_user_id
            );
    END IF;
END
$dg05_actor_separation_constraints$;

CREATE TABLE IF NOT EXISTS public.ttl_dg_retention_policy_current_v2 (
    workspace_id integer NOT NULL,
    record_type_code varchar(64) NOT NULL,
    policy_id uuid NOT NULL,
    activation_event_id uuid NOT NULL,
    policy_version_id uuid NOT NULL,
    version_number integer NOT NULL,
    activated_by_user_id integer NOT NULL,
    activated_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_dg_retention_policy_current_v2 PRIMARY KEY (workspace_id, record_type_code),
    CONSTRAINT uq_ttl_dg_retention_policy_current_policy_v2 UNIQUE (workspace_id, policy_id),
    CONSTRAINT fk_ttl_dg_retention_policy_current_activation_v2
        FOREIGN KEY (workspace_id, record_type_code, policy_id, activation_event_id, policy_version_id, version_number, activated_by_user_id)
        REFERENCES public.ttl_dg_retention_policy_activation_events_v2
            (workspace_id, record_type_code, policy_id, activation_event_id, policy_version_id, version_number, activated_by_user_id) ON DELETE RESTRICT
);

-- Activation events must supersede the current record-family activation and be effective now.
CREATE OR REPLACE FUNCTION public.ttl_dg_validate_retention_activation_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_effective_from timestamptz;
    v_current_policy_id uuid;
    v_current_activation_event_id uuid;
    v_latest_version integer;
    v_lock_key text;
BEGIN
    v_lock_key := format('ttl-dg05-retention:%s:%s', NEW.workspace_id, NEW.record_type_code);
    PERFORM pg_advisory_xact_lock(hashtextextended(v_lock_key, 0));

    SELECT effective_from INTO v_effective_from
    FROM public.ttl_dg_retention_policy_versions_v2
    WHERE workspace_id=NEW.workspace_id AND policy_id=NEW.policy_id
      AND policy_version_id=NEW.policy_version_id AND version_number=NEW.version_number;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'DG-05 activation must reference an existing immutable policy version.';
    END IF;

    SELECT max(version_number) INTO v_latest_version
    FROM public.ttl_dg_retention_policy_versions_v2
    WHERE workspace_id=NEW.workspace_id AND policy_id=NEW.policy_id;
    IF NEW.version_number IS DISTINCT FROM v_latest_version THEN
        RAISE EXCEPTION 'DG-05 only the latest policy version can be activated.';
    END IF;

    IF v_effective_from IS NOT NULL AND v_effective_from > statement_timestamp() THEN
        RAISE EXCEPTION 'DG-05 cannot activate a policy before its effective-from instant.';
    END IF;

    SELECT policy_id, activation_event_id
      INTO v_current_policy_id, v_current_activation_event_id
    FROM public.ttl_dg_retention_policy_current_v2
    WHERE workspace_id=NEW.workspace_id AND record_type_code=NEW.record_type_code
    FOR UPDATE;

    IF FOUND THEN
        IF NEW.supersedes_policy_id IS DISTINCT FROM v_current_policy_id
           OR NEW.supersedes_activation_event_id IS DISTINCT FROM v_current_activation_event_id THEN
            RAISE EXCEPTION 'DG-05 activation must supersede the current record-family activation.';
        END IF;
    ELSIF NEW.supersedes_policy_id IS NOT NULL OR NEW.supersedes_activation_event_id IS NOT NULL THEN
        RAISE EXCEPTION 'DG-05 first activation cannot declare a superseded activation.';
    END IF;

    IF NEW.activated_by_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id', true), '')::integer THEN
        RAISE EXCEPTION 'DG-05 activation actor must match the authenticated workspace RLS context.';
    END IF;
    RETURN NEW;
END;
$$;

-- The mutable current projection may only move to an activation event that explicitly supersedes its prior row.
CREATE OR REPLACE FUNCTION public.ttl_dg_guard_retention_current_projection_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_event record;
    v_current record;
BEGIN
    SELECT workspace_id, record_type_code, policy_id, activation_event_id,
           policy_version_id, version_number, activated_by_user_id,
           supersedes_policy_id, supersedes_activation_event_id, activated_at
      INTO v_event
    FROM public.ttl_dg_retention_policy_activation_events_v2
    WHERE workspace_id=NEW.workspace_id
      AND record_type_code=NEW.record_type_code
      AND policy_id=NEW.policy_id
      AND activation_event_id=NEW.activation_event_id
      AND policy_version_id=NEW.policy_version_id
      AND version_number=NEW.version_number
      AND activated_by_user_id=NEW.activated_by_user_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'DG-05 current projection must reference an exact activation event.';
    END IF;
    IF NEW.activated_at IS DISTINCT FROM v_event.activated_at THEN
        RAISE EXCEPTION 'DG-05 current projection timestamp must match its activation event.';
    END IF;
    IF NEW.activated_by_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id', true), '')::integer THEN
        RAISE EXCEPTION 'DG-05 current projection actor must match the authenticated workspace RLS context.';
    END IF;

    IF TG_OP='INSERT' THEN
        SELECT policy_id, activation_event_id INTO v_current
        FROM public.ttl_dg_retention_policy_current_v2
        WHERE workspace_id=NEW.workspace_id AND record_type_code=NEW.record_type_code;
        IF FOUND THEN
            IF v_event.supersedes_policy_id IS DISTINCT FROM v_current.policy_id
               OR v_event.supersedes_activation_event_id IS DISTINCT FROM v_current.activation_event_id THEN
                RAISE EXCEPTION 'DG-05 replacement activation must supersede the existing current projection.';
            END IF;
        ELSIF v_event.supersedes_policy_id IS NOT NULL OR v_event.supersedes_activation_event_id IS NOT NULL THEN
            RAISE EXCEPTION 'DG-05 first current projection cannot supersede another activation.';
        END IF;
    ELSE
        IF v_event.supersedes_policy_id IS DISTINCT FROM OLD.policy_id
           OR v_event.supersedes_activation_event_id IS DISTINCT FROM OLD.activation_event_id
           OR NEW.activated_at <= OLD.activated_at THEN
            RAISE EXCEPTION 'DG-05 current projection must advance through a later activation that supersedes its prior event.';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

-- Append-only lifecycle ledgers are protected by both column grants and mutation-blocking triggers.
CREATE OR REPLACE FUNCTION public.ttl_dg_reject_retention_ledger_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'DG-05 retention lifecycle ledger rows are immutable; append a new governance event instead.';
END;
$$;

DROP TRIGGER IF EXISTS trg_ttl_dg_retention_activation_validate_v2 ON public.ttl_dg_retention_policy_activation_events_v2;
CREATE TRIGGER trg_ttl_dg_retention_activation_validate_v2
    BEFORE INSERT ON public.ttl_dg_retention_policy_activation_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_validate_retention_activation_v2();
DROP TRIGGER IF EXISTS trg_ttl_dg_retention_current_projection_guard_v2 ON public.ttl_dg_retention_policy_current_v2;
CREATE TRIGGER trg_ttl_dg_retention_current_projection_guard_v2
    BEFORE INSERT OR UPDATE ON public.ttl_dg_retention_policy_current_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_retention_current_projection_v2();

DROP TRIGGER IF EXISTS trg_ttl_dg_retention_submission_immutable_v2 ON public.ttl_dg_retention_policy_submissions_v2;
CREATE TRIGGER trg_ttl_dg_retention_submission_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_dg_retention_policy_submissions_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_reject_retention_ledger_mutation_v2();
DROP TRIGGER IF EXISTS trg_ttl_dg_retention_submission_no_truncate_v2 ON public.ttl_dg_retention_policy_submissions_v2;
CREATE TRIGGER trg_ttl_dg_retention_submission_no_truncate_v2
    BEFORE TRUNCATE ON public.ttl_dg_retention_policy_submissions_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_dg_reject_retention_ledger_mutation_v2();

DROP TRIGGER IF EXISTS trg_ttl_dg_retention_decision_immutable_v2 ON public.ttl_dg_retention_policy_decisions_v2;
CREATE TRIGGER trg_ttl_dg_retention_decision_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_dg_retention_policy_decisions_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_reject_retention_ledger_mutation_v2();
DROP TRIGGER IF EXISTS trg_ttl_dg_retention_decision_no_truncate_v2 ON public.ttl_dg_retention_policy_decisions_v2;
CREATE TRIGGER trg_ttl_dg_retention_decision_no_truncate_v2
    BEFORE TRUNCATE ON public.ttl_dg_retention_policy_decisions_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_dg_reject_retention_ledger_mutation_v2();

DROP TRIGGER IF EXISTS trg_ttl_dg_retention_activation_immutable_v2 ON public.ttl_dg_retention_policy_activation_events_v2;
CREATE TRIGGER trg_ttl_dg_retention_activation_immutable_v2
    BEFORE UPDATE OR DELETE ON public.ttl_dg_retention_policy_activation_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_reject_retention_ledger_mutation_v2();
DROP TRIGGER IF EXISTS trg_ttl_dg_retention_activation_no_truncate_v2 ON public.ttl_dg_retention_policy_activation_events_v2;
CREATE TRIGGER trg_ttl_dg_retention_activation_no_truncate_v2
    BEFORE TRUNCATE ON public.ttl_dg_retention_policy_activation_events_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_dg_reject_retention_ledger_mutation_v2();

REVOKE ALL ON FUNCTION public.ttl_dg_validate_retention_activation_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_retention_current_projection_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_reject_retention_ledger_mutation_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_dg_validate_retention_activation_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_retention_current_projection_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_reject_retention_ledger_mutation_v2() TO ttl_app_runtime;

ALTER TABLE public.ttl_dg_retention_policy_submissions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_retention_policy_decisions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_retention_policy_activation_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_retention_policy_current_v2 ENABLE ROW LEVEL SECURITY;

DO $dg05_policies$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_dg_retention_policy_submissions_v2' AND policyname='ttl_dg_retention_submission_workspace_select_v2') THEN
        CREATE POLICY ttl_dg_retention_submission_workspace_select_v2
            ON public.ttl_dg_retention_policy_submissions_v2 FOR SELECT TO ttl_app_runtime
            USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_dg_retention_policy_submissions_v2' AND policyname='ttl_dg_retention_submission_workspace_insert_v2') THEN
        CREATE POLICY ttl_dg_retention_submission_workspace_insert_v2
            ON public.ttl_dg_retention_policy_submissions_v2 FOR INSERT TO ttl_app_runtime
            WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
                AND submitted_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_dg_retention_policy_decisions_v2' AND policyname='ttl_dg_retention_decision_workspace_select_v2') THEN
        CREATE POLICY ttl_dg_retention_decision_workspace_select_v2
            ON public.ttl_dg_retention_policy_decisions_v2 FOR SELECT TO ttl_app_runtime
            USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_dg_retention_policy_decisions_v2' AND policyname='ttl_dg_retention_decision_workspace_insert_v2') THEN
        CREATE POLICY ttl_dg_retention_decision_workspace_insert_v2
            ON public.ttl_dg_retention_policy_decisions_v2 FOR INSERT TO ttl_app_runtime
            WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
                AND decided_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_dg_retention_policy_activation_events_v2' AND policyname='ttl_dg_retention_activation_workspace_select_v2') THEN
        CREATE POLICY ttl_dg_retention_activation_workspace_select_v2
            ON public.ttl_dg_retention_policy_activation_events_v2 FOR SELECT TO ttl_app_runtime
            USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_dg_retention_policy_activation_events_v2' AND policyname='ttl_dg_retention_activation_workspace_insert_v2') THEN
        CREATE POLICY ttl_dg_retention_activation_workspace_insert_v2
            ON public.ttl_dg_retention_policy_activation_events_v2 FOR INSERT TO ttl_app_runtime
            WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
                AND activated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_dg_retention_policy_current_v2' AND policyname='ttl_dg_retention_current_workspace_select_v2') THEN
        CREATE POLICY ttl_dg_retention_current_workspace_select_v2
            ON public.ttl_dg_retention_policy_current_v2 FOR SELECT TO ttl_app_runtime
            USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_dg_retention_policy_current_v2' AND policyname='ttl_dg_retention_current_workspace_insert_v2') THEN
        CREATE POLICY ttl_dg_retention_current_workspace_insert_v2
            ON public.ttl_dg_retention_policy_current_v2 FOR INSERT TO ttl_app_runtime
            WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
                AND activated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_dg_retention_policy_current_v2' AND policyname='ttl_dg_retention_current_workspace_update_v2') THEN
        CREATE POLICY ttl_dg_retention_current_workspace_update_v2
            ON public.ttl_dg_retention_policy_current_v2 FOR UPDATE TO ttl_app_runtime
            USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
            WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
                AND activated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer);
    END IF;
END
$dg05_policies$;

REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_retention_policy_submissions_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_retention_policy_decisions_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_retention_policy_activation_events_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_retention_policy_current_v2 FROM PUBLIC, ttl_app_runtime;

GRANT SELECT ON TABLE public.ttl_dg_retention_policy_submissions_v2 TO ttl_app_runtime;
GRANT INSERT (workspace_id, policy_id, policy_version_id, version_number, policy_author_user_id, submitted_by_user_id, submission_reason, submission_sha256)
    ON TABLE public.ttl_dg_retention_policy_submissions_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_dg_retention_policy_decisions_v2 TO ttl_app_runtime;
GRANT INSERT (workspace_id, policy_id, submission_id, policy_author_user_id, submitted_by_user_id, decided_by_user_id, decision_code, decision_reason)
    ON TABLE public.ttl_dg_retention_policy_decisions_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_dg_retention_policy_activation_events_v2 TO ttl_app_runtime;
GRANT INSERT (workspace_id, policy_id, record_type_code, submission_id, decision_id, decision_code, policy_version_id, version_number,
              policy_author_user_id, submitted_by_user_id, decided_by_user_id, activated_by_user_id,
              supersedes_policy_id, supersedes_activation_event_id, activation_reason)
    ON TABLE public.ttl_dg_retention_policy_activation_events_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_dg_retention_policy_current_v2 TO ttl_app_runtime;
GRANT INSERT (workspace_id, record_type_code, policy_id, activation_event_id, policy_version_id, version_number, activated_by_user_id, activated_at)
    ON TABLE public.ttl_dg_retention_policy_current_v2 TO ttl_app_runtime;
GRANT UPDATE (policy_id, activation_event_id, policy_version_id, version_number, activated_by_user_id, activated_at, updated_at)
    ON TABLE public.ttl_dg_retention_policy_current_v2 TO ttl_app_runtime;

COMMENT ON TABLE public.ttl_dg_retention_policy_submissions_v2 IS
    'Immutable workspace-scoped submissions of a canonical retention policy version. A version can be submitted once; update/delete/truncate are trigger-blocked.';
COMMENT ON TABLE public.ttl_dg_retention_policy_decisions_v2 IS
    'Immutable independent decisions on retention policy submissions. Database constraints prohibit author or submitter self-approval; update/delete/truncate are trigger-blocked.';
COMMENT ON TABLE public.ttl_dg_retention_policy_activation_events_v2 IS
    'Append-only activation history for approved, effective retention policy versions. Activation never executes retention or disposition; update/delete/truncate are trigger-blocked.';
COMMENT ON TABLE public.ttl_dg_retention_policy_current_v2 IS
    'Workspace-scoped current activation projection, one active policy per record family. Updated only during explicit activation.';

COMMIT;
