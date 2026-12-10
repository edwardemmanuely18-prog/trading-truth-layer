-- TTL Administration V2 — additive Workspace Owner system profile version 2
-- Additive only:
--   * preserves immutable Workspace Owner profile version 1 (historical V1 baseline);
--   * inserts version 2 with nine Operating domain grants;
--   * does not update or replace any membership access assignment;
--   * does not issue elevated permissions.
--
-- Execute only after the matching read-only preflight has been reviewed and the
-- V2 database integration window has been explicitly authorized.
-- Requires Batch 3 profile lifecycle schema (published_by_user_id column).

BEGIN;

DO $workspace_owner_v2$
DECLARE
    v_profile_id bigint;
    v_v1_id bigint;
    v_v2_id bigint;
    v_template jsonb := $profile$
    {
      "profile_code": "workspace_owner",
      "profile_key": "system-profile-workspace_owner",
      "name": "Workspace Owner",
      "description": "Full workspace-owner Operating authority across all nine TTL domains. Purchased-plan entitlements, resource scope, canonical domain controls and mandatory workflow/security governance remain independently enforced; Operating does not itself grant elevated actions.",
      "version_key": "system-profile-version-workspace_owner-v2",
      "version_number": 2,
      "content_hash": "d2084d44028218dffc06eccf0faab0f44a22de441a6e9a243bca320dd840ebcd",
      "domain_access": {
        "dashboard": "operating",
        "evidence_acquisition": "operating",
        "evidence_registry": "operating",
        "claim_operations": "operating",
        "market_environment": "operating",
        "trust_intelligence": "operating",
        "iis": "operating",
        "public_trust_layer": "operating",
        "administration": "operating"
      }
    }
    $profile$::jsonb;
    v_domain_count integer;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'workspace_access_profile_versions'
          AND column_name = 'published_by_user_id'
    ) THEN
        RAISE EXCEPTION
            'Workspace Owner profile v2 requires Batch 3 published_by_user_id schema; stop before applying.';
    END IF;

    SELECT id
    INTO v_profile_id
    FROM public.workspace_access_profiles
    WHERE profile_type = 'system'
      AND profile_code = 'workspace_owner'
      AND profile_key = 'system-profile-workspace_owner'
      AND workspace_id IS NULL
      AND name = 'Workspace Owner'
      AND status = 'active'
    FOR UPDATE;

    IF v_profile_id IS NULL THEN
        RAISE EXCEPTION
            'Canonical system Workspace Owner profile identity is missing or incompatible.';
    END IF;

    -- The profile-level description is not versioned separately from the
    -- profile identity. Update it only from the exact historical description
    -- or accept the already-correct V2 description; refuse any other local text.
    UPDATE public.workspace_access_profiles
    SET description = v_template->>'description'
    WHERE id = v_profile_id
      AND description = 'Workspace governance baseline. Administration is Operating; other domains are Read-only. Canonical domain controls and independent review remain mandatory.';

    IF NOT FOUND AND NOT EXISTS (
        SELECT 1
        FROM public.workspace_access_profiles
        WHERE id = v_profile_id
          AND description = v_template->>'description'
    ) THEN
        RAISE EXCEPTION
            'Workspace Owner profile description has a local divergence; reconcile it explicitly before publishing version 2.';
    END IF;

    SELECT id
    INTO v_v1_id
    FROM public.workspace_access_profile_versions
    WHERE profile_id = v_profile_id
      AND version_number = 1
      AND version_key = 'system-profile-version-workspace_owner-v1'
      AND status = 'published'
      AND content_hash = '713051c8342ee593212dc9b7395402be45841bdff37803fc36c6f95b2d2c1c9d'
    FOR UPDATE;

    IF v_v1_id IS NULL THEN
        RAISE EXCEPTION
            'Immutable Workspace Owner profile v1 does not match its retained historical V1 contract.';
    END IF;

    -- Explicitly prove the existing v1 grant matrix is still eight Read-only
    -- domains plus Administration Operating. This script never changes v1.
    SELECT count(*)
    INTO v_domain_count
    FROM public.workspace_access_profile_domain_grants
    WHERE profile_version_id = v_v1_id;

    IF v_domain_count <> 9
       OR EXISTS (
            SELECT 1
            FROM public.workspace_access_profile_domain_grants g
            WHERE g.profile_version_id = v_v1_id
              AND NOT (
                    (g.domain_key = 'dashboard' AND g.access_level = 'read_only')
                 OR (g.domain_key = 'evidence_acquisition' AND g.access_level = 'read_only')
                 OR (g.domain_key = 'evidence_registry' AND g.access_level = 'read_only')
                 OR (g.domain_key = 'claim_operations' AND g.access_level = 'read_only')
                 OR (g.domain_key = 'market_environment' AND g.access_level = 'read_only')
                 OR (g.domain_key = 'trust_intelligence' AND g.access_level = 'read_only')
                 OR (g.domain_key = 'iis' AND g.access_level = 'read_only')
                 OR (g.domain_key = 'public_trust_layer' AND g.access_level = 'read_only')
                 OR (g.domain_key = 'administration' AND g.access_level = 'operating')
              )
       )
    THEN
        RAISE EXCEPTION
            'Workspace Owner v1 grant matrix differs from the immutable historical V1 baseline.';
    END IF;

    -- Create v2 only. Existing profile versions are immutable and are not
    -- retired, rewritten, or rebound to any member assignment.
    INSERT INTO public.workspace_access_profile_versions (
        version_key,
        profile_id,
        version_number,
        status,
        change_reason,
        content_hash,
        created_by_user_id,
        published_at,
        published_by_user_id
    ) VALUES (
        v_template->>'version_key',
        v_profile_id,
        2,
        'published',
        'Additive Workspace Owner V2 baseline: Operating across all nine TTL domains; V1 retained unchanged for historical assignments.',
        v_template->>'content_hash',
        NULL,
        now(),
        NULL
    )
    ON CONFLICT (profile_id, version_number) DO NOTHING
    RETURNING id INTO v_v2_id;

    IF v_v2_id IS NULL THEN
        SELECT id
        INTO v_v2_id
        FROM public.workspace_access_profile_versions
        WHERE profile_id = v_profile_id
          AND version_number = 2
        FOR UPDATE;
    END IF;

    IF v_v2_id IS NULL OR NOT EXISTS (
        SELECT 1
        FROM public.workspace_access_profile_versions
        WHERE id = v_v2_id
          AND profile_id = v_profile_id
          AND version_number = 2
          AND version_key = v_template->>'version_key'
          AND status = 'published'
          AND content_hash = v_template->>'content_hash'
    ) THEN
        RAISE EXCEPTION
            'Workspace Owner profile v2 identity/content conflict; no existing version was modified.';
    END IF;

    INSERT INTO public.workspace_access_profile_domain_grants (
        profile_version_id,
        domain_key,
        access_level
    )
    SELECT
        v_v2_id,
        item.key,
        item.value
    FROM jsonb_each_text(v_template->'domain_access') AS item
    ON CONFLICT (profile_version_id, domain_key) DO NOTHING;

    SELECT count(*)
    INTO v_domain_count
    FROM public.workspace_access_profile_domain_grants
    WHERE profile_version_id = v_v2_id;

    IF v_domain_count <> 9
       OR EXISTS (
            SELECT 1
            FROM public.workspace_access_profile_domain_grants g
            WHERE g.profile_version_id = v_v2_id
              AND g.access_level <> 'operating'
       )
       OR EXISTS (
            SELECT 1
            FROM jsonb_each_text(v_template->'domain_access') expected
            WHERE NOT EXISTS (
                SELECT 1
                FROM public.workspace_access_profile_domain_grants actual
                WHERE actual.profile_version_id = v_v2_id
                  AND actual.domain_key = expected.key
                  AND actual.access_level = expected.value
            )
       )
    THEN
        RAISE EXCEPTION
            'Workspace Owner profile v2 must contain exactly nine Operating domain grants.';
    END IF;

    -- Final in-transaction guard: v1 remains present and unchanged.
    IF NOT EXISTS (
        SELECT 1
        FROM public.workspace_access_profile_versions
        WHERE id = v_v1_id
          AND version_number = 1
          AND version_key = 'system-profile-version-workspace_owner-v1'
          AND status = 'published'
          AND content_hash = '713051c8342ee593212dc9b7395402be45841bdff37803fc36c6f95b2d2c1c9d'
    ) THEN
        RAISE EXCEPTION
            'Workspace Owner v1 changed unexpectedly while adding v2.';
    END IF;
END
$workspace_owner_v2$;

COMMIT;

SELECT
    'WORKSPACE_OWNER_PROFILE_V2_ADDITIVE_SEED=APPLIED' AS result,
    'No assignment or elevated permission was modified or created.' AS boundary;
