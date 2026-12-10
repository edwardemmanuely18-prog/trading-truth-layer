-- TTL PTL Publication Transition Function 1.0.0
-- Guarded, additive installation. No rows are inserted, updated or deleted by this script.
-- RUN ONLY after visually selecting Neon branch ttl-02b04a-notifications-acceptance
-- and database neondb in the Neon SQL Editor.
-- Expected router endpoint: ep-misty-base-al1g71ux.c-3.eu-central-1.aws.neon.tech

BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '5s';

DO $ptl_transition_apply_guard$
DECLARE
    v_super boolean;
    v_bypass boolean;
    v_owner text;
    v_rls boolean;
    v_force_rls boolean;
    v_count integer;
    v_missing_event_columns text[];
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_WRONG_DATABASE';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_WRONG_OPERATOR_OR_SESSION_ROLE';
    END IF;
    IF NOT pg_catalog.has_schema_privilege(current_user, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_PUBLIC_SCHEMA_CREATE_REQUIRED';
    END IF;

    SELECT rolsuper, rolbypassrls INTO v_super, v_bypass
      FROM pg_catalog.pg_roles WHERE rolname='ttl_app_runtime';
    IF NOT FOUND OR v_super OR v_bypass THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_RUNTIME_ROLE_SECURITY_MISMATCH';
    END IF;

    IF pg_catalog.to_regclass('public.ttl_ptl_publications_v2') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_subjects_v2') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_publication_snapshots_v2') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_publication_disclosure_snapshots_v2') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_publication_approvals_v2') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_publication_governance_events_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_REQUIRED_TABLE_MISSING';
    END IF;

    SELECT count(*) INTO v_count
      FROM pg_catalog.pg_proc p
      JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
     WHERE n.nspname='public'
       AND p.proname='ttl_ptl_apply_publication_transition_v2';
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_FUNCTION_NAME_ALREADY_EXISTS';
    END IF;

    SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity
      INTO v_owner, v_rls, v_force_rls
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_ptl_publications_v2';
    IF v_owner <> 'neondb_owner' OR NOT v_rls OR NOT v_force_rls THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_PUBLICATION_OWNER_OR_RLS_GUARD_FAILED';
    END IF;

    IF pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','lifecycle_state','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','audience_class','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','purpose_code','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','valid_from','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','valid_to','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','published_at','UPDATE') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_RUNTIME_DIRECT_LIFECYCLE_UPDATE_NOT_ALLOWED';
    END IF;

    SELECT pg_catalog.array_agg(required.column_name ORDER BY required.column_name)
      INTO v_missing_event_columns
      FROM (VALUES
        ('event_id'), ('workspace_id'), ('publication_id'), ('event_sequence'),
        ('event_type'), ('actor_user_id'), ('disclosure_snapshot_id'),
        ('recipient_grant_id'), ('event_payload'), ('previous_event_sha256'),
        ('event_sha256'), ('created_at')
      ) AS required(column_name)
     WHERE NOT pg_catalog.has_column_privilege(
        'ttl_app_runtime',
        'public.ttl_ptl_publication_governance_events_v2',
        required.column_name,
        'INSERT'
     );
    IF v_missing_event_columns IS NOT NULL
       OR pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_ptl_publication_governance_events_v2','INSERT') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_GOVERNANCE_EVENT_LEAST_PRIVILEGE_GUARD_FAILED: %', v_missing_event_columns;
    END IF;
END
$ptl_transition_apply_guard$;

CREATE FUNCTION public.ttl_ptl_apply_publication_transition_v2(
    p_workspace_id integer,
    p_publication_id uuid,
    p_actor_user_id integer,
    p_transition text,
    p_disclosure_snapshot_id uuid,
    p_valid_from timestamptz,
    p_valid_to timestamptz,
    p_reason text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '5s'
AS $ptl_publication_transition$
DECLARE
    v_context_workspace_id integer;
    v_context_actor_id integer;
    v_transition text;
    v_reason text;
    v_now timestamptz := pg_catalog.statement_timestamp();
    v_publication public.ttl_ptl_publications_v2%ROWTYPE;
    v_subject public.ttl_ptl_subjects_v2%ROWTYPE;
    v_disclosure public.ttl_ptl_publication_disclosure_snapshots_v2%ROWTYPE;
    v_new_state varchar(32);
    v_superseded_publication_id uuid;
    v_existing_published_count integer := 0;
    v_approved_count integer := 0;
    v_stage_count integer := 0;
    v_approver_count integer := 0;
    v_rejected_count integer := 0;
BEGIN
    -- Same controlled-definer boundary used by PTL subject activation and recipient resolution.
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_PUBLICATION_TRANSITION_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;

    v_context_workspace_id := NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer;
    v_context_actor_id := NULLIF(pg_catalog.current_setting('ttl.user_id', true), '')::integer;
    IF p_workspace_id IS NULL OR p_publication_id IS NULL OR p_actor_user_id IS NULL
       OR v_context_workspace_id IS DISTINCT FROM p_workspace_id
       OR v_context_actor_id IS DISTINCT FROM p_actor_user_id THEN
        RAISE EXCEPTION 'PTL_PUBLICATION_TRANSITION_VERIFIED_CONTEXT_MISMATCH' USING ERRCODE='42501';
    END IF;

    v_transition := pg_catalog.upper(pg_catalog.btrim(COALESCE(p_transition, '')));
    v_reason := pg_catalog.btrim(COALESCE(p_reason, ''));
    IF v_transition NOT IN (
        'SUBMIT_FOR_REVIEW', 'REQUEST_APPROVAL', 'PUBLISH', 'SUSPEND',
        'WITHDRAW', 'BEGIN_REVALIDATION', 'REVALIDATION_PASS',
        'REVALIDATION_FAIL', 'EXPIRE'
    ) THEN
        RAISE EXCEPTION 'PTL_PUBLICATION_TRANSITION_UNSUPPORTED_OPERATION' USING ERRCODE='22023';
    END IF;
    IF p_workspace_id <= 0 OR p_actor_user_id <= 0 THEN
        RAISE EXCEPTION 'PTL_PUBLICATION_TRANSITION_INVALID_SCOPE_OR_ACTOR' USING ERRCODE='22023';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM public.workspace_memberships AS m
          JOIN public.users AS u ON u.id = m.user_id
         WHERE m.workspace_id = p_workspace_id
           AND m.user_id = p_actor_user_id
           AND m.membership_status = 'active'
           AND u.email_verified IS TRUE
    ) THEN
        RAISE EXCEPTION 'PTL_PUBLICATION_TRANSITION_ACTIVE_VERIFIED_MEMBERSHIP_REQUIRED' USING ERRCODE='42501';
    END IF;

    SELECT p.*
      INTO v_publication
      FROM public.ttl_ptl_publications_v2 AS p
     WHERE p.workspace_id = p_workspace_id
       AND p.publication_id = p_publication_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PTL_PUBLICATION_NOT_FOUND_IN_WORKSPACE' USING ERRCODE='P0002';
    END IF;
    IF v_publication.publication_version < 1 THEN
        RAISE EXCEPTION 'PTL_PUBLICATION_HAS_NO_CURRENT_DRAFT_VERSION' USING ERRCODE='55000';
    END IF;

    -- Lock the subject to serialize profile changes against review and publication decisions.
    SELECT s.*
      INTO v_subject
      FROM public.ttl_ptl_subjects_v2 AS s
     WHERE s.workspace_id = p_workspace_id
       AND s.subject_id = v_publication.subject_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PTL_PUBLICATION_SUBJECT_NOT_FOUND_IN_WORKSPACE' USING ERRCODE='P0002';
    END IF;

    IF v_transition IN ('SUBMIT_FOR_REVIEW', 'REQUEST_APPROVAL', 'PUBLISH') THEN
        IF p_disclosure_snapshot_id IS NULL THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_TRANSITION_DISCLOSURE_SNAPSHOT_REQUIRED' USING ERRCODE='22023';
        END IF;
        SELECT d.*
          INTO v_disclosure
          FROM public.ttl_ptl_publication_disclosure_snapshots_v2 AS d
         WHERE d.workspace_id = p_workspace_id
           AND d.publication_id = p_publication_id
           AND d.publication_version = v_publication.publication_version
           AND d.snapshot_id = p_disclosure_snapshot_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_DISCLOSURE_SNAPSHOT_NOT_CURRENT_FOR_PUBLICATION_VERSION' USING ERRCODE='55000';
        END IF;
    ELSIF v_transition = 'REVALIDATION_PASS' THEN
        IF p_disclosure_snapshot_id IS NOT NULL THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_TRANSITION_UNEXPECTED_DISCLOSURE_SNAPSHOT' USING ERRCODE='22023';
        END IF;
        SELECT d.*
          INTO v_disclosure
          FROM public.ttl_ptl_publication_disclosure_snapshots_v2 AS d
         WHERE d.workspace_id = p_workspace_id
           AND d.publication_id = p_publication_id
           AND d.publication_version = v_publication.publication_version
           AND d.audience_class = v_publication.audience_class
           AND d.purpose_code = v_publication.purpose_code
         ORDER BY d.created_at DESC
         LIMIT 1;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_CURRENT_DISCLOSURE_SNAPSHOT_MISSING' USING ERRCODE='55000';
        END IF;
    ELSE
        IF p_disclosure_snapshot_id IS NOT NULL THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_TRANSITION_UNEXPECTED_DISCLOSURE_SNAPSHOT' USING ERRCODE='22023';
        END IF;
    END IF;

    IF v_transition IN ('SUBMIT_FOR_REVIEW', 'REQUEST_APPROVAL', 'PUBLISH', 'REVALIDATION_PASS') THEN
        IF v_subject.profile_status <> 'ACTIVE'
           OR v_publication.source_profile_version IS DISTINCT FROM v_subject.version THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_SOURCE_PROFILE_DRIFT_BLOCKS_TRANSITION' USING ERRCODE='55000';
        END IF;
        IF NOT EXISTS (
            SELECT 1
              FROM public.ttl_ptl_publication_snapshots_v2 AS s
             WHERE s.workspace_id = p_workspace_id
               AND s.publication_id = p_publication_id
               AND s.publication_version = v_publication.publication_version
               AND s.snapshot_id = v_disclosure.source_snapshot_id
               AND s.snapshot_sha256 = v_disclosure.source_snapshot_sha256
               AND s.snapshot_kind = 'DRAFT_PREVIEW'
               AND s.snapshot_payload #>> '{scope,profile_version}' = v_subject.version::text
               AND pg_catalog.upper(COALESCE(s.snapshot_payload #>> '{scope,subject_status}', '')) = 'ACTIVE'
        ) THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_SOURCE_SNAPSHOT_NOT_CURRENT_OR_NOT_ACTIVE' USING ERRCODE='55000';
        END IF;
    END IF;

    IF v_transition = 'SUBMIT_FOR_REVIEW' THEN
        IF v_publication.lifecycle_state <> 'DRAFT' THEN
            RAISE EXCEPTION 'PTL_SUBMIT_FOR_REVIEW_REQUIRES_DRAFT_STATE' USING ERRCODE='55000';
        END IF;
        IF (v_publication.audience_class IS NOT NULL AND v_publication.audience_class <> v_disclosure.audience_class)
           OR (v_publication.purpose_code IS NOT NULL AND v_publication.purpose_code <> v_disclosure.purpose_code) THEN
            RAISE EXCEPTION 'PTL_DISCLOSURE_AUDIENCE_PURPOSE_ALREADY_BOUND_DIFFERENTLY' USING ERRCODE='55000';
        END IF;
        v_new_state := 'DISCLOSURE_REVIEW';

    ELSIF v_transition = 'REQUEST_APPROVAL' THEN
        IF v_publication.lifecycle_state <> 'DISCLOSURE_REVIEW' THEN
            RAISE EXCEPTION 'PTL_REQUEST_APPROVAL_REQUIRES_DISCLOSURE_REVIEW_STATE' USING ERRCODE='55000';
        END IF;
        IF v_publication.audience_class IS DISTINCT FROM v_disclosure.audience_class
           OR v_publication.purpose_code IS DISTINCT FROM v_disclosure.purpose_code THEN
            RAISE EXCEPTION 'PTL_DISCLOSURE_REVIEW_AUDIENCE_PURPOSE_BINDING_MISMATCH' USING ERRCODE='55000';
        END IF;
        v_new_state := 'APPROVAL';

    ELSIF v_transition = 'PUBLISH' THEN
        IF v_publication.lifecycle_state <> 'APPROVAL' THEN
            RAISE EXCEPTION 'PTL_PUBLISH_REQUIRES_APPROVAL_STATE' USING ERRCODE='55000';
        END IF;
        IF v_publication.audience_class IS DISTINCT FROM v_disclosure.audience_class
           OR v_publication.purpose_code IS DISTINCT FROM v_disclosure.purpose_code THEN
            RAISE EXCEPTION 'PTL_PUBLISH_DISCLOSURE_AUDIENCE_PURPOSE_MISMATCH' USING ERRCODE='55000';
        END IF;
        IF p_valid_from IS NULL THEN
            RAISE EXCEPTION 'PTL_PUBLISH_VALID_FROM_REQUIRED' USING ERRCODE='22023';
        END IF;
        IF p_valid_to IS NOT NULL AND p_valid_to < p_valid_from THEN
            RAISE EXCEPTION 'PTL_PUBLISH_VALIDITY_WINDOW_INVALID' USING ERRCODE='22023';
        END IF;
        IF p_valid_to IS NOT NULL AND p_valid_to <= v_now THEN
            RAISE EXCEPTION 'PTL_PUBLISH_VALID_TO_MUST_BE_IN_FUTURE' USING ERRCODE='22023';
        END IF;
        IF pg_catalog.char_length(v_reason) < 1 OR pg_catalog.char_length(v_reason) > 2000 THEN
            RAISE EXCEPTION 'PTL_PUBLISH_REASON_REQUIRED' USING ERRCODE='22023';
        END IF;

        SELECT
            pg_catalog.count(*) FILTER (WHERE a.decision = 'APPROVED'),
            pg_catalog.count(DISTINCT a.approval_stage),
            pg_catalog.count(DISTINCT a.actor_user_id),
            pg_catalog.count(*) FILTER (WHERE a.decision = 'REJECTED')
          INTO v_approved_count, v_stage_count, v_approver_count, v_rejected_count
          FROM public.ttl_ptl_publication_approvals_v2 AS a
         WHERE a.workspace_id = p_workspace_id
           AND a.publication_id = p_publication_id
           AND a.publication_version = v_publication.publication_version
           AND a.disclosure_snapshot_id = v_disclosure.snapshot_id
           AND a.disclosure_sha256 = v_disclosure.disclosure_sha256;
        IF v_rejected_count > 0 OR v_approved_count <> 2 OR v_stage_count <> 2
           OR v_approver_count <> 2
           OR EXISTS (
                SELECT 1
                  FROM public.ttl_ptl_publication_approvals_v2 AS a
                 WHERE a.workspace_id = p_workspace_id
                   AND a.publication_id = p_publication_id
                   AND a.publication_version = v_publication.publication_version
                   AND a.disclosure_snapshot_id = v_disclosure.snapshot_id
                   AND a.disclosure_sha256 = v_disclosure.disclosure_sha256
                   AND a.actor_user_id = v_publication.created_by_user_id
           ) THEN
            RAISE EXCEPTION 'PTL_PUBLISH_REQUIRES_TWO_DISTINCT_APPROVED_INDEPENDENT_STAGES' USING ERRCODE='55000';
        END IF;

        SELECT pg_catalog.count(*)
          INTO v_existing_published_count
          FROM public.ttl_ptl_publications_v2 AS prior
         WHERE prior.workspace_id = p_workspace_id
           AND prior.subject_id = v_publication.subject_id
           AND prior.publication_id <> p_publication_id
           AND prior.lifecycle_state = 'PUBLISHED';
        IF v_existing_published_count > 1 THEN
            RAISE EXCEPTION 'PTL_PUBLISH_MULTIPLE_PRIOR_PUBLISHED_PUBLICATIONS_REQUIRE_RECONCILIATION' USING ERRCODE='55000';
        ELSIF v_existing_published_count = 1 THEN
            UPDATE public.ttl_ptl_publications_v2 AS prior
               SET lifecycle_state = 'SUPERSEDED',
                   updated_by_user_id = p_actor_user_id,
                   updated_at = v_now
             WHERE prior.workspace_id = p_workspace_id
               AND prior.subject_id = v_publication.subject_id
               AND prior.publication_id <> p_publication_id
               AND prior.lifecycle_state = 'PUBLISHED'
             RETURNING prior.publication_id INTO v_superseded_publication_id;
        END IF;
        v_new_state := 'PUBLISHED';

    ELSIF v_transition = 'SUSPEND' THEN
        IF v_publication.lifecycle_state <> 'PUBLISHED' THEN
            RAISE EXCEPTION 'PTL_SUSPEND_REQUIRES_PUBLISHED_STATE' USING ERRCODE='55000';
        END IF;
        IF pg_catalog.char_length(v_reason) < 1 OR pg_catalog.char_length(v_reason) > 2000 THEN
            RAISE EXCEPTION 'PTL_SUSPENSION_REASON_REQUIRED' USING ERRCODE='22023';
        END IF;
        v_new_state := 'SUSPENDED';

    ELSIF v_transition = 'WITHDRAW' THEN
        IF v_publication.lifecycle_state NOT IN (
            'DISCLOSURE_REVIEW', 'APPROVAL', 'PUBLISHED',
            'UNDER_REVALIDATION', 'SUSPENDED', 'EXPIRED'
        ) THEN
            RAISE EXCEPTION 'PTL_WITHDRAW_NOT_ALLOWED_FROM_CURRENT_STATE' USING ERRCODE='55000';
        END IF;
        IF pg_catalog.char_length(v_reason) < 1 OR pg_catalog.char_length(v_reason) > 2000 THEN
            RAISE EXCEPTION 'PTL_WITHDRAWAL_REASON_REQUIRED' USING ERRCODE='22023';
        END IF;
        v_new_state := 'WITHDRAWN';

    ELSIF v_transition = 'BEGIN_REVALIDATION' THEN
        IF v_publication.lifecycle_state <> 'PUBLISHED' THEN
            RAISE EXCEPTION 'PTL_BEGIN_REVALIDATION_REQUIRES_PUBLISHED_STATE' USING ERRCODE='55000';
        END IF;
        IF pg_catalog.char_length(v_reason) < 1 OR pg_catalog.char_length(v_reason) > 2000 THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_REASON_REQUIRED' USING ERRCODE='22023';
        END IF;
        v_new_state := 'UNDER_REVALIDATION';

    ELSIF v_transition = 'REVALIDATION_PASS' THEN
        IF v_publication.lifecycle_state <> 'UNDER_REVALIDATION' THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_PASS_REQUIRES_UNDER_REVALIDATION_STATE' USING ERRCODE='55000';
        END IF;
        IF pg_catalog.char_length(v_reason) < 1 OR pg_catalog.char_length(v_reason) > 2000 THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_OUTCOME_REASON_REQUIRED' USING ERRCODE='22023';
        END IF;
        IF v_publication.valid_to IS NOT NULL AND v_publication.valid_to <= v_now THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_CANNOT_BYPASS_PUBLICATION_EXPIRY' USING ERRCODE='55000';
        END IF;
        IF v_publication.audience_class IS DISTINCT FROM v_disclosure.audience_class
           OR v_publication.purpose_code IS DISTINCT FROM v_disclosure.purpose_code THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_DISCLOSURE_BINDING_MISMATCH' USING ERRCODE='55000';
        END IF;

        SELECT
            pg_catalog.count(*) FILTER (WHERE a.decision = 'APPROVED'),
            pg_catalog.count(DISTINCT a.approval_stage),
            pg_catalog.count(DISTINCT a.actor_user_id),
            pg_catalog.count(*) FILTER (WHERE a.decision = 'REJECTED')
          INTO v_approved_count, v_stage_count, v_approver_count, v_rejected_count
          FROM public.ttl_ptl_publication_approvals_v2 AS a
         WHERE a.workspace_id = p_workspace_id
           AND a.publication_id = p_publication_id
           AND a.publication_version = v_publication.publication_version
           AND a.disclosure_snapshot_id = v_disclosure.snapshot_id
           AND a.disclosure_sha256 = v_disclosure.disclosure_sha256;
        IF v_rejected_count > 0 OR v_approved_count <> 2 OR v_stage_count <> 2
           OR v_approver_count <> 2
           OR EXISTS (
                SELECT 1
                  FROM public.ttl_ptl_publication_approvals_v2 AS a
                 WHERE a.workspace_id = p_workspace_id
                   AND a.publication_id = p_publication_id
                   AND a.publication_version = v_publication.publication_version
                   AND a.disclosure_snapshot_id = v_disclosure.snapshot_id
                   AND a.disclosure_sha256 = v_disclosure.disclosure_sha256
                   AND a.actor_user_id = v_publication.created_by_user_id
           ) THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_PASS_REQUIRES_TWO_DISTINCT_APPROVED_INDEPENDENT_STAGES' USING ERRCODE='55000';
        END IF;
        v_new_state := 'PUBLISHED';

    ELSIF v_transition = 'REVALIDATION_FAIL' THEN
        IF v_publication.lifecycle_state <> 'UNDER_REVALIDATION' THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_FAIL_REQUIRES_UNDER_REVALIDATION_STATE' USING ERRCODE='55000';
        END IF;
        IF pg_catalog.char_length(v_reason) < 1 OR pg_catalog.char_length(v_reason) > 2000 THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_OUTCOME_REASON_REQUIRED' USING ERRCODE='22023';
        END IF;
        v_new_state := 'SUSPENDED';

    ELSIF v_transition = 'EXPIRE' THEN
        IF v_publication.lifecycle_state NOT IN ('PUBLISHED', 'UNDER_REVALIDATION') THEN
            RAISE EXCEPTION 'PTL_EXPIRE_REQUIRES_PUBLISHED_OR_UNDER_REVALIDATION_STATE' USING ERRCODE='55000';
        END IF;
        IF v_publication.valid_to IS NULL OR v_publication.valid_to > v_now THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_VALIDITY_WINDOW_HAS_NOT_EXPIRED' USING ERRCODE='55000';
        END IF;
        v_new_state := 'EXPIRED';
    END IF;

    UPDATE public.ttl_ptl_publications_v2 AS p
       SET lifecycle_state = v_new_state,
           audience_class = CASE
               WHEN v_transition = 'SUBMIT_FOR_REVIEW' THEN v_disclosure.audience_class
               ELSE p.audience_class
           END,
           purpose_code = CASE
               WHEN v_transition = 'SUBMIT_FOR_REVIEW' THEN v_disclosure.purpose_code
               ELSE p.purpose_code
           END,
           valid_from = CASE WHEN v_transition = 'PUBLISH' THEN p_valid_from ELSE p.valid_from END,
           valid_to = CASE WHEN v_transition = 'PUBLISH' THEN p_valid_to ELSE p.valid_to END,
           published_at = CASE WHEN v_transition = 'PUBLISH' THEN v_now ELSE p.published_at END,
           updated_by_user_id = p_actor_user_id,
           updated_at = v_now
     WHERE p.workspace_id = p_workspace_id
       AND p.publication_id = p_publication_id;

    RETURN pg_catalog.jsonb_build_object(
        'publication_id', p_publication_id,
        'workspace_id', p_workspace_id,
        'transition', v_transition,
        'lifecycle_state', v_new_state,
        'superseded_publication_id', v_superseded_publication_id
    );
END;
$ptl_publication_transition$;

ALTER FUNCTION public.ttl_ptl_apply_publication_transition_v2(
    integer, uuid, integer, text, uuid, timestamptz, timestamptz, text
) OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ptl_apply_publication_transition_v2(
    integer, uuid, integer, text, uuid, timestamptz, timestamptz, text
) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ptl_apply_publication_transition_v2(
    integer, uuid, integer, text, uuid, timestamptz, timestamptz, text
) FROM ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_apply_publication_transition_v2(
    integer, uuid, integer, text, uuid, timestamptz, timestamptz, text
) TO ttl_app_runtime;

COMMENT ON FUNCTION public.ttl_ptl_apply_publication_transition_v2(
    integer, uuid, integer, text, uuid, timestamptz, timestamptz, text
) IS
'Controlled PTL publication lifecycle transition. SECURITY DEFINER; runtime receives EXECUTE only, caller context and verified workspace membership are checked, source/disclosure/approval state is validated, and no commit occurs inside the function. The Python service appends the matching immutable governance event and commits both atomically.';

COMMIT;

SELECT
    'PTL_PUBLICATION_TRANSITION_FUNCTION_INSTALLED' AS installation_result,
    pg_catalog.to_regprocedure('public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)') IS NOT NULL AS function_present,
    pg_catalog.has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)',
        'EXECUTE'
    ) AS runtime_execute_granted;
