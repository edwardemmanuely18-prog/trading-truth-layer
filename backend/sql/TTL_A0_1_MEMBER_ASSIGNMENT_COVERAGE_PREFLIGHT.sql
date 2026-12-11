-- TTL A0.1 read-only preflight.
-- This query does not create, update, revoke, or delete any records.
-- Run only when intentionally inspecting the target Neon branch.

WITH membership_assignment_state AS (
    SELECT
        m.workspace_id,
        m.membership_status,
        m.id AS membership_id,
        active_assignment.id AS active_assignment_id
    FROM public.workspace_memberships AS m
    LEFT JOIN LATERAL (
        SELECT a.id
        FROM public.workspace_member_access_assignments AS a
        WHERE a.workspace_id = m.workspace_id
          AND a.membership_id = m.id
          AND a.status = 'active'
          AND (a.starts_at IS NULL OR a.starts_at <= CURRENT_TIMESTAMP)
          AND (a.expires_at IS NULL OR a.expires_at > CURRENT_TIMESTAMP)
        ORDER BY a.assignment_version DESC, a.id DESC
        LIMIT 1
    ) AS active_assignment ON TRUE
)
SELECT
    workspace_id,
    membership_status,
    COUNT(*) AS membership_count,
    COUNT(active_assignment_id) AS memberships_with_effective_assignment,
    COUNT(*) - COUNT(active_assignment_id) AS memberships_missing_effective_assignment
FROM membership_assignment_state
GROUP BY workspace_id, membership_status
ORDER BY workspace_id, membership_status;
