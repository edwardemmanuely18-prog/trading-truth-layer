-- Idempotently seed the seven canonical TTL system access-profile templates.
-- System templates are global, versioned base-domain matrices only. No elevated grants are seeded.
-- Fails closed on pre-existing identity/content conflicts.
DO $batch3_seed$
DECLARE
    template jsonb;
    existing_level text;
    domain_count integer;
    v_profile_id bigint;
    v_version_id bigint;
    domain_entry record;
    profile_row public.workspace_access_profiles%ROWTYPE;
    version_row public.workspace_access_profile_versions%ROWTYPE;
BEGIN
    FOR template IN SELECT value FROM jsonb_array_elements($profiles$[{"profile_code":"workspace_owner","profile_key":"system-profile-workspace_owner","name":"Workspace Owner","description":"Workspace governance baseline. Administration is Operating; other domains are Read-only. Canonical domain controls and independent review remain mandatory.","version_key":"system-profile-version-workspace_owner-v1","content_hash":"713051c8342ee593212dc9b7395402be45841bdff37803fc36c6f95b2d2c1c9d","domain_access":{"dashboard":"read_only","evidence_acquisition":"read_only","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"operating"}},{"profile_code":"workspace_administrator","profile_key":"system-profile-workspace_administrator","name":"Workspace Administrator","description":"Delegated workspace administration baseline. Does not confer ownership, verification authority or unrestricted domain access.","version_key":"system-profile-version-workspace_administrator-v1","content_hash":"43d33302da7259f7474e0c1134e57cb5c21003f4785c6d32f33f35dc8c19a5f7","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"no_access","claim_operations":"no_access","market_environment":"no_access","trust_intelligence":"no_access","iis":"no_access","public_trust_layer":"no_access","administration":"operating"}},{"profile_code":"domain_operator","profile_key":"system-profile-domain_operator","name":"Domain Operator","description":"Illustrative fund-operations baseline. Operating access is limited to acquisition, evidence metadata and claim preparation; no elevated actions are included.","version_key":"system-profile-version-domain_operator-v1","content_hash":"60a63d719ac22c7a5a03a5eccd7cdf42785c2d81c47e2d8362c68ffdd68f3455","domain_access":{"dashboard":"read_only","evidence_acquisition":"operating","evidence_registry":"operating","claim_operations":"operating","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"no_access","administration":"no_access"}},{"profile_code":"reviewer_approver","profile_key":"system-profile-reviewer_approver","name":"Reviewer / Approver","description":"Review visibility baseline. The name does not confer Approve; approval remains a separate action-, scope- and workflow-governed privilege.","version_key":"system-profile-version-reviewer_approver-v1","content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}},{"profile_code":"auditor","profile_key":"system-profile-auditor","name":"Auditor","description":"Read-only inspection baseline across TTL domains. No operational modification or privilege administration is included.","version_key":"system-profile-version-auditor-v1","content_hash":"822614a9dbdf41ec6d7f01623238f8618f347914b54cf6595e3dd4ddc14b17db","domain_access":{"dashboard":"read_only","evidence_acquisition":"read_only","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"read_only"}},{"profile_code":"billing_administrator","profile_key":"system-profile-billing_administrator","name":"Billing Administrator","description":"Conservative billing-administration baseline. Administration is Read-only because billing-specific sub-capabilities are governed separately; no trading, evidence or investigation access is included.","version_key":"system-profile-version-billing_administrator-v1","content_hash":"6fc3321b44ce4b7bd8b586bb764161126639c708343a7e5d892c1269c7ace057","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"no_access","claim_operations":"no_access","market_environment":"no_access","trust_intelligence":"no_access","iis":"no_access","public_trust_layer":"no_access","administration":"read_only"}},{"profile_code":"read_only_viewer","profile_key":"system-profile-read_only_viewer","name":"Read-only Viewer","description":"Workspace-wide read-only starting point. Resource-level and confidentiality restrictions continue to apply; no create, edit, submit, approve, publish, lock, export or administer authority is implied.","version_key":"system-profile-version-read_only_viewer-v1","content_hash":"822614a9dbdf41ec6d7f01623238f8618f347914b54cf6595e3dd4ddc14b17db","domain_access":{"dashboard":"read_only","evidence_acquisition":"read_only","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"read_only"}}]$profiles$::jsonb) AS items(value)
    LOOP
        INSERT INTO public.workspace_access_profiles (
            profile_key, workspace_id, profile_type, profile_code, name, description, status, created_by_user_id
        ) VALUES (
            template->>'profile_key', NULL, 'system', template->>'profile_code', template->>'name',
            template->>'description', 'active', NULL
        )
        ON CONFLICT (profile_code) WHERE profile_type='system' DO NOTHING
        RETURNING id INTO v_profile_id;

        IF v_profile_id IS NULL THEN
            SELECT * INTO profile_row FROM public.workspace_access_profiles
            WHERE profile_type='system' AND profile_code=template->>'profile_code';
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Batch 3 seed failed: unable to resolve system profile % after insert.', template->>'profile_code';
            END IF;
            v_profile_id := profile_row.id;
        ELSE
            SELECT * INTO profile_row FROM public.workspace_access_profiles WHERE id=v_profile_id;
        END IF;

        IF profile_row.profile_key <> template->>'profile_key' OR profile_row.workspace_id IS NOT NULL
           OR profile_row.name <> template->>'name'
           OR (template->>'profile_code' = 'reviewer_approver' AND profile_row.status NOT IN ('active','archived'))
           OR (template->>'profile_code' <> 'reviewer_approver' AND profile_row.status <> 'active') THEN
            RAISE EXCEPTION 'Batch 3 seed failed: system profile % conflicts with canonical template.', template->>'profile_code';
        END IF;

        INSERT INTO public.workspace_access_profile_versions (
            version_key, profile_id, version_number, status, change_reason, content_hash,
            created_by_user_id, published_at, published_by_user_id
        ) VALUES (
            template->>'version_key', v_profile_id, 1, 'published',
            'Initial TTL system access-profile template; Batch 3 seed v1.0.0.',
            template->>'content_hash', NULL, now(), NULL
        )
        ON CONFLICT (profile_id, version_number) DO NOTHING
        RETURNING id INTO v_version_id;

        IF v_version_id IS NULL THEN
            SELECT * INTO version_row FROM public.workspace_access_profile_versions
            WHERE profile_id=v_profile_id AND version_number=1;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Batch 3 seed failed: unable to resolve version 1 for profile %.', template->>'profile_code';
            END IF;
            v_version_id := version_row.id;
        ELSE
            SELECT * INTO version_row FROM public.workspace_access_profile_versions WHERE id=v_version_id;
        END IF;

        IF version_row.version_key <> template->>'version_key'
           OR (template->>'profile_code' = 'workspace_owner' AND version_row.status NOT IN ('published','retired'))
           OR (template->>'profile_code' <> 'workspace_owner' AND version_row.status <> 'published')
           OR version_row.content_hash IS DISTINCT FROM template->>'content_hash' THEN
            RAISE EXCEPTION 'Batch 3 seed failed: version 1 for profile % conflicts with canonical template.', template->>'profile_code';
        END IF;

        FOR domain_entry IN SELECT key AS domain_key, value AS access_level
            FROM jsonb_each_text(template->'domain_access')
        LOOP
            INSERT INTO public.workspace_access_profile_domain_grants (profile_version_id, domain_key, access_level)
            VALUES (v_version_id, domain_entry.domain_key, domain_entry.access_level)
            ON CONFLICT (profile_version_id, domain_key) DO NOTHING;

            SELECT g.access_level INTO existing_level
            FROM public.workspace_access_profile_domain_grants g
            WHERE g.profile_version_id=v_version_id AND g.domain_key=domain_entry.domain_key;
            IF NOT FOUND OR existing_level <> domain_entry.access_level THEN
                RAISE EXCEPTION 'Batch 3 seed failed: profile % has conflicting domain permission for %.', template->>'profile_code', domain_entry.domain_key;
            END IF;
        END LOOP;

        SELECT count(*) INTO domain_count FROM public.workspace_access_profile_domain_grants g WHERE g.profile_version_id=v_version_id;
        IF domain_count <> 9 THEN
            RAISE EXCEPTION 'Batch 3 seed failed: profile % does not have exactly nine domain rows.', template->>'profile_code';
        END IF;
    END LOOP;
END;
$batch3_seed$;

SELECT 'BATCH3_SYSTEM_PROFILE_SEED=APPLIED' AS result;
