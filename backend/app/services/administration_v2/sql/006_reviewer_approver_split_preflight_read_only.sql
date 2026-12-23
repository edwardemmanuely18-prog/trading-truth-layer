-- Read-only preflight for the separate Reviewer and Approver system profiles.
-- It verifies the historical combined identity/version and checks that the two new identities are absent or exact matches.
DO $reviewer_approver_split_preflight$
DECLARE
    template jsonb;
    profile_row public.workspace_access_profiles%ROWTYPE;
    version_row public.workspace_access_profile_versions%ROWTYPE;
    v_profile_id bigint;
    v_version_id bigint;
    v_expected text;
    v_actual text;
    v_count integer;
BEGIN
    FOREACH v_expected IN ARRAY ARRAY[
        'workspace_access_profiles',
        'workspace_access_profile_versions',
        'workspace_access_profile_domain_grants',
        'workspace_member_access_assignments'
    ] LOOP
        IF to_regclass('public.' || v_expected) IS NULL THEN
            RAISE EXCEPTION 'Preflight failed: required table public.% is missing.', v_expected;
        END IF;
    END LOOP;

    FOR template IN SELECT value FROM jsonb_array_elements($profiles$[{"profile_code":"reviewer_approver","profile_key":"system-profile-reviewer_approver","name":"Reviewer / Approver","description":"Legacy combined review-visibility baseline. Archived for new assignments after the Reviewer and Approver profiles were separated. Existing published versions and member assignments are retained for historical reconstruction.","status":"archived","version_key":"system-profile-version-reviewer_approver-v1","version_number":1,"content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}},{"profile_code":"reviewer","profile_key":"system-profile-reviewer","name":"Reviewer","description":"Independent examination baseline. Reviewer examines assigned records, evidence, lineage and control exceptions, and returns findings to the source-owning operator. The profile is read-only and does not confer decision-writing, Approve, Publish or Lock authority.","status":"active","version_key":"system-profile-version-reviewer-v1","version_number":1,"content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}},{"profile_code":"approver","profile_key":"system-profile-approver","name":"Approver","description":"Formal decision-readiness baseline. Approver examines completed review packages and applicable workflow conditions before making a separately authorized institutional decision. The profile is read-only; Approve, Publish and Lock require separate effective, domain-specific elevated grants and workflow controls.","status":"active","version_key":"system-profile-version-approver-v1","version_number":1,"content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}}]$profiles$::jsonb)
    LOOP
        SELECT * INTO profile_row
        FROM public.workspace_access_profiles
        WHERE profile_type='system' AND profile_code=template->>'profile_code';
        IF template->>'profile_code' = 'reviewer_approver' THEN
            IF NOT FOUND
               OR profile_row.profile_key <> template->>'profile_key'
               OR profile_row.workspace_id IS NOT NULL
               OR profile_row.name <> template->>'name'
               OR profile_row.description NOT IN ('Review visibility baseline. The name does not confer Approve; approval remains a separate action-, scope- and workflow-governed privilege.', template->>'description')
               OR profile_row.status NOT IN ('active','archived') THEN
                RAISE EXCEPTION 'Preflight failed: legacy combined profile identity is missing or divergent.';
            END IF;
        ELSIF FOUND THEN
            IF profile_row.profile_key <> template->>'profile_key'
               OR profile_row.workspace_id IS NOT NULL
               OR profile_row.name <> template->>'name'
               OR profile_row.description IS DISTINCT FROM template->>'description'
               OR profile_row.status <> 'active' THEN
                RAISE EXCEPTION 'Preflight failed: new system profile % exists with a divergent identity or inactive state.', template->>'profile_code';
            END IF;
        END IF;

        IF FOUND THEN
            v_profile_id := profile_row.id;
            SELECT * INTO version_row
            FROM public.workspace_access_profile_versions
            WHERE profile_id=v_profile_id AND version_number=1;
            IF NOT FOUND AND template->>'profile_code' = 'reviewer_approver' THEN
                RAISE EXCEPTION 'Preflight failed: immutable legacy combined profile version 1 is missing.';
            END IF;
            IF FOUND THEN
                IF version_row.version_key <> template->>'version_key'
                   OR version_row.status <> 'published'
                   OR version_row.content_hash <> template->>'content_hash' THEN
                    RAISE EXCEPTION 'Preflight failed: profile % version 1 has a divergent identity or content hash.', template->>'profile_code';
                END IF;
                v_version_id := version_row.id;
                FOR v_actual IN
                    SELECT key FROM jsonb_object_keys(template->'domain_access') AS item(key)
                LOOP
                    SELECT g.access_level INTO v_expected
                    FROM public.workspace_access_profile_domain_grants g
                    WHERE g.profile_version_id=v_version_id AND g.domain_key=v_actual;
                    IF NOT FOUND OR v_expected <> template->'domain_access'->>v_actual THEN
                        RAISE EXCEPTION 'Preflight failed: profile % domain % differs from canonical matrix.', template->>'profile_code', v_actual;
                    END IF;
                END LOOP;
                SELECT count(*) INTO v_count
                FROM public.workspace_access_profile_domain_grants
                WHERE profile_version_id=v_version_id;
                IF v_count <> 9 THEN
                    RAISE EXCEPTION 'Preflight failed: profile % has % domain grants; expected 9.', template->>'profile_code', v_count;
                END IF;
            END IF;
        END IF;
    END LOOP;
END;
$reviewer_approver_split_preflight$;

SELECT
    p.profile_code,
    p.name,
    p.status AS profile_status,
    v.version_number,
    v.status AS version_status,
    count(g.id) AS domain_grant_count,
    (SELECT count(*) FROM public.workspace_member_access_assignments a WHERE a.profile_version_id=v.id) AS assigned_member_history_rows
FROM public.workspace_access_profiles p
LEFT JOIN public.workspace_access_profile_versions v ON v.profile_id=p.id AND v.version_number=1
LEFT JOIN public.workspace_access_profile_domain_grants g ON g.profile_version_id=v.id
WHERE p.profile_type='system'
  AND p.profile_code IN ('reviewer_approver','reviewer','approver')
GROUP BY p.profile_code,p.name,p.status,v.version_number,v.status,v.id
ORDER BY p.profile_code;
SELECT 'REVIEWER_APPROVER_SPLIT_PREFLIGHT=PASS' AS result;
