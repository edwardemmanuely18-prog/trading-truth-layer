-- Read-only postcheck for the Reviewer / Approver profile split.
DO $reviewer_approver_split_postcheck$
DECLARE
    template jsonb;
    profile_record public.workspace_access_profiles%ROWTYPE;
    v public.workspace_access_profile_versions%ROWTYPE;
    v_count integer;
    v_profile_count integer;
    v_active_count integer;
    v_archived_count integer;
    v_version_count integer;
    v_grant_count integer;
    v_level text;
    v_access text;
BEGIN
    FOR template IN SELECT value FROM jsonb_array_elements($profiles$[{"profile_code":"reviewer_approver","profile_key":"system-profile-reviewer_approver","name":"Reviewer / Approver","description":"Legacy combined review-visibility baseline. Archived for new assignments after the Reviewer and Approver profiles were separated. Existing published versions and member assignments are retained for historical reconstruction.","status":"archived","version_key":"system-profile-version-reviewer_approver-v1","version_number":1,"content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}},{"profile_code":"reviewer","profile_key":"system-profile-reviewer","name":"Reviewer","description":"Independent examination baseline. Reviewer examines assigned records, evidence, lineage and control exceptions, and returns findings to the source-owning operator. The profile is read-only and does not confer decision-writing, Approve, Publish or Lock authority.","status":"active","version_key":"system-profile-version-reviewer-v1","version_number":1,"content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}},{"profile_code":"approver","profile_key":"system-profile-approver","name":"Approver","description":"Formal decision-readiness baseline. Approver examines completed review packages and applicable workflow conditions before making a separately authorized institutional decision. The profile is read-only; Approve, Publish and Lock require separate effective, domain-specific elevated grants and workflow controls.","status":"active","version_key":"system-profile-version-approver-v1","version_number":1,"content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}}]$profiles$::jsonb)
    LOOP
        SELECT * INTO profile_record FROM public.workspace_access_profiles
        WHERE profile_type='system' AND profile_code=template->>'profile_code';
        IF NOT FOUND OR profile_record.profile_key <> template->>'profile_key'
           OR profile_record.workspace_id IS NOT NULL OR profile_record.name <> template->>'name'
           OR profile_record.description IS DISTINCT FROM template->>'description'
           OR profile_record.status <> template->>'status' THEN
            RAISE EXCEPTION 'Postcheck failed: profile % identity/status mismatch.',template->>'profile_code';
        END IF;
        SELECT * INTO v FROM public.workspace_access_profile_versions
        WHERE profile_id=profile_record.id AND version_number=1;
        IF NOT FOUND OR v.version_key <> template->>'version_key'
           OR v.status <> 'published' OR v.content_hash <> template->>'content_hash' THEN
            RAISE EXCEPTION 'Postcheck failed: profile % version 1 mismatch.',template->>'profile_code';
        END IF;
        FOR v_level IN SELECT key FROM jsonb_object_keys(template->'domain_access') AS item(key)
        LOOP
            SELECT g.access_level INTO v_access
            FROM public.workspace_access_profile_domain_grants g
            WHERE g.profile_version_id=v.id AND g.domain_key=v_level;
            IF NOT FOUND OR v_access <> template->'domain_access'->>v_level THEN
                RAISE EXCEPTION 'Postcheck failed: profile % domain % mismatch.',template->>'profile_code',v_level;
            END IF;
        END LOOP;
        SELECT count(*) INTO v_count
        FROM public.workspace_access_profile_domain_grants
        WHERE profile_version_id=v.id;
        IF v_count <> 9 THEN
            RAISE EXCEPTION 'Postcheck failed: profile % has % domain grant rows.',template->>'profile_code',v_count;
        END IF;
    END LOOP;

    SELECT count(*) INTO v_count
    FROM public.workspace_member_access_assignments a
    JOIN public.workspace_access_profile_versions pv ON pv.id=a.profile_version_id
    JOIN public.workspace_access_profiles p ON p.id=pv.profile_id
    WHERE p.profile_type='system' AND p.profile_code='reviewer_approver';
    -- The legacy profile and its published v1 must remain addressable by every historic assignment.
    IF EXISTS (
        SELECT 1
        FROM public.workspace_member_access_assignments a
        LEFT JOIN public.workspace_access_profile_versions pv ON pv.id=a.profile_version_id
        LEFT JOIN public.workspace_access_profiles p ON p.id=pv.profile_id
        WHERE a.profile_version_id IS NOT NULL
          AND p.profile_code='reviewer_approver'
          AND (p.status <> 'archived' OR pv.status <> 'published')
    ) THEN
        RAISE EXCEPTION 'Postcheck failed: a historic combined-profile assignment no longer resolves to the retained archived profile and published version.';
    END IF;
    SELECT count(*) INTO v_profile_count
    FROM public.workspace_access_profiles
    WHERE profile_type='system' AND workspace_id IS NULL
      AND profile_code IN ('workspace_owner','workspace_administrator','domain_operator','reviewer_approver','reviewer','approver','auditor','billing_administrator','read_only_viewer');
    SELECT count(*) INTO v_active_count
    FROM public.workspace_access_profiles
    WHERE profile_type='system' AND workspace_id IS NULL AND status='active'
      AND profile_code IN ('workspace_owner','workspace_administrator','domain_operator','reviewer_approver','reviewer','approver','auditor','billing_administrator','read_only_viewer');
    SELECT count(*) INTO v_archived_count
    FROM public.workspace_access_profiles
    WHERE profile_type='system' AND workspace_id IS NULL AND status='archived'
      AND profile_code IN ('workspace_owner','workspace_administrator','domain_operator','reviewer_approver','reviewer','approver','auditor','billing_administrator','read_only_viewer');
    SELECT count(*) INTO v_version_count
    FROM public.workspace_access_profile_versions pv
    JOIN public.workspace_access_profiles p ON p.id=pv.profile_id
    WHERE p.profile_type='system' AND p.workspace_id IS NULL
      AND p.profile_code IN ('workspace_owner','workspace_administrator','domain_operator','reviewer_approver','reviewer','approver','auditor','billing_administrator','read_only_viewer')
      AND pv.version_number=1 AND pv.status='published';
    SELECT count(*) INTO v_grant_count
    FROM public.workspace_access_profile_domain_grants g
    JOIN public.workspace_access_profile_versions pv ON pv.id=g.profile_version_id
    JOIN public.workspace_access_profiles p ON p.id=pv.profile_id
    WHERE p.profile_type='system' AND p.workspace_id IS NULL
      AND p.profile_code IN ('workspace_owner','workspace_administrator','domain_operator','reviewer_approver','reviewer','approver','auditor','billing_administrator','read_only_viewer')
      AND pv.version_number=1;

    IF v_profile_count <> 9 OR v_active_count <> 8 OR v_archived_count <> 1
       OR v_version_count <> 9 OR v_grant_count <> 81 THEN
        RAISE EXCEPTION 'Postcheck failed: system profiles %, active %, archived %, published v1 %, v1 domain grants %; expected 9, 8, 1, 9, 81.',
            v_profile_count,v_active_count,v_archived_count,v_version_count,v_grant_count;
    END IF;
END;
$reviewer_approver_split_postcheck$;

SELECT p.profile_code,p.name,p.status AS profile_status,
       v.version_number,v.status AS version_status,
       count(g.id) AS domain_grant_count,v.content_hash,
       (SELECT count(*) FROM public.workspace_member_access_assignments a WHERE a.profile_version_id=v.id) AS assignment_history_rows
FROM public.workspace_access_profiles p
JOIN public.workspace_access_profile_versions v ON v.profile_id=p.id AND v.version_number=1
LEFT JOIN public.workspace_access_profile_domain_grants g ON g.profile_version_id=v.id
WHERE p.profile_type='system'
  AND p.profile_code IN ('reviewer_approver','reviewer','approver')
GROUP BY p.profile_code,p.name,p.status,v.version_number,v.status,v.content_hash,v.id
ORDER BY p.profile_code;
SELECT 'REVIEWER_APPROVER_SPLIT_POSTCHECK=PASS' AS result, 9 AS total_system_profiles, 8 AS active_system_profiles, 1 AS archived_legacy_profile, 9 AS published_v1_versions, 81 AS published_v1_domain_grants;
