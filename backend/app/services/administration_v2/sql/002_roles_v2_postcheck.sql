-- Batch 3 system profile postcheck. Run after schema and seed scripts.
DO $batch3_postcheck$
DECLARE
    profile_count integer;
    version_count integer;
    grant_count integer;
    template jsonb;
    v_profile_id bigint;
    v_version_id bigint;
    expected_type record;
    existing_access text;
BEGIN
    FOR template IN SELECT value FROM jsonb_array_elements($profiles$[{"profile_code":"workspace_owner","profile_key":"system-profile-workspace_owner","name":"Workspace Owner","description":"Workspace governance baseline. Administration is Operating; other domains are Read-only. Canonical domain controls and independent review remain mandatory.","version_key":"system-profile-version-workspace_owner-v1","content_hash":"713051c8342ee593212dc9b7395402be45841bdff37803fc36c6f95b2d2c1c9d","domain_access":{"dashboard":"read_only","evidence_acquisition":"read_only","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"operating"}},{"profile_code":"workspace_administrator","profile_key":"system-profile-workspace_administrator","name":"Workspace Administrator","description":"Delegated workspace administration baseline. Does not confer ownership, verification authority or unrestricted domain access.","version_key":"system-profile-version-workspace_administrator-v1","content_hash":"43d33302da7259f7474e0c1134e57cb5c21003f4785c6d32f33f35dc8c19a5f7","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"no_access","claim_operations":"no_access","market_environment":"no_access","trust_intelligence":"no_access","iis":"no_access","public_trust_layer":"no_access","administration":"operating"}},{"profile_code":"domain_operator","profile_key":"system-profile-domain_operator","name":"Domain Operator","description":"Illustrative fund-operations baseline. Operating access is limited to acquisition, evidence metadata and claim preparation; no elevated actions are included.","version_key":"system-profile-version-domain_operator-v1","content_hash":"60a63d719ac22c7a5a03a5eccd7cdf42785c2d81c47e2d8362c68ffdd68f3455","domain_access":{"dashboard":"read_only","evidence_acquisition":"operating","evidence_registry":"operating","claim_operations":"operating","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"no_access","administration":"no_access"}},{"profile_code":"reviewer_approver","profile_key":"system-profile-reviewer_approver","name":"Reviewer / Approver","description":"Review visibility baseline. The name does not confer Approve; approval remains a separate action-, scope- and workflow-governed privilege.","version_key":"system-profile-version-reviewer_approver-v1","content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}},{"profile_code":"auditor","profile_key":"system-profile-auditor","name":"Auditor","description":"Read-only inspection baseline across TTL domains. No operational modification or privilege administration is included.","version_key":"system-profile-version-auditor-v1","content_hash":"822614a9dbdf41ec6d7f01623238f8618f347914b54cf6595e3dd4ddc14b17db","domain_access":{"dashboard":"read_only","evidence_acquisition":"read_only","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"read_only"}},{"profile_code":"billing_administrator","profile_key":"system-profile-billing_administrator","name":"Billing Administrator","description":"Conservative billing-administration baseline. Administration is Read-only because billing-specific sub-capabilities are governed separately; no trading, evidence or investigation access is included.","version_key":"system-profile-version-billing_administrator-v1","content_hash":"6fc3321b44ce4b7bd8b586bb764161126639c708343a7e5d892c1269c7ace057","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"no_access","claim_operations":"no_access","market_environment":"no_access","trust_intelligence":"no_access","iis":"no_access","public_trust_layer":"no_access","administration":"read_only"}},{"profile_code":"read_only_viewer","profile_key":"system-profile-read_only_viewer","name":"Read-only Viewer","description":"Workspace-wide read-only starting point. Resource-level and confidentiality restrictions continue to apply; no create, edit, submit, approve, publish, lock, export or administer authority is implied.","version_key":"system-profile-version-read_only_viewer-v1","content_hash":"822614a9dbdf41ec6d7f01623238f8618f347914b54cf6595e3dd4ddc14b17db","domain_access":{"dashboard":"read_only","evidence_acquisition":"read_only","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"read_only","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"read_only"}}]$profiles$::jsonb) AS items(value)
    LOOP
        SELECT p.id INTO v_profile_id FROM public.workspace_access_profiles p
        WHERE p.profile_type='system' AND p.profile_code=template->>'profile_code'
          AND p.profile_key=template->>'profile_key' AND p.workspace_id IS NULL;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Batch 3 postcheck failed: canonical profile % is missing.', template->>'profile_code';
        END IF;
        IF EXISTS (
            SELECT 1 FROM public.workspace_access_profiles p
            WHERE p.id=v_profile_id
              AND ((template->>'profile_code' = 'reviewer_approver' AND p.status NOT IN ('active','archived'))
                   OR (template->>'profile_code' <> 'reviewer_approver' AND p.status <> 'active'))
        ) THEN
            RAISE EXCEPTION 'Batch 3 postcheck failed: canonical profile % has an unexpected lifecycle state.', template->>'profile_code';
        END IF;
        SELECT v.id INTO v_version_id FROM public.workspace_access_profile_versions v
        WHERE v.profile_id=v_profile_id AND v.version_number=1
          AND v.version_key=template->>'version_key'
          AND v.content_hash=template->>'content_hash'
          AND ((template->>'profile_code' = 'workspace_owner' AND v.status IN ('published','retired'))
               OR (template->>'profile_code' <> 'workspace_owner' AND v.status='published'));
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Batch 3 postcheck failed: canonical version 1 is missing or has an unexpected lifecycle state for %.', template->>'profile_code';
        END IF;
        FOR expected_type IN SELECT key AS domain_key, value AS access_level FROM jsonb_each_text(template->'domain_access')
        LOOP
            SELECT g.access_level INTO existing_access FROM public.workspace_access_profile_domain_grants g
            WHERE g.profile_version_id=v_version_id AND g.domain_key=expected_type.domain_key;
            IF NOT FOUND OR existing_access <> expected_type.access_level THEN
                RAISE EXCEPTION 'Batch 3 postcheck failed: permission mismatch in profile %, domain %.', template->>'profile_code', expected_type.domain_key;
            END IF;
        END LOOP;
        SELECT count(*) INTO grant_count FROM public.workspace_access_profile_domain_grants g WHERE g.profile_version_id=v_version_id;
        IF grant_count <> 9 THEN
            RAISE EXCEPTION 'Batch 3 postcheck failed: profile % has % domain rows; expected 9.', template->>'profile_code', grant_count;
        END IF;
    END LOOP;

    SELECT count(*) INTO profile_count FROM public.workspace_access_profiles
    WHERE profile_type='system' AND profile_code IN (
        'workspace_owner','workspace_administrator','domain_operator','reviewer_approver',
        'auditor','billing_administrator','read_only_viewer'
    ) AND workspace_id IS NULL;
    SELECT count(*) INTO version_count FROM public.workspace_access_profile_versions v
    JOIN public.workspace_access_profiles p ON p.id=v.profile_id
    WHERE p.profile_type='system' AND p.profile_code IN ('workspace_owner','workspace_administrator','domain_operator','reviewer_approver','auditor','billing_administrator','read_only_viewer') AND v.version_number=1;
    SELECT count(*) INTO grant_count FROM public.workspace_access_profile_domain_grants g
    JOIN public.workspace_access_profile_versions v ON v.id=g.profile_version_id
    JOIN public.workspace_access_profiles p ON p.id=v.profile_id
    WHERE p.profile_type='system' AND p.profile_code IN ('workspace_owner','workspace_administrator','domain_operator','reviewer_approver','auditor','billing_administrator','read_only_viewer') AND v.version_number=1;

    IF profile_count <> 7 OR version_count <> 7 OR grant_count <> 63 THEN
        RAISE EXCEPTION 'Batch 3 postcheck failed: profile identities %, retained v1 snapshots %, domain grants %; expected 7, 7, 63.', profile_count, version_count, grant_count;
    END IF;
END;
$batch3_postcheck$;

SELECT p.profile_code, p.name, v.version_number, v.status AS version_status,
       count(g.id) AS domain_grant_count, v.content_hash
FROM public.workspace_access_profiles p
JOIN public.workspace_access_profile_versions v ON v.profile_id=p.id
LEFT JOIN public.workspace_access_profile_domain_grants g ON g.profile_version_id=v.id
WHERE p.profile_type='system'
  AND p.profile_code IN ('workspace_owner','workspace_administrator','domain_operator','reviewer_approver','auditor','billing_administrator','read_only_viewer')
  AND v.version_number=1
GROUP BY p.profile_code, p.name, v.version_number, v.status, v.content_hash
ORDER BY p.profile_code;

SELECT 'BATCH3_POSTCHECK=PASS' AS result, 7 AS expected_system_profile_identities, 7 AS expected_retained_v1_snapshots, 63 AS expected_domain_grants;
