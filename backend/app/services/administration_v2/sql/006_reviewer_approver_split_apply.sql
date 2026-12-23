-- Add two active system profile templates and archive the superseded combined profile identity.
-- Immutable version 1 and its assignments/grants are retained. No elevated permission is created.
DO $reviewer_approver_split_apply$
DECLARE
    template jsonb;
    profile_row public.workspace_access_profiles%ROWTYPE;
    version_row public.workspace_access_profile_versions%ROWTYPE;
    v_profile_id bigint;
    v_version_id bigint;
    v_before_legacy_assignments bigint;
    v_after_legacy_assignments bigint;
    v_existing text;
    v_expected text;
    domain_entry record;
    v_domain_count integer;
BEGIN
    SELECT count(*) INTO v_before_legacy_assignments
    FROM public.workspace_member_access_assignments a
    JOIN public.workspace_access_profile_versions v ON v.id=a.profile_version_id
    JOIN public.workspace_access_profiles p ON p.id=v.profile_id
    WHERE p.profile_type='system' AND p.profile_code='reviewer_approver';

    FOR template IN SELECT value FROM jsonb_array_elements($profiles$[{"profile_code":"reviewer_approver","profile_key":"system-profile-reviewer_approver","name":"Reviewer / Approver","description":"Legacy combined review-visibility baseline. Archived for new assignments after the Reviewer and Approver profiles were separated. Existing published versions and member assignments are retained for historical reconstruction.","status":"archived","version_key":"system-profile-version-reviewer_approver-v1","version_number":1,"content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}},{"profile_code":"reviewer","profile_key":"system-profile-reviewer","name":"Reviewer","description":"Independent examination baseline. Reviewer examines assigned records, evidence, lineage and control exceptions, and returns findings to the source-owning operator. The profile is read-only and does not confer decision-writing, Approve, Publish or Lock authority.","status":"active","version_key":"system-profile-version-reviewer-v1","version_number":1,"content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}},{"profile_code":"approver","profile_key":"system-profile-approver","name":"Approver","description":"Formal decision-readiness baseline. Approver examines completed review packages and applicable workflow conditions before making a separately authorized institutional decision. The profile is read-only; Approve, Publish and Lock require separate effective, domain-specific elevated grants and workflow controls.","status":"active","version_key":"system-profile-version-approver-v1","version_number":1,"content_hash":"fa517c4d47e53602cfa6b92ac7ef9ff1477c42b6dfb5673528ff32a8fbbe850e","domain_access":{"dashboard":"read_only","evidence_acquisition":"no_access","evidence_registry":"read_only","claim_operations":"read_only","market_environment":"no_access","trust_intelligence":"read_only","iis":"read_only","public_trust_layer":"read_only","administration":"no_access"}}]$profiles$::jsonb)
    LOOP
        SELECT * INTO profile_row
        FROM public.workspace_access_profiles
        WHERE profile_type='system' AND profile_code=template->>'profile_code'
        FOR UPDATE;

        IF NOT FOUND THEN
            IF template->>'profile_code' = 'reviewer_approver' THEN
                RAISE EXCEPTION 'Apply stopped: legacy combined system profile is missing.';
            END IF;
            INSERT INTO public.workspace_access_profiles (
                profile_key,workspace_id,profile_type,profile_code,name,description,status,created_by_user_id
            ) VALUES (
                template->>'profile_key',NULL,'system',template->>'profile_code',
                template->>'name',template->>'description','active',NULL
            )
            RETURNING * INTO profile_row;
        ELSE
            IF profile_row.profile_key <> template->>'profile_key'
               OR profile_row.workspace_id IS NOT NULL
               OR profile_row.name <> template->>'name'
               OR (template->>'profile_code' <> 'reviewer_approver' AND profile_row.description IS DISTINCT FROM template->>'description') THEN
                RAISE EXCEPTION 'Apply stopped: profile % identity conflicts with canonical split payload.', template->>'profile_code';
            END IF;
            IF template->>'status' = 'active' AND profile_row.status <> 'active' THEN
                RAISE EXCEPTION 'Apply stopped: new profile % is not active.', template->>'profile_code';
            END IF;
        END IF;
        v_profile_id := profile_row.id;

        IF template->>'profile_code' = 'reviewer_approver' THEN
            -- Verify old version 1 exactly, then archive only the profile identity.
            SELECT * INTO version_row
            FROM public.workspace_access_profile_versions
            WHERE profile_id=v_profile_id AND version_number=1
            FOR UPDATE;
            IF NOT FOUND
               OR version_row.version_key <> template->>'version_key'
               OR version_row.status <> 'published'
               OR version_row.content_hash <> template->>'content_hash' THEN
                RAISE EXCEPTION 'Apply stopped: immutable legacy combined version 1 is missing or divergent.';
            END IF;
        END IF;

        INSERT INTO public.workspace_access_profile_versions (
            version_key,profile_id,version_number,status,change_reason,content_hash,
            created_by_user_id,published_at,published_by_user_id
        ) VALUES (
            template->>'version_key',v_profile_id,1,'published',
            CASE WHEN template->>'profile_code'='reviewer_approver'
              THEN 'Retained historical combined access-profile version; archived for new assignments after the reviewer/approver split.'
              ELSE 'Initial separate Reviewer/Approver system profile; read-only baseline with elevated permissions governed independently.'
            END,
            template->>'content_hash',NULL,now(),NULL
        )
        ON CONFLICT (profile_id,version_number) DO NOTHING;

        SELECT * INTO version_row
        FROM public.workspace_access_profile_versions
        WHERE profile_id=v_profile_id AND version_number=1
        FOR UPDATE;
        IF NOT FOUND
           OR version_row.version_key <> template->>'version_key'
           OR version_row.status <> 'published'
           OR version_row.content_hash <> template->>'content_hash' THEN
            RAISE EXCEPTION 'Apply stopped: profile % version 1 conflicts with the canonical split contract.', template->>'profile_code';
        END IF;
        v_version_id := version_row.id;

        FOR domain_entry IN
            SELECT key AS domain_key,value AS access_level
            FROM jsonb_each_text(template->'domain_access')
        LOOP
            INSERT INTO public.workspace_access_profile_domain_grants (
                profile_version_id,domain_key,access_level
            ) VALUES (v_version_id,domain_entry.domain_key,domain_entry.access_level)
            ON CONFLICT (profile_version_id,domain_key) DO NOTHING;

            SELECT g.access_level INTO v_existing
            FROM public.workspace_access_profile_domain_grants g
            WHERE g.profile_version_id=v_version_id AND g.domain_key=domain_entry.domain_key;
            IF NOT FOUND OR v_existing <> domain_entry.access_level THEN
                RAISE EXCEPTION 'Apply stopped: profile % domain % conflicts with canonical access matrix.',template->>'profile_code',domain_entry.domain_key;
            END IF;
        END LOOP;

        SELECT count(*) INTO v_domain_count
        FROM public.workspace_access_profile_domain_grants
        WHERE profile_version_id=v_version_id;
        IF v_domain_count <> 9 THEN
            RAISE EXCEPTION 'Apply stopped: profile % must have exactly nine domain grants.',template->>'profile_code';
        END IF;
    END LOOP;

    UPDATE public.workspace_access_profiles
    SET status='archived',
        description='Legacy combined review-visibility baseline. Archived for new assignments after the Reviewer and Approver profiles were separated. Existing published versions and member assignments are retained for historical reconstruction.',
        archived_at=COALESCE(archived_at,now()),
        archived_by_user_id=NULL,
        archive_reason=COALESCE(archive_reason,'Archived for new assignments after separating Reviewer and Approver; existing published version and assignments retained.')
    WHERE profile_type='system'
      AND profile_code='reviewer_approver'
      AND profile_key='system-profile-reviewer_approver'
      AND status IN ('active','archived');

    IF NOT FOUND AND NOT EXISTS (
        SELECT 1 FROM public.workspace_access_profiles
        WHERE profile_type='system' AND profile_code='reviewer_approver'
          AND profile_key='system-profile-reviewer_approver' AND status='archived'
    ) THEN
        RAISE EXCEPTION 'Apply stopped: legacy combined profile could not be archived safely.';
    END IF;

    SELECT count(*) INTO v_after_legacy_assignments
    FROM public.workspace_member_access_assignments a
    JOIN public.workspace_access_profile_versions v ON v.id=a.profile_version_id
    JOIN public.workspace_access_profiles p ON p.id=v.profile_id
    WHERE p.profile_type='system' AND p.profile_code='reviewer_approver';

    IF v_after_legacy_assignments <> v_before_legacy_assignments THEN
        RAISE EXCEPTION 'Apply stopped: legacy member assignment history row count changed unexpectedly.';
    END IF;
END;
$reviewer_approver_split_apply$;

SELECT
    'REVIEWER_APPROVER_SPLIT_APPLY=APPLIED' AS result,
    'No member access assignment or elevated permission was created, changed or deleted.' AS boundary;
