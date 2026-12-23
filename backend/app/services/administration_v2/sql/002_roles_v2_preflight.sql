-- Batch 3 Roles V2 preflight. Read-only; stop on any exception.
DO $batch3_preflight$
DECLARE
    required_name text;
    template jsonb;
    version_row_id bigint;
    existing_access text;
    grant_rows integer;
    expected_type record;
    profile_row_id bigint;
BEGIN
    FOREACH required_name IN ARRAY ARRAY[
        'workspace_access_profiles',
        'workspace_access_profile_versions',
        'workspace_access_profile_domain_grants',
        'workspace_member_access_assignments',
        'workspace_domain_access_grants',
        'workspace_elevated_permission_grants',
        'workspace_access_scope_assignments'
    ] LOOP
        IF to_regclass('public.' || required_name) IS NULL THEN
            RAISE EXCEPTION 'Batch 3 preflight failed: required table public.% is missing. Complete Batch 1 first.', required_name;
        END IF;
    END LOOP;

    FOR expected_type IN
        SELECT * FROM (VALUES
            ('workspace_access_profiles','archived_at','timestamp with time zone'),
            ('workspace_access_profiles','archived_by_user_id','integer'),
            ('workspace_access_profiles','archive_reason','text'),
            ('workspace_access_profile_versions','published_by_user_id','integer'),
            ('workspace_access_profile_versions','retired_at','timestamp with time zone'),
            ('workspace_access_profile_versions','retired_by_user_id','integer'),
            ('workspace_access_profile_versions','retired_reason','text')
        ) AS expected(table_name,column_name,data_type)
    LOOP
        IF EXISTS (
            SELECT 1 FROM information_schema.columns c
            WHERE c.table_schema='public'
              AND c.table_name=expected_type.table_name
              AND c.column_name=expected_type.column_name
              AND c.data_type <> expected_type.data_type
        ) THEN
            RAISE EXCEPTION 'Batch 3 preflight failed: %.% exists with an incompatible type (expected %).', expected_type.table_name, expected_type.column_name, expected_type.data_type;
        END IF;
    END LOOP;

    FOR template IN SELECT value FROM jsonb_array_elements($profiles$[{"profile_code":"workspace_owner","profile_key":"system-profile-workspace_owner","name":"Workspace Owner","description":"Workspace governance baseline. Administration is Operating; other domains are Read-only. Canonical domain controls and independent review remain mandatory.","version_key":"system-profile-version-workspace_owner-v1","content_hash":"713051c8342ee593212dc9b7395402be45841bdff37803fc36c6f95b2d2c1c9d","domain_access":{"dashboard":"read_only","evidence_acquisition":"read_only","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"operating"}},{"profile_code":"workspace_administrator","profile_key":"system-profile-workspace_administrator","name":"Workspace Administrator","description":"Delegated workspace administration baseline. Does not confer ownership, verification authority or unrestricted domain access.","version_key":"system-profile-version-workspace_administrator-v1","content_hash":"43d33302da7259f7474e0c1134e57cb5c21003f4785c6d32f33f35dc8c19a5f7","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"no_access","claim_operations":"no_access","market_environment":"no_access","trust_intelligence":"no_access","iis":"no_access","public_trust_layer":"no_access","administration":"operating"}},{"profile_code":"domain_operator","profile_key":"system-profile-domain_operator","name":"Domain Operator","description":"Illustrative fund-operations baseline. Operating access is limited to acquisition, evidence metadata and claim preparation; no elevated actions are included.","version_key":"system-profile-version-domain_operator-v1","content_hash":"60a63d719ac22c7a5a03a5eccd7cdf42785c2d81c47e2d8362c68ffdd68f3455","domain_access":{"dashboard":"read_only","evidence_acquisition":"operating","evidence_registry":"operating","claim_operations":"operating","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"no_access","administration":"no_access"}},{"profile_code":"reviewer_approver","profile_key":"system-profile-reviewer_approver","name":"Reviewer / Approver","description":"Review visibility baseline. The name does not confer Approve; approval remains a separate action-, scope- and workflow-governed privilege.","version_key":"system-profile-version-reviewer_approver-v1","content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}},{"profile_code":"auditor","profile_key":"system-profile-auditor","name":"Auditor","description":"Read-only inspection baseline across TTL domains. No operational modification or privilege administration is included.","version_key":"system-profile-version-auditor-v1","content_hash":"822614a9dbdf41ec6d7f01623238f8618f347914b54cf6595e3dd4ddc14b17db","domain_access":{"dashboard":"read_only","evidence_acquisition":"read_only","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"read_only"}},{"profile_code":"billing_administrator","profile_key":"system-profile-billing_administrator","name":"Billing Administrator","description":"Conservative billing-administration baseline. Administration is Read-only because billing-specific sub-capabilities are governed separately; no trading, evidence or investigation access is included.","version_key":"system-profile-version-billing_administrator-v1","content_hash":"6fc3321b44ce4b7bd8b586bb764161126639c708343a7e5d892c1269c7ace057","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"no_access","claim_operations":"no_access","market_environment":"no_access","trust_intelligence":"no_access","iis":"no_access","public_trust_layer":"no_access","administration":"read_only"}},{"profile_code":"read_only_viewer","profile_key":"system-profile-read_only_viewer","name":"Read-only Viewer","description":"Workspace-wide read-only starting point. Resource-level and confidentiality restrictions continue to apply; no create, edit, submit, approve, publish, lock, export or administer authority is implied.","version_key":"system-profile-version-read_only_viewer-v1","content_hash":"822614a9dbdf41ec6d7f01623238f8618f347914b54cf6595e3dd4ddc14b17db","domain_access":{"dashboard":"read_only","evidence_acquisition":"read_only","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"read_only"}}]$profiles$::jsonb) AS items(value)
    LOOP
        -- Reserved key collisions must never be silently adopted.
        IF EXISTS (
            SELECT 1 FROM public.workspace_access_profiles p
            WHERE p.profile_key = template->>'profile_key'
              AND NOT (p.profile_type='system' AND p.profile_code=template->>'profile_code' AND p.workspace_id IS NULL)
        ) THEN
            RAISE EXCEPTION 'Batch 3 preflight failed: reserved profile key collision for %.', template->>'profile_code';
        END IF;

        SELECT p.id INTO profile_row_id
        FROM public.workspace_access_profiles p
        WHERE p.profile_type='system' AND p.profile_code=template->>'profile_code';
        IF FOUND THEN
            IF EXISTS (
                SELECT 1 FROM public.workspace_access_profiles p
                WHERE p.id=profile_row_id
                  AND (p.profile_key <> template->>'profile_key' OR p.workspace_id IS NOT NULL
                       OR p.name <> template->>'name'
                       OR (template->>'profile_code' = 'reviewer_approver' AND p.status NOT IN ('active','archived'))
                       OR (template->>'profile_code' <> 'reviewer_approver' AND p.status <> 'active'))
            ) THEN
                RAISE EXCEPTION 'Batch 3 preflight failed: existing system profile % conflicts with the canonical template.', template->>'profile_code';
            END IF;

            SELECT v.id INTO version_row_id
            FROM public.workspace_access_profile_versions v
            WHERE v.profile_id=profile_row_id AND v.version_number=1;
            IF FOUND THEN
                IF EXISTS (
                    SELECT 1 FROM public.workspace_access_profile_versions v
                    WHERE v.id=version_row_id
                      AND (v.version_key <> template->>'version_key'
                           OR (template->>'profile_code' = 'workspace_owner' AND v.status NOT IN ('published','retired'))
                           OR (template->>'profile_code' <> 'workspace_owner' AND v.status <> 'published')
                           OR v.content_hash IS DISTINCT FROM template->>'content_hash')
                ) THEN
                    RAISE EXCEPTION 'Batch 3 preflight failed: version 1 of system profile % conflicts with the canonical template.', template->>'profile_code';
                END IF;

                SELECT count(*) INTO grant_rows
                FROM public.workspace_access_profile_domain_grants g
                WHERE g.profile_version_id=version_row_id;
                IF grant_rows > 9 THEN
                    RAISE EXCEPTION 'Batch 3 preflight failed: system profile % version 1 has more than nine domain grants.', template->>'profile_code';
                END IF;

                FOR expected_type IN SELECT key AS domain_key, value AS access_level
                    FROM jsonb_each_text(template->'domain_access')
                LOOP
                    SELECT g.access_level INTO existing_access
                    FROM public.workspace_access_profile_domain_grants g
                    WHERE g.profile_version_id=version_row_id AND g.domain_key=expected_type.domain_key;
                    IF FOUND AND existing_access <> expected_type.access_level THEN
                        RAISE EXCEPTION 'Batch 3 preflight failed: profile % version 1 has a conflicting permission for domain %.', template->>'profile_code', expected_type.domain_key;
                    END IF;
                END LOOP;
            END IF;
        END IF;

        IF EXISTS (
            SELECT 1 FROM public.workspace_access_profile_versions v
            WHERE v.version_key=template->>'version_key'
              AND (v.profile_id IS DISTINCT FROM profile_row_id OR v.version_number <> 1)
        ) THEN
            RAISE EXCEPTION 'Batch 3 preflight failed: reserved version key collision for %.', template->>'profile_code';
        END IF;
    END LOOP;
END;
$batch3_preflight$;

SELECT 'BATCH3_PREFLIGHT=PASS' AS result,
       current_database() AS database_name,
       current_schema() AS schema_name;
