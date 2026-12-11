-- TTL Administration V2 — additive Workspace Owner profile version 2 preflight
-- READ ONLY. Run immediately before the matching apply script only when the
-- V2 database integration window is explicitly authorized.
-- This script never modifies version 1, access assignments or grants.

SELECT
    current_database() AS database_name,
    to_regclass('public.workspace_access_profiles') IS NOT NULL AS profiles_table_present,
    to_regclass('public.workspace_access_profile_versions') IS NOT NULL AS profile_versions_table_present,
    to_regclass('public.workspace_access_profile_domain_grants') IS NOT NULL AS profile_domain_grants_table_present,
    EXISTS (
        SELECT 1
        FROM pg_attribute
        WHERE attrelid = to_regclass('public.workspace_access_profile_versions')
          AND attname = 'published_by_user_id'
          AND NOT attisdropped
    ) AS published_by_user_column_present;

SELECT
    id AS profile_id,
    profile_key,
    profile_type,
    profile_code,
    workspace_id,
    status,
    CASE
        WHEN profile_type = 'system'
         AND profile_code = 'workspace_owner'
         AND profile_key = 'system-profile-workspace_owner'
         AND workspace_id IS NULL
         AND status = 'active'
        THEN 'PASS'
        ELSE 'FAIL'
    END AS profile_identity_preflight
FROM public.workspace_access_profiles
WHERE profile_type = 'system'
  AND profile_code = 'workspace_owner';

SELECT
    id AS profile_id,
    description,
    CASE
        WHEN description IN (
            'Workspace governance baseline. Administration is Operating; other domains are Read-only. Canonical domain controls and independent review remain mandatory.',
            'Full workspace-owner Operating authority across all nine TTL domains. Purchased-plan entitlements, resource scope, canonical domain controls and mandatory workflow/security governance remain independently enforced; Operating does not itself grant elevated actions.'
        )
        THEN 'PASS'
        ELSE 'FAIL'
    END AS profile_description_preflight
FROM public.workspace_access_profiles
WHERE profile_type = 'system'
  AND profile_code = 'workspace_owner';

SELECT
    v.id AS version_id,
    v.version_number,
    v.version_key,
    v.status,
    v.content_hash,
    count(g.id) AS domain_grant_count,
    count(*) FILTER (WHERE g.access_level = 'read_only') AS read_only_count,
    count(*) FILTER (WHERE g.access_level = 'operating') AS operating_count,
    CASE
        WHEN v.version_number = 1
         AND v.version_key = 'system-profile-version-workspace_owner-v1'
         AND v.status = 'published'
         AND v.content_hash = '713051c8342ee593212dc9b7395402be45841bdff37803fc36c6f95b2d2c1c9d'
         AND count(g.id) = 9
         AND count(*) FILTER (WHERE g.access_level = 'read_only') = 8
         AND count(*) FILTER (WHERE g.domain_key = 'administration' AND g.access_level = 'operating') = 1
        THEN 'PASS'
        ELSE 'FAIL'
    END AS immutable_v1_preflight
FROM public.workspace_access_profile_versions v
JOIN public.workspace_access_profiles p ON p.id = v.profile_id
LEFT JOIN public.workspace_access_profile_domain_grants g ON g.profile_version_id = v.id
WHERE p.profile_type = 'system'
  AND p.profile_code = 'workspace_owner'
  AND v.version_number = 1
GROUP BY v.id, v.version_number, v.version_key, v.status, v.content_hash;

SELECT
    v.id AS version_id,
    v.version_number,
    v.version_key,
    v.status,
    v.content_hash,
    count(g.id) AS domain_grant_count,
    count(*) FILTER (WHERE g.access_level = 'operating') AS operating_count,
    CASE
        WHEN v.version_key = 'system-profile-version-workspace_owner-v2'
         AND v.status = 'published'
         AND v.content_hash = 'd2084d44028218dffc06eccf0faab0f44a22de441a6e9a243bca320dd840ebcd'
         AND count(g.id) = 9
         AND count(*) FILTER (WHERE g.access_level = 'operating') = 9
        THEN 'PASS'
        ELSE 'FAIL'
    END AS existing_v2_compatibility
FROM public.workspace_access_profile_versions v
JOIN public.workspace_access_profiles p ON p.id = v.profile_id
LEFT JOIN public.workspace_access_profile_domain_grants g ON g.profile_version_id = v.id
WHERE p.profile_type = 'system'
  AND p.profile_code = 'workspace_owner'
  AND v.version_number = 2
GROUP BY v.id, v.version_number, v.version_key, v.status, v.content_hash;

SELECT
    a.id AS assignment_id,
    a.workspace_id,
    a.membership_id,
    a.assignment_version,
    a.baseline_code,
    a.assignment_source,
    a.status,
    a.expires_at,
    count(g.id) FILTER (WHERE g.status = 'active' AND g.access_level = 'operating') AS active_operating_grants,
    count(DISTINCT s.id) FILTER (WHERE s.scope_kind = 'workspace') AS active_workspace_scopes,
    CASE
        WHEN a.id = 18
         AND a.workspace_id = 1
         AND a.membership_id = 1
         AND a.assignment_version = 2
         AND a.assignment_source = 'profile'
         AND a.baseline_code = 'workspace_owner_v2'
         AND a.status = 'active'
         AND a.expires_at IS NULL
         AND EXISTS (
                SELECT 1
                FROM public.workspace_memberships m
                WHERE m.id = a.membership_id
                  AND m.workspace_id = a.workspace_id
                  AND m.user_id = 1
                  AND m.membership_status = 'active'
             )
         AND count(g.id) FILTER (WHERE g.status = 'active') = 9
         AND count(g.id) FILTER (
                WHERE g.status = 'active'
                  AND g.access_level = 'operating'
                  AND s.id IS NOT NULL
             ) = 9
         AND count(DISTINCT g.domain_key) FILTER (
                WHERE g.status = 'active'
                  AND g.access_level = 'operating'
                  AND s.id IS NOT NULL
             ) = 9
         AND count(DISTINCT s.id) FILTER (WHERE s.id IS NOT NULL) = 9
         AND array_agg(DISTINCT g.domain_key::text ORDER BY g.domain_key::text)
                FILTER (WHERE g.status = 'active' AND g.access_level = 'operating' AND s.id IS NOT NULL)
             = ARRAY[
                'administration',
                'claim_operations',
                'dashboard',
                'evidence_acquisition',
                'evidence_registry',
                'iis',
                'market_environment',
                'public_trust_layer',
                'trust_intelligence'
             ]::text[]
        THEN 'PASS'
        ELSE 'FAIL'
    END AS assignment_18_preservation_preflight
FROM public.workspace_member_access_assignments a
LEFT JOIN public.workspace_domain_access_grants g ON g.assignment_id = a.id
LEFT JOIN public.workspace_access_scope_assignments s
    ON s.id = g.scope_assignment_id
   AND s.assignment_id = a.id
   AND s.workspace_id = a.workspace_id
   AND s.domain_key = g.domain_key
   AND s.scope_kind = 'workspace'
   AND s.resource_kind IS NULL
   AND s.resource_id IS NULL
   AND (s.effective_at IS NULL OR s.effective_at <= now())
   AND (s.expires_at IS NULL OR s.expires_at > now())
WHERE a.id = 18
GROUP BY a.id, a.workspace_id, a.membership_id, a.assignment_version,
         a.baseline_code, a.assignment_source, a.status, a.expires_at;
