BEGIN READ ONLY;

-- TTL PTL Governance Schema & Immutability Repair 1.0.0
-- READ-ONLY POSTCHECK. Run after 002 commits, against the isolated acceptance branch br-round-dust-al1pfdjf.

DO $ptl_gov_postcheck$
DECLARE
    v_name text;
    v_owner text;
    v_rls boolean;
    v_force_rls boolean;
    v_trigger_count integer;
    v_constraint_count integer;
    v_function oid;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_WRONG_DATABASE';
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_WRONG_ROLE';
    END IF;

    FOR v_name IN
        SELECT x.table_name FROM (VALUES
            ('ttl_ptl_publication_disclosure_snapshots_v2'),
            ('ttl_ptl_publication_approvals_v2'),
            ('ttl_ptl_publication_revision_links_v2'),
            ('ttl_ptl_recipient_grants_v2'),
            ('ttl_ptl_recipient_grant_events_v2'),
            ('ttl_ptl_publication_governance_events_v2'),
            ('ttl_ptl_recipient_access_events_v2')
        ) AS x(table_name)
    LOOP
        SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity
          INTO v_owner, v_rls, v_force_rls
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relname = v_name AND c.relkind = 'r';
        IF NOT FOUND OR v_owner <> 'neondb_owner' OR v_rls IS NOT TRUE OR v_force_rls IS NOT TRUE THEN
            RAISE EXCEPTION 'PTL_GOV_POSTCHECK_TABLE_OWNER_OR_RLS_INVALID: %', v_name;
        END IF;
        IF NOT pg_catalog.has_table_privilege('ttl_app_runtime', 'public.' || v_name, 'SELECT') THEN
            RAISE EXCEPTION 'PTL_GOV_POSTCHECK_RUNTIME_SELECT_MISSING: %', v_name;
        END IF;
        IF pg_catalog.has_table_privilege('ttl_app_runtime', 'public.' || v_name, 'UPDATE')
           OR pg_catalog.has_any_column_privilege('ttl_app_runtime', 'public.' || v_name, 'UPDATE')
           OR pg_catalog.has_table_privilege('ttl_app_runtime', 'public.' || v_name, 'DELETE')
           OR pg_catalog.has_table_privilege('ttl_app_runtime', 'public.' || v_name, 'TRUNCATE') THEN
            RAISE EXCEPTION 'PTL_GOV_POSTCHECK_RUNTIME_MUTATION_PRIVILEGE_UNEXPECTED: %', v_name;
        END IF;
        IF EXISTS (
            SELECT 1
            FROM pg_catalog.pg_class c
            CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(c.relacl, pg_catalog.acldefault('r', c.relowner))) a
            WHERE c.oid = pg_catalog.to_regclass('public.' || v_name)
              AND a.grantee = 0
        ) THEN
            RAISE EXCEPTION 'PTL_GOV_POSTCHECK_PUBLIC_TABLE_GRANT_PRESENT: %', v_name;
        END IF;
    -- Verify the complete ORM constraint inventory (primary keys, foreign keys, uniques and checks).
    SELECT count(*) INTO v_constraint_count
    FROM pg_catalog.pg_constraint c
    JOIN pg_catalog.pg_class t ON t.oid=c.conrelid
    JOIN pg_catalog.pg_namespace n ON n.oid=t.relnamespace
    JOIN (VALUES
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'ttl_ptl_publication_disclosure_snapshots_v2_pkey'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'fk_ttl_ptl08_disclosure_publication_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'fk_ttl_ptl08_disclosure_source_snapshot_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'uq_ttl_ptl08_disclosure_workspace_id_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'uq_ttl_ptl08_disclosure_hash_ref_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'uq_ttl_ptl08_disclosure_policy_scope_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'ck_ttl_ptl08_disclosure_version_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'ck_ttl_ptl08_disclosure_source_hash_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'ck_ttl_ptl08_disclosure_hash_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'ck_ttl_ptl08_disclosure_audience_purpose_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'fk_ttl_ptl08_disclosure_workspace_v2'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'fk_ttl_ptl08_disclosure_creator_v2'),
            ('ttl_ptl_publication_approvals_v2', 'ttl_ptl_publication_approvals_v2_pkey'),
            ('ttl_ptl_publication_approvals_v2', 'fk_ttl_ptl08_approval_publication_v2'),
            ('ttl_ptl_publication_approvals_v2', 'fk_ttl_ptl08_approval_snapshot_hash_v2'),
            ('ttl_ptl_publication_approvals_v2', 'uq_ttl_ptl08_approval_stage_snapshot_v2'),
            ('ttl_ptl_publication_approvals_v2', 'ck_ttl_ptl08_approval_stage_v2'),
            ('ttl_ptl_publication_approvals_v2', 'ck_ttl_ptl08_approval_decision_v2'),
            ('ttl_ptl_publication_approvals_v2', 'ck_ttl_ptl08_approval_version_v2'),
            ('ttl_ptl_publication_approvals_v2', 'ck_ttl_ptl08_approval_hash_v2'),
            ('ttl_ptl_publication_approvals_v2', 'ck_ttl_ptl08_rejection_reason_v2'),
            ('ttl_ptl_publication_approvals_v2', 'fk_ttl_ptl08_approval_workspace_v2'),
            ('ttl_ptl_publication_approvals_v2', 'fk_ttl_ptl08_approval_actor_v2'),
            ('ttl_ptl_publication_revision_links_v2', 'ttl_ptl_publication_revision_links_v2_pkey'),
            ('ttl_ptl_publication_revision_links_v2', 'fk_ttl_ptl08_revision_new_publication_v2'),
            ('ttl_ptl_publication_revision_links_v2', 'fk_ttl_ptl08_revision_previous_publication_v2'),
            ('ttl_ptl_publication_revision_links_v2', 'uq_ttl_ptl08_revision_new_v2'),
            ('ttl_ptl_publication_revision_links_v2', 'uq_ttl_ptl08_revision_previous_v2'),
            ('ttl_ptl_publication_revision_links_v2', 'ck_ttl_ptl08_revision_distinct_v2'),
            ('ttl_ptl_publication_revision_links_v2', 'fk_ttl_ptl08_revision_workspace_v2'),
            ('ttl_ptl_publication_revision_links_v2', 'fk_ttl_ptl08_revision_creator_v2'),
            ('ttl_ptl_recipient_grants_v2', 'ttl_ptl_recipient_grants_v2_pkey'),
            ('ttl_ptl_recipient_grants_v2', 'fk_ttl_ptl08_grant_publication_v2'),
            ('ttl_ptl_recipient_grants_v2', 'fk_ttl_ptl08_grant_snapshot_hash_v2'),
            ('ttl_ptl_recipient_grants_v2', 'uq_ttl_ptl08_grant_workspace_id_v2'),
            ('ttl_ptl_recipient_grants_v2', 'ttl_ptl_recipient_grants_v2_token_sha256_key'),
            ('ttl_ptl_recipient_grants_v2', 'ck_ttl_ptl08_grant_version_v2'),
            ('ttl_ptl_recipient_grants_v2', 'ck_ttl_ptl08_grant_disclosure_hash_v2'),
            ('ttl_ptl_recipient_grants_v2', 'ck_ttl_ptl08_grant_recipient_hash_v2'),
            ('ttl_ptl_recipient_grants_v2', 'ck_ttl_ptl08_grant_token_hash_v2'),
            ('ttl_ptl_recipient_grants_v2', 'ck_ttl_ptl08_grant_audience_purpose_v2'),
            ('ttl_ptl_recipient_grants_v2', 'fk_ttl_ptl08_grant_workspace_v2'),
            ('ttl_ptl_recipient_grants_v2', 'fk_ttl_ptl08_grant_issuer_v2'),
            ('ttl_ptl_recipient_grant_events_v2', 'ttl_ptl_recipient_grant_events_v2_pkey'),
            ('ttl_ptl_recipient_grant_events_v2', 'fk_ttl_ptl08_grant_event_grant_v2'),
            ('ttl_ptl_recipient_grant_events_v2', 'uq_ttl_ptl08_grant_event_type_v2'),
            ('ttl_ptl_recipient_grant_events_v2', 'ck_ttl_ptl08_grant_event_type_v2'),
            ('ttl_ptl_recipient_grant_events_v2', 'ck_ttl_ptl08_grant_event_reason_v2'),
            ('ttl_ptl_recipient_grant_events_v2', 'fk_ttl_ptl08_grant_event_workspace_v2'),
            ('ttl_ptl_recipient_grant_events_v2', 'fk_ttl_ptl08_grant_event_actor_v2'),
            ('ttl_ptl_publication_governance_events_v2', 'ttl_ptl_publication_governance_events_v2_pkey'),
            ('ttl_ptl_publication_governance_events_v2', 'fk_ttl_ptl08_event_publication_v2'),
            ('ttl_ptl_publication_governance_events_v2', 'fk_ttl_ptl08_event_snapshot_v2'),
            ('ttl_ptl_publication_governance_events_v2', 'fk_ttl_ptl08_event_grant_v2'),
            ('ttl_ptl_publication_governance_events_v2', 'uq_ttl_ptl08_event_sequence_v2'),
            ('ttl_ptl_publication_governance_events_v2', 'ck_ttl_ptl08_event_sequence_v2'),
            ('ttl_ptl_publication_governance_events_v2', 'ck_ttl_ptl08_event_hash_v2'),
            ('ttl_ptl_publication_governance_events_v2', 'ck_ttl_ptl08_event_previous_hash_v2'),
            ('ttl_ptl_publication_governance_events_v2', 'fk_ttl_ptl08_event_workspace_v2'),
            ('ttl_ptl_publication_governance_events_v2', 'fk_ttl_ptl08_event_actor_v2'),
            ('ttl_ptl_recipient_access_events_v2', 'ttl_ptl_recipient_access_events_v2_pkey'),
            ('ttl_ptl_recipient_access_events_v2', 'fk_ttl_ptl09_access_publication_v2'),
            ('ttl_ptl_recipient_access_events_v2', 'fk_ttl_ptl09_access_grant_v2'),
            ('ttl_ptl_recipient_access_events_v2', 'fk_ttl_ptl09_access_snapshot_v2'),
            ('ttl_ptl_recipient_access_events_v2', 'ck_ttl_ptl09_access_publication_version_v2'),
            ('ttl_ptl_recipient_access_events_v2', 'ck_ttl_ptl09_access_recipient_hash_v2'),
            ('ttl_ptl_recipient_access_events_v2', 'ck_ttl_ptl09_access_audience_purpose_v2'),
            ('ttl_ptl_recipient_access_events_v2', 'fk_ttl_ptl09_access_workspace_v2')
    ) AS expected(table_name, constraint_name)
      ON expected.table_name=t.relname AND expected.constraint_name=c.conname
    WHERE n.nspname='public' AND c.convalidated IS TRUE;
    IF v_constraint_count <> 68 THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_EXPECTED_68_VALIDATED_ORM_CONSTRAINTS: got %', v_constraint_count;
    END IF;

    -- Verify all non-constraint ORM indexes exist and are valid.
    IF (SELECT count(*) FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class ix ON ix.oid=i.indexrelid
        JOIN pg_catalog.pg_class t ON t.oid=i.indrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND i.indisvalid IS TRUE AND ix.relname IN (
            'ix_ttl_ptl08_disclosure_publication_v2',
            'ix_ttl_ptl08_approvals_publication_v2',
            'ix_ttl_ptl08_grants_publication_v2',
            'ix_ttl_ptl08_events_publication_v2',
            'ix_ttl_ptl09_access_workspace_publication_time_v2',
            'ix_ttl_ptl09_access_workspace_grant_time_v2'
        )) <> 6 THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_ORM_INDEX_INVENTORY_INVALID';
    END IF;

    -- Runtime gets INSERT on the six service-written tables, only at the exact ORM insert columns.
    IF pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_publication_disclosure_snapshots_v2', 'INSERT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_publication_approvals_v2', 'INSERT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_publication_revision_links_v2', 'INSERT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_recipient_grants_v2', 'INSERT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_recipient_grant_events_v2', 'INSERT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_publication_governance_events_v2', 'INSERT') THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_RUNTIME_TABLE_LEVEL_INSERT_MUST_REMAIN_FALSE';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM (VALUES
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'snapshot_id'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'workspace_id'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'publication_id'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'publication_version'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'source_snapshot_id'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'source_snapshot_sha256'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'audience_class'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'purpose_code'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'policy_version'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'permitted_fields'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'redacted_fields'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'disclosure_payload'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'disclosure_sha256'),
            ('ttl_ptl_publication_disclosure_snapshots_v2', 'created_by_user_id'),
            ('ttl_ptl_publication_approvals_v2', 'approval_id'),
            ('ttl_ptl_publication_approvals_v2', 'workspace_id'),
            ('ttl_ptl_publication_approvals_v2', 'publication_id'),
            ('ttl_ptl_publication_approvals_v2', 'publication_version'),
            ('ttl_ptl_publication_approvals_v2', 'disclosure_snapshot_id'),
            ('ttl_ptl_publication_approvals_v2', 'disclosure_sha256'),
            ('ttl_ptl_publication_approvals_v2', 'approval_stage'),
            ('ttl_ptl_publication_approvals_v2', 'decision'),
            ('ttl_ptl_publication_approvals_v2', 'decision_reason'),
            ('ttl_ptl_publication_approvals_v2', 'actor_user_id'),
            ('ttl_ptl_publication_revision_links_v2', 'revision_id'),
            ('ttl_ptl_publication_revision_links_v2', 'workspace_id'),
            ('ttl_ptl_publication_revision_links_v2', 'new_publication_id'),
            ('ttl_ptl_publication_revision_links_v2', 'previous_publication_id'),
            ('ttl_ptl_publication_revision_links_v2', 'revision_reason'),
            ('ttl_ptl_publication_revision_links_v2', 'created_by_user_id'),
            ('ttl_ptl_recipient_grants_v2', 'grant_id'),
            ('ttl_ptl_recipient_grants_v2', 'workspace_id'),
            ('ttl_ptl_recipient_grants_v2', 'publication_id'),
            ('ttl_ptl_recipient_grants_v2', 'publication_version'),
            ('ttl_ptl_recipient_grants_v2', 'disclosure_snapshot_id'),
            ('ttl_ptl_recipient_grants_v2', 'disclosure_sha256'),
            ('ttl_ptl_recipient_grants_v2', 'audience_class'),
            ('ttl_ptl_recipient_grants_v2', 'purpose_code'),
            ('ttl_ptl_recipient_grants_v2', 'recipient_reference_sha256'),
            ('ttl_ptl_recipient_grants_v2', 'token_sha256'),
            ('ttl_ptl_recipient_grants_v2', 'issued_by_user_id'),
            ('ttl_ptl_recipient_grants_v2', 'expires_at'),
            ('ttl_ptl_recipient_grant_events_v2', 'event_id'),
            ('ttl_ptl_recipient_grant_events_v2', 'workspace_id'),
            ('ttl_ptl_recipient_grant_events_v2', 'grant_id'),
            ('ttl_ptl_recipient_grant_events_v2', 'event_type'),
            ('ttl_ptl_recipient_grant_events_v2', 'reason'),
            ('ttl_ptl_recipient_grant_events_v2', 'actor_user_id'),
            ('ttl_ptl_publication_governance_events_v2', 'event_id'),
            ('ttl_ptl_publication_governance_events_v2', 'workspace_id'),
            ('ttl_ptl_publication_governance_events_v2', 'publication_id'),
            ('ttl_ptl_publication_governance_events_v2', 'event_sequence'),
            ('ttl_ptl_publication_governance_events_v2', 'event_type'),
            ('ttl_ptl_publication_governance_events_v2', 'actor_user_id'),
            ('ttl_ptl_publication_governance_events_v2', 'disclosure_snapshot_id'),
            ('ttl_ptl_publication_governance_events_v2', 'recipient_grant_id'),
            ('ttl_ptl_publication_governance_events_v2', 'event_payload'),
            ('ttl_ptl_publication_governance_events_v2', 'previous_event_sha256'),
            ('ttl_ptl_publication_governance_events_v2', 'event_sha256')
        ) AS expected(table_name, column_name)
        WHERE NOT pg_catalog.has_column_privilege(
            'ttl_app_runtime', 'public.' || expected.table_name, expected.column_name, 'INSERT'
        )
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_REQUIRED_COLUMN_INSERT_GRANTS_MISSING';
    END IF;
    IF pg_catalog.has_any_column_privilege('ttl_app_runtime', 'public.ttl_ptl_recipient_access_events_v2', 'INSERT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_recipient_access_events_v2', 'INSERT') THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_RECIPIENT_ACCESS_DIRECT_INSERT_MUST_REMAIN_DENIED';
    END IF;

    -- All six service-write tables need workspace-scope and restrictive actor-insert policies.
    IF (SELECT count(*) FROM pg_catalog.pg_policies
        WHERE schemaname='public' AND tablename IN (
            'ttl_ptl_publication_disclosure_snapshots_v2',
            'ttl_ptl_publication_approvals_v2',
            'ttl_ptl_publication_revision_links_v2',
            'ttl_ptl_recipient_grants_v2',
            'ttl_ptl_recipient_grant_events_v2',
            'ttl_ptl_publication_governance_events_v2'
        ) AND permissive='PERMISSIVE' AND cmd='ALL'
          AND qual ILIKE '%ttl.workspace_id%' AND with_check ILIKE '%ttl.workspace_id%') <> 6 THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_WORKSPACE_SCOPE_POLICIES_INVALID';
    END IF;
    IF (SELECT count(*) FROM pg_catalog.pg_policies
        WHERE schemaname='public' AND tablename IN (
            'ttl_ptl_publication_disclosure_snapshots_v2',
            'ttl_ptl_publication_approvals_v2',
            'ttl_ptl_publication_revision_links_v2',
            'ttl_ptl_recipient_grants_v2',
            'ttl_ptl_recipient_grant_events_v2',
            'ttl_ptl_publication_governance_events_v2'
        ) AND permissive='RESTRICTIVE' AND cmd='INSERT'
          AND with_check ILIKE '%ttl.user_id%') <> 6 THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_ACTOR_RESTRICTIVE_POLICIES_INVALID';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_policies
        WHERE schemaname='public' AND tablename='ttl_ptl_recipient_access_events_v2'
          AND cmd='SELECT' AND qual ILIKE '%ttl.workspace_id%'
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_RECIPIENT_ACCESS_SELECT_POLICY_MISSING';
    END IF;

    -- Exactly fourteen guards: UPDATE/DELETE row trigger plus TRUNCATE statement trigger per table.
    SELECT count(*) INTO v_trigger_count
      FROM pg_catalog.pg_trigger t
      JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
      JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND NOT t.tgisinternal
       AND t.tgfoid=pg_catalog.to_regprocedure('public.ttl_ptl08_reject_mutation_v2()')
       AND c.relname IN (
            'ttl_ptl_publication_disclosure_snapshots_v2',
            'ttl_ptl_publication_approvals_v2',
            'ttl_ptl_publication_revision_links_v2',
            'ttl_ptl_recipient_grants_v2',
            'ttl_ptl_recipient_grant_events_v2',
            'ttl_ptl_publication_governance_events_v2',
            'ttl_ptl_recipient_access_events_v2'
       ) AND t.tgenabled='O';
    IF v_trigger_count <> 14 THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_IMMUTABILITY_TRIGGER_COUNT_INVALID: expected 14, got %', v_trigger_count;
    END IF;

    v_function := pg_catalog.to_regprocedure('public.ttl_ptl08_reject_mutation_v2()');
    IF v_function IS NULL
       OR NOT EXISTS (
            SELECT 1 FROM pg_catalog.pg_proc p
            WHERE p.oid=v_function
              AND p.prorettype='pg_catalog.trigger'::regtype
              AND p.prosecdef IS FALSE
              AND pg_catalog.pg_get_userbyid(p.proowner)='neondb_owner'
              AND array_to_string(p.proconfig, ',') ILIKE '%search_path=pg_catalog%'
       ) THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_IMMUTABILITY_FUNCTION_CONTRACT_INVALID';
    END IF;
    IF pg_catalog.has_function_privilege('ttl_app_runtime', v_function, 'EXECUTE') THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_RUNTIME_MUST_NOT_DIRECTLY_EXECUTE_TRIGGER_FUNCTION';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_proc p
        CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) a
        WHERE p.oid=v_function AND a.grantee=0 AND a.privilege_type='EXECUTE'
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_POSTCHECK_PUBLIC_TRIGGER_FUNCTION_EXECUTE_PRESENT';
    END IF;

    RAISE NOTICE 'PTL_GOV_POSTCHECK_PASS: seven tables, RLS, workspace policies, actor restrictions, runtime grants and append-only guards verified';
END;
$ptl_gov_postcheck$;

-- Compact catalog evidence for retention with the deployment record.
SELECT c.relname AS table_name,
       pg_catalog.pg_get_userbyid(c.relowner) AS table_owner,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced,
       (SELECT count(*) FROM pg_catalog.pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal) AS non_internal_trigger_count,
       pg_catalog.has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
    'ttl_ptl_publication_disclosure_snapshots_v2',
    'ttl_ptl_publication_approvals_v2',
    'ttl_ptl_publication_revision_links_v2',
    'ttl_ptl_recipient_grants_v2',
    'ttl_ptl_recipient_grant_events_v2',
    'ttl_ptl_publication_governance_events_v2',
    'ttl_ptl_recipient_access_events_v2'
  )
ORDER BY c.relname;

SELECT p.oid::regprocedure::text AS function_signature,
       pg_catalog.pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       pg_catalog.has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE') AS runtime_can_execute
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.oid=pg_catalog.to_regprocedure('public.ttl_ptl08_reject_mutation_v2()');

SELECT pg_catalog.to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NOT NULL
       AS recipient_resolver_present,
       'Recipient resolver is a separate dependency and is not installed/replaced by this package.' AS resolver_scope;

COMMIT;
