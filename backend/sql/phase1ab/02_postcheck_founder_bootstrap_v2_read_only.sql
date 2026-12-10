-- TTL Phase 1A/1B — read-only schema/assignment postcheck.

SELECT
    to_regclass('public.workspace_founder_bootstraps_v2') AS founder_bootstrap_table,
    EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspace_elevated_permission_grants'
          AND column_name='founder_bootstrap_id' AND data_type='bigint'
    ) AS elevated_grant_founder_fk_column_present,
    EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.workspace_elevated_permission_grants'::regclass
          AND conname='fk_elevated_permission_founder_bootstrap_v2'
          AND contype='f'
    ) AS founder_fk_present,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS rls_forced,
    EXISTS (
        SELECT 1 FROM pg_trigger t
        WHERE t.tgrelid=c.oid AND NOT t.tgisinternal
          AND t.tgname='trg_ttl_phase1ab_founder_bootstrap_immutable_v2'
    ) AS immutable_trigger_present
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname='workspace_founder_bootstraps_v2';

SELECT
    wm.workspace_id, wm.id AS membership_id, wm.user_id, wm.membership_status, wm.role,
    a.id AS assignment_id, a.assignment_version, a.baseline_code, a.status AS assignment_status,
    a.starts_at, a.expires_at,
    count(g.id) FILTER (WHERE g.status='active' AND g.access_level='operating') AS active_operating_grants,
    count(s.id) FILTER (WHERE s.scope_kind='workspace') AS workspace_scopes
FROM public.workspace_memberships wm
JOIN public.workspace_member_access_assignments a
  ON a.membership_id=wm.id AND a.workspace_id=wm.workspace_id
LEFT JOIN public.workspace_domain_access_grants g
  ON g.assignment_id=a.id AND g.workspace_id=a.workspace_id
LEFT JOIN public.workspace_access_scope_assignments s
  ON s.id=g.scope_assignment_id AND s.assignment_id=a.id AND s.workspace_id=a.workspace_id
WHERE wm.workspace_id=1 AND wm.id=1 AND wm.user_id=1 AND a.id=18
GROUP BY wm.workspace_id, wm.id, wm.user_id, wm.membership_status, wm.role,
         a.id, a.assignment_version, a.baseline_code, a.status, a.starts_at, a.expires_at;

SELECT id, workspace_id, membership_id, founder_user_id, assignment_id, assignment_version,
       permission_manifest_sha256, reason, created_by_user_id, created_at
FROM public.workspace_founder_bootstraps_v2
WHERE workspace_id=1;

SELECT domain_key, action_key, scope_assignment_id, status, requested_by_user_id,
       granted_by_user_id, approved_by_user_id, decided_by_user_id, decided_at,
       founder_bootstrap_id, decision_reason
FROM public.workspace_elevated_permission_grants
WHERE workspace_id=1 AND assignment_id=18
ORDER BY domain_key, action_key, id;

SELECT policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname='public' AND tablename='workspace_founder_bootstraps_v2'
ORDER BY policyname;
