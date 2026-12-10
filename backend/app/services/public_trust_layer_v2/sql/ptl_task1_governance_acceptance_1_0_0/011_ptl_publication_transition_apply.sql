-- PTL controlled publication lifecycle function 1.0.0.
-- Additive function-only migration. No table data, historical event, hash or snapshot is rewritten.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='60s';
DO $ptl_transition_apply_guard$
BEGIN
    IF current_database() <> 'neondb' THEN RAISE EXCEPTION 'PTL_TRANSITION_APPLY_WRONG_DATABASE'; END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN RAISE EXCEPTION 'PTL_TRANSITION_APPLY_WRONG_ROLE'; END IF;
    IF to_regprocedure('public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_FUNCTION_ALREADY_EXISTS_RECONCILE';
    END IF;
    IF to_regprocedure('public.ttl_ptl08_reject_mutation_v2()') IS NULL
       OR to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NULL
       OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_publications_v2'::regclass
          AND conname='ck_ttl_ptl08_publication_audience_purpose_v2' AND convalidated) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_PREREQUISITES_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls IS TRUE) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_APPLY_ROLE_SECURITY_INVALID';
    END IF;
END;
$ptl_transition_apply_guard$;

CREATE FUNCTION public.ttl_ptl_apply_publication_transition_v2(
    p_workspace_id integer,
    p_publication_id uuid,
    p_actor_user_id integer,
    p_transition text,
    p_disclosure_snapshot_id uuid DEFAULT NULL,
    p_valid_from timestamptz DEFAULT NULL,
    p_valid_to timestamptz DEFAULT NULL,
    p_reason text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
SET statement_timeout = '5s'
AS $ptl_publication_transition$
DECLARE
    v_transition text := upper(btrim(COALESCE(p_transition, '')));
    v_context_workspace integer;
    v_context_actor integer;
    v_publication public.ttl_ptl_publications_v2%ROWTYPE;
    v_subject public.ttl_ptl_subjects_v2%ROWTYPE;
    v_disclosure public.ttl_ptl_publication_disclosure_snapshots_v2%ROWTYPE;
    v_source public.ttl_ptl_publication_snapshots_v2%ROWTYPE;
    v_previous_publication_id uuid;
    v_previous_state varchar(32);
    v_superseded_publication_id uuid;
    v_stage_one_count integer := 0;
    v_stage_two_count integer := 0;
    v_approver_count integer := 0;
    v_creator_approval_count integer := 0;
    v_reason text := btrim(COALESCE(p_reason, ''));
    v_now timestamptz := statement_timestamp();
    v_updated_at timestamptz;
    v_new_state varchar(32);
    v_expected_identity_section text;
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_TRANSITION_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TRANSITION_WRONG_NEON_BRANCH_OR_PROJECT' USING ERRCODE='42501';
    END IF;
    v_context_workspace := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    v_context_actor := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    IF p_workspace_id IS NULL OR p_publication_id IS NULL OR p_actor_user_id IS NULL
       OR v_context_workspace IS DISTINCT FROM p_workspace_id
       OR v_context_actor IS DISTINCT FROM p_actor_user_id THEN
        RAISE EXCEPTION 'PTL_TRANSITION_VERIFIED_CONTEXT_MISMATCH' USING ERRCODE='42501';
    END IF;
    IF char_length(v_transition) < 1 OR char_length(v_transition) > 48 THEN
        RAISE EXCEPTION 'PTL_TRANSITION_NAME_INVALID' USING ERRCODE='22023';
    END IF;
    IF v_transition IN ('PUBLISH','SUSPEND','WITHDRAW','BEGIN_REVALIDATION','REVALIDATION_PASS','REVALIDATION_FAIL','EXPIRE')
       AND (char_length(v_reason) < 1 OR char_length(v_reason) > 2000) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_REASON_INVALID' USING ERRCODE='22023';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.workspace_memberships m
        JOIN public.users u ON u.id=m.user_id
        WHERE m.workspace_id=p_workspace_id AND m.user_id=p_actor_user_id
          AND m.membership_status='active' AND u.email_verified IS TRUE
    ) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_ACTIVE_VERIFIED_MEMBERSHIP_REQUIRED' USING ERRCODE='42501';
    END IF;

    SELECT p.* INTO v_publication
      FROM public.ttl_ptl_publications_v2 p
     WHERE p.workspace_id=p_workspace_id AND p.publication_id=p_publication_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PTL_PUBLICATION_NOT_FOUND_IN_WORKSPACE' USING ERRCODE='P0002';
    END IF;

    IF v_transition IN ('SUBMIT_FOR_REVIEW','REQUEST_APPROVAL','PUBLISH') THEN
        IF p_disclosure_snapshot_id IS NULL THEN
            RAISE EXCEPTION 'PTL_DISCLOSURE_SNAPSHOT_REQUIRED' USING ERRCODE='22023';
        END IF;
        SELECT d.* INTO v_disclosure
          FROM public.ttl_ptl_publication_disclosure_snapshots_v2 d
         WHERE d.workspace_id=p_workspace_id
           AND d.publication_id=p_publication_id
           AND d.snapshot_id=p_disclosure_snapshot_id
           AND d.publication_version=v_publication.publication_version;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_DISCLOSURE_SNAPSHOT_NOT_CURRENT_FOR_PUBLICATION' USING ERRCODE='55000';
        END IF;
        SELECT s.* INTO v_source
          FROM public.ttl_ptl_publication_snapshots_v2 s
         WHERE s.workspace_id=p_workspace_id
           AND s.publication_id=p_publication_id
           AND s.publication_version=v_publication.publication_version
           AND s.snapshot_id=v_disclosure.source_snapshot_id
           AND s.snapshot_sha256=v_disclosure.source_snapshot_sha256
           AND s.snapshot_kind='DRAFT_PREVIEW';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_DISCLOSURE_SOURCE_SNAPSHOT_REFERENCE_MISSING' USING ERRCODE='55000';
        END IF;
        IF v_source.snapshot_sha256 !~ '^[0-9a-f]{64}$' THEN
            RAISE EXCEPTION 'PTL_DISCLOSURE_SOURCE_SNAPSHOT_HASH_INVALID' USING ERRCODE='55000';
        END IF;
        IF v_disclosure.policy_version <> 'PTL-DISCLOSURE-2026.1' THEN
            RAISE EXCEPTION 'PTL_DISCLOSURE_POLICY_VERSION_NOT_CURRENT' USING ERRCODE='55000';
        END IF;
    END IF;

    IF v_transition = 'SUBMIT_FOR_REVIEW' THEN
        IF v_publication.lifecycle_state <> 'DRAFT' THEN
            RAISE EXCEPTION 'PTL_SUBMIT_REVIEW_REQUIRES_DRAFT_STATE' USING ERRCODE='55000';
        END IF;
        v_new_state := 'DISCLOSURE_REVIEW';

    ELSIF v_transition = 'REQUEST_APPROVAL' THEN
        IF v_publication.lifecycle_state <> 'DISCLOSURE_REVIEW' THEN
            RAISE EXCEPTION 'PTL_REQUEST_APPROVAL_REQUIRES_DISCLOSURE_REVIEW_STATE' USING ERRCODE='55000';
        END IF;
        v_new_state := 'APPROVAL';

    ELSIF v_transition = 'PUBLISH' THEN
        IF v_publication.lifecycle_state <> 'APPROVAL' THEN
            RAISE EXCEPTION 'PTL_PUBLISH_REQUIRES_APPROVAL_STATE' USING ERRCODE='55000';
        END IF;
        IF p_valid_from IS NULL OR (p_valid_to IS NOT NULL AND p_valid_to < p_valid_from)
           OR (p_valid_to IS NOT NULL AND p_valid_to <= v_now) THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_VALIDITY_WINDOW_INVALID' USING ERRCODE='22023';
        END IF;
        SELECT s.* INTO v_subject
          FROM public.ttl_ptl_subjects_v2 s
         WHERE s.workspace_id=p_workspace_id AND s.subject_id=v_publication.subject_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_SUBJECT_NOT_FOUND' USING ERRCODE='P0002';
        END IF;
        IF v_subject.profile_status <> 'ACTIVE'
           OR v_publication.source_profile_version IS DISTINCT FROM v_subject.version THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_SOURCE_PROFILE_NOT_CURRENT_AND_ACTIVE' USING ERRCODE='55000';
        END IF;
        v_expected_identity_section := CASE WHEN v_subject.subject_type='STRATEGY' THEN 'strategy_identity' ELSE 'institutional_identity' END;
        IF v_source.snapshot_payload->'scope'->>'profile_version' IS DISTINCT FROM v_publication.source_profile_version::text
           OR v_source.snapshot_payload->'scope'->>'subject_status' IS DISTINCT FROM 'ACTIVE'
           OR v_source.snapshot_payload->'scope'->'included_sections' IS DISTINCT FROM jsonb_build_array(v_expected_identity_section)
           OR v_source.snapshot_payload->'scope'->'section_order' IS DISTINCT FROM jsonb_build_array(v_expected_identity_section)
           OR jsonb_typeof(v_source.snapshot_payload->'canonical_sources') IS DISTINCT FROM 'object'
           OR EXISTS (
                SELECT 1 FROM jsonb_each(v_source.snapshot_payload->'canonical_sources') source_value
                 WHERE source_value.value <> '[]'::jsonb
           ) THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_SOURCE_SNAPSHOT_NOT_IDENTITY_ONLY_OR_CURRENT' USING ERRCODE='55000';
        END IF;
        IF v_disclosure.audience_class NOT IN ('ALLOCATOR','REGULATOR','INDEPENDENT_AUDITOR','MANAGEMENT_REPRESENTATIVE','INTERNAL_USER')
           OR v_disclosure.disclosure_sha256 !~ '^[0-9a-f]{64}$'
           OR v_disclosure.policy_version <> 'PTL-DISCLOSURE-2026.1'
           OR v_disclosure.disclosure_payload->'disclosure'->>'policy_version' <> 'PTL-DISCLOSURE-2026.1'
           OR v_disclosure.disclosure_payload->'disclosure'->>'audience_class' <> v_disclosure.audience_class
           OR v_disclosure.disclosure_payload->'disclosure'->>'purpose_code' <> v_disclosure.purpose_code
           OR jsonb_typeof(v_disclosure.permitted_fields) <> 'array'
           OR NOT (v_disclosure.permitted_fields @> '["display_name"]'::jsonb)
           OR EXISTS (
                SELECT 1 FROM jsonb_array_elements_text(v_disclosure.permitted_fields) field_name
                 WHERE field_name NOT IN ('display_name','legal_name','jurisdiction','website_url','description')
           ) THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_DISCLOSURE_SCOPE_INVALID' USING ERRCODE='55000';
        END IF;
        SELECT
            count(*) FILTER (WHERE a.approval_stage='INSTITUTIONAL_ATTESTATION' AND a.decision='APPROVED'),
            count(*) FILTER (WHERE a.approval_stage='TTL_PUBLICATION_APPROVAL' AND a.decision='APPROVED'),
            count(DISTINCT a.actor_user_id),
            count(*) FILTER (WHERE a.actor_user_id=v_publication.created_by_user_id)
          INTO v_stage_one_count, v_stage_two_count, v_approver_count, v_creator_approval_count
          FROM public.ttl_ptl_publication_approvals_v2 a
         WHERE a.workspace_id=p_workspace_id
           AND a.publication_id=p_publication_id
           AND a.publication_version=v_publication.publication_version
           AND a.disclosure_snapshot_id=v_disclosure.snapshot_id
           AND a.disclosure_sha256=v_disclosure.disclosure_sha256;
        IF v_stage_one_count <> 1 OR v_stage_two_count <> 1 OR v_approver_count <> 2 OR v_creator_approval_count <> 0 THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_REQUIRES_TWO_DISTINCT_APPROVED_STAGES_BOUND_TO_CURRENT_DISCLOSURE' USING ERRCODE='55000';
        END IF;

        SELECT r.previous_publication_id INTO v_previous_publication_id
          FROM public.ttl_ptl_publication_revision_links_v2 r
         WHERE r.workspace_id=p_workspace_id AND r.new_publication_id=p_publication_id;
        IF v_previous_publication_id IS NOT NULL THEN
            SELECT p.lifecycle_state INTO v_previous_state
              FROM public.ttl_ptl_publications_v2 p
             WHERE p.workspace_id=p_workspace_id AND p.publication_id=v_previous_publication_id
             FOR UPDATE;
            IF FOUND AND v_previous_state='PUBLISHED' THEN
                UPDATE public.ttl_ptl_publications_v2
                   SET lifecycle_state='SUPERSEDED', updated_by_user_id=p_actor_user_id, updated_at=v_now
                 WHERE workspace_id=p_workspace_id AND publication_id=v_previous_publication_id
                   AND lifecycle_state='PUBLISHED';
                IF FOUND THEN v_superseded_publication_id := v_previous_publication_id; END IF;
            END IF;
        END IF;
        v_new_state := 'PUBLISHED';

    ELSIF v_transition = 'SUSPEND' THEN
        IF v_publication.lifecycle_state NOT IN ('PUBLISHED','UNDER_REVALIDATION') THEN
            RAISE EXCEPTION 'PTL_SUSPEND_REQUIRES_PUBLISHED_OR_UNDER_REVALIDATION_STATE' USING ERRCODE='55000';
        END IF;
        v_new_state := 'SUSPENDED';

    ELSIF v_transition = 'WITHDRAW' THEN
        IF v_publication.lifecycle_state NOT IN ('DRAFT','DISCLOSURE_REVIEW','APPROVAL','PUBLISHED','UNDER_REVALIDATION','SUSPENDED') THEN
            RAISE EXCEPTION 'PTL_WITHDRAW_NOT_ALLOWED_FROM_CURRENT_STATE' USING ERRCODE='55000';
        END IF;
        v_new_state := 'WITHDRAWN';

    ELSIF v_transition = 'BEGIN_REVALIDATION' THEN
        IF v_publication.lifecycle_state <> 'PUBLISHED' THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_REQUIRES_PUBLISHED_STATE' USING ERRCODE='55000';
        END IF;
        IF v_publication.valid_to IS NOT NULL AND v_publication.valid_to <= v_now THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_VALIDITY_ALREADY_EXPIRED_USE_EXPIRE' USING ERRCODE='55000';
        END IF;
        v_new_state := 'UNDER_REVALIDATION';

    ELSIF v_transition IN ('REVALIDATION_PASS','REVALIDATION_FAIL') THEN
        IF v_publication.lifecycle_state <> 'UNDER_REVALIDATION' THEN
            RAISE EXCEPTION 'PTL_REVALIDATION_RESULT_REQUIRES_UNDER_REVALIDATION_STATE' USING ERRCODE='55000';
        END IF;
        IF v_transition='REVALIDATION_FAIL' THEN
            v_new_state := 'SUSPENDED';
        ELSE
            IF v_publication.valid_to IS NOT NULL AND v_publication.valid_to <= v_now THEN
                RAISE EXCEPTION 'PTL_REVALIDATION_PASS_CANNOT_EXTEND_EXPIRED_PUBLICATION' USING ERRCODE='55000';
            END IF;
            IF v_publication.valid_from IS NOT NULL AND v_publication.valid_from > v_now THEN
                RAISE EXCEPTION 'PTL_REVALIDATION_PASS_BEFORE_VALID_FROM' USING ERRCODE='55000';
            END IF;
            SELECT s.* INTO v_subject
              FROM public.ttl_ptl_subjects_v2 s
             WHERE s.workspace_id=p_workspace_id AND s.subject_id=v_publication.subject_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'PTL_REVALIDATION_SUBJECT_NOT_FOUND' USING ERRCODE='P0002';
            END IF;
            IF v_subject.profile_status <> 'ACTIVE'
               OR v_publication.source_profile_version IS DISTINCT FROM v_subject.version THEN
                RAISE EXCEPTION 'PTL_REVALIDATION_PASS_SOURCE_PROFILE_NOT_CURRENT_AND_ACTIVE' USING ERRCODE='55000';
            END IF;
            SELECT d.* INTO v_disclosure
              FROM public.ttl_ptl_publication_disclosure_snapshots_v2 d
             WHERE d.workspace_id=p_workspace_id AND d.publication_id=p_publication_id
               AND d.publication_version=v_publication.publication_version
               AND d.audience_class=v_publication.audience_class
               AND d.purpose_code=v_publication.purpose_code;
            IF NOT FOUND THEN RAISE EXCEPTION 'PTL_REVALIDATION_DISCLOSURE_SNAPSHOT_MISSING' USING ERRCODE='55000'; END IF;
            SELECT s.* INTO v_source
              FROM public.ttl_ptl_publication_snapshots_v2 s
             WHERE s.workspace_id=p_workspace_id AND s.publication_id=p_publication_id
               AND s.publication_version=v_publication.publication_version
               AND s.snapshot_id=v_disclosure.source_snapshot_id
               AND s.snapshot_sha256=v_disclosure.source_snapshot_sha256
               AND s.snapshot_kind='DRAFT_PREVIEW';
            IF NOT FOUND THEN
                RAISE EXCEPTION 'PTL_REVALIDATION_SOURCE_SNAPSHOT_REFERENCE_MISSING' USING ERRCODE='55000';
            END IF;
            IF v_source.snapshot_sha256 !~ '^[0-9a-f]{64}$' THEN
                RAISE EXCEPTION 'PTL_REVALIDATION_SOURCE_SNAPSHOT_HASH_INVALID' USING ERRCODE='55000';
            END IF;
            v_expected_identity_section := CASE WHEN v_subject.subject_type='STRATEGY' THEN 'strategy_identity' ELSE 'institutional_identity' END;
            IF v_source.snapshot_payload->'scope'->>'profile_version' IS DISTINCT FROM v_publication.source_profile_version::text
               OR v_source.snapshot_payload->'scope'->>'subject_status' IS DISTINCT FROM 'ACTIVE'
               OR v_source.snapshot_payload->'scope'->'included_sections' IS DISTINCT FROM jsonb_build_array(v_expected_identity_section)
               OR v_source.snapshot_payload->'scope'->'section_order' IS DISTINCT FROM jsonb_build_array(v_expected_identity_section)
               OR jsonb_typeof(v_source.snapshot_payload->'canonical_sources') IS DISTINCT FROM 'object'
               OR EXISTS (
                    SELECT 1 FROM jsonb_each(v_source.snapshot_payload->'canonical_sources') source_value
                     WHERE source_value.value <> '[]'::jsonb
               ) THEN
                RAISE EXCEPTION 'PTL_REVALIDATION_SOURCE_SNAPSHOT_NOT_IDENTITY_ONLY_OR_CURRENT' USING ERRCODE='55000';
            END IF;
            IF v_disclosure.policy_version <> 'PTL-DISCLOSURE-2026.1'
               OR v_disclosure.disclosure_payload->'disclosure'->>'policy_version' <> 'PTL-DISCLOSURE-2026.1'
               OR v_disclosure.disclosure_payload->'disclosure'->>'audience_class' <> v_disclosure.audience_class
               OR v_disclosure.disclosure_payload->'disclosure'->>'purpose_code' <> v_disclosure.purpose_code
               OR jsonb_typeof(v_disclosure.permitted_fields) <> 'array'
               OR NOT (v_disclosure.permitted_fields @> '["display_name"]'::jsonb)
               OR EXISTS (
                    SELECT 1 FROM jsonb_array_elements_text(v_disclosure.permitted_fields) field_name
                     WHERE field_name NOT IN ('display_name','legal_name','jurisdiction','website_url','description')
               ) THEN
                RAISE EXCEPTION 'PTL_REVALIDATION_DISCLOSURE_SCOPE_INVALID' USING ERRCODE='55000';
            END IF;
            SELECT
                count(*) FILTER (WHERE a.approval_stage='INSTITUTIONAL_ATTESTATION' AND a.decision='APPROVED'),
                count(*) FILTER (WHERE a.approval_stage='TTL_PUBLICATION_APPROVAL' AND a.decision='APPROVED'),
                count(DISTINCT a.actor_user_id),
                count(*) FILTER (WHERE a.actor_user_id=v_publication.created_by_user_id)
              INTO v_stage_one_count, v_stage_two_count, v_approver_count, v_creator_approval_count
              FROM public.ttl_ptl_publication_approvals_v2 a
             WHERE a.workspace_id=p_workspace_id AND a.publication_id=p_publication_id
               AND a.publication_version=v_publication.publication_version
               AND a.disclosure_snapshot_id=v_disclosure.snapshot_id
               AND a.disclosure_sha256=v_disclosure.disclosure_sha256;
            IF v_stage_one_count <> 1 OR v_stage_two_count <> 1 OR v_approver_count <> 2 OR v_creator_approval_count <> 0 THEN
                RAISE EXCEPTION 'PTL_REVALIDATION_PASS_REQUIRES_ORIGINAL_DISTINCT_APPROVALS' USING ERRCODE='55000';
            END IF;
            v_new_state := 'PUBLISHED';
        END IF;

    ELSIF v_transition = 'EXPIRE' THEN
        IF v_publication.lifecycle_state NOT IN ('PUBLISHED','UNDER_REVALIDATION','SUSPENDED') THEN
            RAISE EXCEPTION 'PTL_EXPIRE_REQUIRES_PUBLISHED_OR_PROTECTIVE_STATE' USING ERRCODE='55000';
        END IF;
        IF v_publication.valid_to IS NULL OR v_publication.valid_to > v_now THEN
            RAISE EXCEPTION 'PTL_PUBLICATION_NOT_YET_EXPIRED' USING ERRCODE='55000';
        END IF;
        v_new_state := 'EXPIRED';

    ELSE
        RAISE EXCEPTION 'PTL_PUBLICATION_TRANSITION_UNSUPPORTED: %', v_transition USING ERRCODE='22023';
    END IF;

    UPDATE public.ttl_ptl_publications_v2 p
       SET lifecycle_state=v_new_state,
           audience_class=CASE WHEN v_transition='PUBLISH' THEN v_disclosure.audience_class ELSE p.audience_class END,
           purpose_code=CASE WHEN v_transition='PUBLISH' THEN v_disclosure.purpose_code ELSE p.purpose_code END,
           valid_from=CASE WHEN v_transition='PUBLISH' THEN p_valid_from ELSE p.valid_from END,
           valid_to=CASE WHEN v_transition='PUBLISH' THEN p_valid_to ELSE p.valid_to END,
           published_at=CASE WHEN v_transition='PUBLISH' THEN v_now ELSE p.published_at END,
           updated_by_user_id=p_actor_user_id,
           updated_at=v_now
     WHERE p.workspace_id=p_workspace_id AND p.publication_id=p_publication_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'PTL_PUBLICATION_TRANSITION_UPDATE_FAILED' USING ERRCODE='40001'; END IF;

    RETURN jsonb_build_object(
        'publication_id', p_publication_id,
        'workspace_id', p_workspace_id,
        'previous_lifecycle_state', v_publication.lifecycle_state,
        'lifecycle_state', v_new_state,
        'publication_version', v_publication.publication_version,
        'superseded_publication_id', v_superseded_publication_id,
        'updated_at', v_now
    );
END;
$ptl_publication_transition$;

ALTER FUNCTION public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)
    OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text) FROM ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text) TO ttl_app_runtime;
COMMENT ON FUNCTION public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text) IS
    'Branch-bound PTL publication lifecycle transition. Requires verified ttl.workspace_id/ttl.user_id context, active verified membership, current disclosure/approval evidence and explicit transition rules. Application appends the immutable hash-chained governance event in the same transaction.';
COMMIT;
SELECT 'PTL_PUBLICATION_TRANSITION_FUNCTION_INSTALLED' AS installation_result,
       current_database() AS database_name, current_setting('neon.branch_id',true) AS branch_id;
