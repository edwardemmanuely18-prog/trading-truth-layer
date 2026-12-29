-- TTL Phase 1A — founder-bootstrap provenance schema and RLS.
-- MANUAL PRODUCTION STEP: run only after reviewing 00_preflight and confirming
-- every Workspace 1/assignment 18 invariant. Do not run from application code.
-- This does not create founder grants and does not mutate assignment 18.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '180s';
SET LOCAL search_path TO pg_catalog, public;

DO $ttl_phase1ab_guard$
DECLARE
    v_required text[] := ARRAY[
      'workspaces','users','workspace_memberships',
      'workspace_member_access_assignments','workspace_access_scope_assignments',
      'workspace_domain_access_grants','workspace_elevated_permission_grants'
    ];
    v_table text;
    v_active_assignment_count integer;
    v_base_grant_count integer;
    v_workspace_scope_count integer;
    v_base_grant_domain_count integer;
    v_workspace_scope_domain_count integer;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL Phase 1A requires database neondb and migration role neondb_owner';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname='ttl_app_runtime' AND rolcanlogin
          AND NOT rolsuper AND NOT rolbypassrls
          AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit
    ) THEN
        RAISE EXCEPTION 'ttl_app_runtime is missing or has unsafe role attributes';
    END IF;
    FOREACH v_table IN ARRAY v_required LOOP
        IF to_regclass('public.' || v_table) IS NULL THEN
            RAISE EXCEPTION 'Required table public.% is missing', v_table;
        END IF;
    END LOOP;

    IF NOT EXISTS (
        SELECT 1
        FROM public.workspace_memberships wm
        JOIN public.workspace_member_access_assignments a
          ON a.membership_id=wm.id AND a.workspace_id=wm.workspace_id
        WHERE wm.id=1 AND wm.user_id=1 AND wm.workspace_id=1
          AND wm.role='owner' AND wm.membership_status='active'
          AND a.id=18 AND a.status='active'
          AND a.baseline_code='workspace_owner_v2'
          AND a.assignment_version >= 1
          AND (a.starts_at IS NULL OR a.starts_at <= now())
          AND (a.expires_at IS NULL OR a.expires_at > now())
    ) THEN
        RAISE EXCEPTION 'Workspace 1 membership 1 / user 1 / active owner assignment 18 V2 baseline precondition failed';
    END IF;

    SELECT count(*) INTO v_active_assignment_count
    FROM public.workspace_member_access_assignments
    WHERE workspace_id=1 AND membership_id=1 AND status='active'
      AND (starts_at IS NULL OR starts_at <= now())
      AND (expires_at IS NULL OR expires_at > now());
    IF v_active_assignment_count <> 1 THEN
        RAISE EXCEPTION 'Expected exactly one effective active assignment for Workspace 1 membership 1; found %', v_active_assignment_count;
    END IF;

    SELECT count(*) INTO v_base_grant_count
    FROM public.workspace_domain_access_grants g
    JOIN public.workspace_access_scope_assignments s
      ON s.id=g.scope_assignment_id
     AND s.assignment_id=g.assignment_id
     AND s.workspace_id=g.workspace_id
     AND s.domain_key=g.domain_key
    WHERE g.assignment_id=18 AND g.workspace_id=1
      AND g.status='active' AND g.access_level='operating'
      AND s.scope_kind='workspace'
      AND (s.effective_at IS NULL OR s.effective_at <= now())
      AND (s.expires_at IS NULL OR s.expires_at > now())
      AND (g.expires_at IS NULL OR g.expires_at > now());
    SELECT count(DISTINCT g.domain_key) INTO v_base_grant_domain_count
    FROM public.workspace_domain_access_grants g
    JOIN public.workspace_access_scope_assignments s
      ON s.id=g.scope_assignment_id
     AND s.assignment_id=g.assignment_id
     AND s.workspace_id=g.workspace_id
     AND s.domain_key=g.domain_key
    WHERE g.assignment_id=18 AND g.workspace_id=1
      AND g.status='active' AND g.access_level='operating'
      AND s.scope_kind='workspace'
      AND (s.effective_at IS NULL OR s.effective_at <= now())
      AND (s.expires_at IS NULL OR s.expires_at > now())
      AND (g.expires_at IS NULL OR g.expires_at > now());
    IF v_base_grant_count <> 9 OR v_base_grant_domain_count <> 9 THEN
        RAISE EXCEPTION 'Expected nine active Operating workspace grants for assignment 18; found %', v_base_grant_count;
    END IF;

    SELECT count(*) INTO v_workspace_scope_count
    FROM public.workspace_access_scope_assignments
    WHERE assignment_id=18 AND workspace_id=1 AND scope_kind='workspace'
      AND domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations',
                         'market_environment','trust_intelligence','iis','public_trust_layer','administration');
    SELECT count(DISTINCT domain_key) INTO v_workspace_scope_domain_count
    FROM public.workspace_access_scope_assignments
    WHERE assignment_id=18 AND workspace_id=1 AND scope_kind='workspace'
      AND domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations',
                         'market_environment','trust_intelligence','iis','public_trust_layer','administration');
    IF v_workspace_scope_count <> 9 OR v_workspace_scope_domain_count <> 9 THEN
        RAISE EXCEPTION 'Expected nine domain-bound workspace scopes for assignment 18; found %', v_workspace_scope_count;
    END IF;

    IF to_regclass('public.workspace_founder_bootstraps_v2') IS NOT NULL THEN
        IF EXISTS (
            SELECT 1 FROM public.workspace_founder_bootstraps_v2 WHERE workspace_id=1
        ) THEN
            RAISE EXCEPTION 'A Workspace 1 founder bootstrap already exists; reconcile rather than re-bootstrap';
        END IF;
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='workspace_founder_bootstraps_v2'
          AND policyname NOT IN ('ttl_phase1ab_founder_bootstrap_select_v2','ttl_phase1ab_founder_bootstrap_insert_v2')
    ) THEN
        RAISE EXCEPTION 'Unexpected pre-existing RLS policy exists on workspace_founder_bootstraps_v2';
    END IF;
END
$ttl_phase1ab_guard$;

LOCK TABLE public.workspace_memberships IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.workspace_member_access_assignments IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.workspace_access_scope_assignments IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.workspace_domain_access_grants IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.workspace_elevated_permission_grants IN SHARE ROW EXCLUSIVE MODE;

CREATE TABLE IF NOT EXISTS public.workspace_founder_bootstraps_v2 (
    id bigserial PRIMARY KEY,
    bootstrap_key varchar(64) NOT NULL UNIQUE,
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    membership_id integer NOT NULL REFERENCES public.workspace_memberships(id) ON DELETE RESTRICT,
    founder_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    assignment_id bigint NOT NULL REFERENCES public.workspace_member_access_assignments(id) ON DELETE RESTRICT,
    assignment_version integer NOT NULL CHECK (assignment_version >= 1),
    permission_manifest_json text NOT NULL,
    permission_manifest_sha256 varchar(64) NOT NULL
        CHECK (permission_manifest_sha256 ~ '^[0-9a-f]{64}$'),
    reason text NOT NULL CHECK (length(btrim(reason)) >= 10),
    created_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_founder_bootstrap_workspace_v2 UNIQUE (workspace_id),
    CONSTRAINT ck_founder_bootstrap_key_v2 CHECK (length(bootstrap_key)=64)
);

DO $ttl_phase1ab_schema_guard$
DECLARE
    v_column_count integer;
BEGIN
    SELECT count(*) INTO v_column_count
    FROM information_schema.columns
    WHERE table_schema='public' AND table_name='workspace_founder_bootstraps_v2';
    IF v_column_count <> 12
       OR EXISTS (
           SELECT 1
           FROM (VALUES
               ('id','bigint'),('bootstrap_key','character varying'),('workspace_id','integer'),
               ('membership_id','integer'),('founder_user_id','integer'),('assignment_id','bigint'),
               ('assignment_version','integer'),('permission_manifest_json','text'),
               ('permission_manifest_sha256','character varying'),('reason','text'),
               ('created_by_user_id','integer'),('created_at','timestamp with time zone')
           ) AS expected(column_name,data_type)
           WHERE NOT EXISTS (
               SELECT 1 FROM information_schema.columns c
               WHERE c.table_schema='public' AND c.table_name='workspace_founder_bootstraps_v2'
                 AND c.column_name=expected.column_name AND c.data_type=expected.data_type
           )
       )
       OR NOT EXISTS (
           SELECT 1 FROM pg_constraint
           WHERE conrelid='public.workspace_founder_bootstraps_v2'::regclass
             AND conname='uq_founder_bootstrap_workspace_v2' AND contype='u'
       ) THEN
        RAISE EXCEPTION 'workspace_founder_bootstraps_v2 exists with an incompatible schema';
    END IF;
END
$ttl_phase1ab_schema_guard$;

ALTER TABLE public.workspace_elevated_permission_grants
    ADD COLUMN IF NOT EXISTS founder_bootstrap_id bigint;

DO $ttl_phase1ab_fk_guard$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.workspace_elevated_permission_grants'::regclass
          AND conname='fk_elevated_permission_founder_bootstrap_v2'
    ) THEN
        ALTER TABLE public.workspace_elevated_permission_grants
          ADD CONSTRAINT fk_elevated_permission_founder_bootstrap_v2
          FOREIGN KEY (founder_bootstrap_id)
          REFERENCES public.workspace_founder_bootstraps_v2(id)
          ON DELETE RESTRICT;
    END IF;
END
$ttl_phase1ab_fk_guard$;

ALTER TABLE public.workspace_founder_bootstraps_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workspace_founder_bootstraps_v2 FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS ttl_phase1ab_founder_bootstrap_select_v2
    ON public.workspace_founder_bootstraps_v2;
DROP POLICY IF EXISTS ttl_phase1ab_founder_bootstrap_insert_v2
    ON public.workspace_founder_bootstraps_v2;

CREATE POLICY ttl_phase1ab_founder_bootstrap_select_v2
ON public.workspace_founder_bootstraps_v2
FOR SELECT TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

-- Insertion is restricted to the authenticated workspace owner whose active
-- V2 assignment is precisely the owner baseline. No UPDATE/DELETE policy or
-- privilege is granted to the runtime role.
CREATE POLICY ttl_phase1ab_founder_bootstrap_insert_v2
ON public.workspace_founder_bootstraps_v2
FOR INSERT TO ttl_app_runtime
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND founder_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    AND created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    -- Founder bootstrap v1 is bound to the exact reviewed 20-pair catalog.
    -- A caller cannot mint a broader or alternate action manifest through SQL.
    AND permission_manifest_json = '[{"action":"administer","domain":"administration"},{"action":"approve","domain":"administration"},{"action":"export","domain":"administration"},{"action":"approve","domain":"claim_operations"},{"action":"export","domain":"claim_operations"},{"action":"lock","domain":"claim_operations"},{"action":"publish","domain":"claim_operations"},{"action":"export","domain":"dashboard"},{"action":"administer","domain":"evidence_acquisition"},{"action":"export","domain":"evidence_acquisition"},{"action":"administer","domain":"evidence_registry"},{"action":"export","domain":"evidence_registry"},{"action":"administer","domain":"iis"},{"action":"approve","domain":"iis"},{"action":"export","domain":"iis"},{"action":"administer","domain":"market_environment"},{"action":"export","domain":"market_environment"},{"action":"administer","domain":"public_trust_layer"},{"action":"approve","domain":"public_trust_layer"},{"action":"export","domain":"public_trust_layer"},{"action":"publish","domain":"public_trust_layer"},{"action":"export","domain":"trust_intelligence"}]'
    AND permission_manifest_sha256 = '088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab'
    AND EXISTS (
        SELECT 1
        FROM public.workspace_memberships wm
        JOIN public.workspace_member_access_assignments a
          ON a.membership_id=wm.id AND a.workspace_id=wm.workspace_id
        WHERE wm.id=workspace_founder_bootstraps_v2.membership_id
          AND wm.user_id=workspace_founder_bootstraps_v2.founder_user_id
          AND wm.workspace_id=workspace_founder_bootstraps_v2.workspace_id
          AND wm.membership_status='active'
          AND wm.role='owner'
          AND a.id=workspace_founder_bootstraps_v2.assignment_id
          AND a.assignment_version=workspace_founder_bootstraps_v2.assignment_version
          AND a.status='active'
          AND a.baseline_code='workspace_owner_v2'
          AND (a.starts_at IS NULL OR a.starts_at <= now())
          AND (a.expires_at IS NULL OR a.expires_at > now())
          AND (
              SELECT count(*) = 9 AND count(DISTINCT g.domain_key) = 9
              FROM public.workspace_domain_access_grants g
              JOIN public.workspace_access_scope_assignments s
                ON s.id=g.scope_assignment_id
               AND s.assignment_id=g.assignment_id
               AND s.workspace_id=g.workspace_id
               AND s.domain_key=g.domain_key
              WHERE g.assignment_id=a.id AND g.workspace_id=a.workspace_id
                AND g.status='active' AND g.access_level='operating'
                AND s.scope_kind='workspace'
                AND (g.expires_at IS NULL OR g.expires_at > now())
                AND (s.effective_at IS NULL OR s.effective_at <= now())
                AND (s.expires_at IS NULL OR s.expires_at > now())
          )
          AND (
              SELECT count(*) = 9 AND count(DISTINCT s.domain_key) = 9
              FROM public.workspace_access_scope_assignments s
              WHERE s.assignment_id=a.id AND s.workspace_id=a.workspace_id
                AND s.scope_kind='workspace'
                AND s.domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations',
                                     'market_environment','trust_intelligence','iis','public_trust_layer','administration')
                AND (s.effective_at IS NULL OR s.effective_at <= now())
                AND (s.expires_at IS NULL OR s.expires_at > now())
          )
    )
);

REVOKE ALL PRIVILEGES ON TABLE public.workspace_founder_bootstraps_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.workspace_founder_bootstraps_v2 FROM ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE public.workspace_founder_bootstraps_v2 TO ttl_app_runtime;
GRANT USAGE, SELECT ON SEQUENCE public.workspace_founder_bootstraps_v2_id_seq TO ttl_app_runtime;

-- Bootstrap provenance is immutable. Runtime has no UPDATE or DELETE grant;
-- this trigger also guards against accidental owner-side mutation.
CREATE OR REPLACE FUNCTION public.ttl_phase1ab_reject_founder_bootstrap_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $ttl_immutable$
BEGIN
    RAISE EXCEPTION 'Founder bootstrap provenance is immutable; create a governed ownership transfer instead';
END;
$ttl_immutable$;

DROP TRIGGER IF EXISTS trg_ttl_phase1ab_founder_bootstrap_immutable_v2
    ON public.workspace_founder_bootstraps_v2;
CREATE TRIGGER trg_ttl_phase1ab_founder_bootstrap_immutable_v2
BEFORE UPDATE OR DELETE ON public.workspace_founder_bootstraps_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_phase1ab_reject_founder_bootstrap_mutation_v2();

COMMIT;
