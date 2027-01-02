-- Safe rollback posture for the Notifications V2 platform email pause.
-- This rollback intentionally does NOT restore email sends, unsuppress prior deliveries,
-- alter member consent, or drop the database guard. It leaves the platform fail-closed.
UPDATE public.ttl_notifications_platform_delivery_policy_v2
   SET workspace_email_enabled = false,
       policy_version = policy_version + 1,
       updated_at = now()
 WHERE singleton_id IS TRUE
   AND workspace_email_enabled IS TRUE;
