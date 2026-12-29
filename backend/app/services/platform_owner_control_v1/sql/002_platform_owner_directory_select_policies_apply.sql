-- Additive, SELECT-only policies for the platform owner control centre.
-- The API sets ttl.platform_owner_directory only after verifying the authenticated
-- browser session, MFA, workspace-1 founder bootstrap and active V2 owner baseline.
-- No existing tenant policy is modified and no data is changed.

-- Preflight separately verifies that ttl_app_runtime exists before applying.
DROP POLICY IF EXISTS ttl_platform_owner_directory_workspaces_select_v1 ON public.workspaces;
CREATE POLICY ttl_platform_owner_directory_workspaces_select_v1
    ON public.workspaces FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_memberships_select_v1 ON public.workspace_memberships;
CREATE POLICY ttl_platform_owner_directory_memberships_select_v1
    ON public.workspace_memberships FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_assignments_select_v1 ON public.workspace_member_access_assignments;
CREATE POLICY ttl_platform_owner_directory_assignments_select_v1
    ON public.workspace_member_access_assignments FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_profiles_select_v1 ON public.workspace_access_profiles;
CREATE POLICY ttl_platform_owner_directory_profiles_select_v1
    ON public.workspace_access_profiles FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_profile_versions_select_v1 ON public.workspace_access_profile_versions;
CREATE POLICY ttl_platform_owner_directory_profile_versions_select_v1
    ON public.workspace_access_profile_versions FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_founder_bootstraps_select_v1 ON public.workspace_founder_bootstraps_v2;
CREATE POLICY ttl_platform_owner_directory_founder_bootstraps_select_v1
    ON public.workspace_founder_bootstraps_v2 FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_billing_mappings_select_v1 ON public.ttl_billing_account_workspaces_v2;
CREATE POLICY ttl_platform_owner_directory_billing_mappings_select_v1
    ON public.ttl_billing_account_workspaces_v2 FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_billing_accounts_select_v1 ON public.ttl_billing_accounts_v2;
CREATE POLICY ttl_platform_owner_directory_billing_accounts_select_v1
    ON public.ttl_billing_accounts_v2 FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_subscriptions_select_v1 ON public.ttl_subscriptions_v2;
CREATE POLICY ttl_platform_owner_directory_subscriptions_select_v1
    ON public.ttl_subscriptions_v2 FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_plan_versions_select_v1 ON public.ttl_plan_versions_v2;
CREATE POLICY ttl_platform_owner_directory_plan_versions_select_v1
    ON public.ttl_plan_versions_v2 FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');

DROP POLICY IF EXISTS ttl_platform_owner_directory_price_versions_select_v1 ON public.ttl_price_versions_v2;
CREATE POLICY ttl_platform_owner_directory_price_versions_select_v1
    ON public.ttl_price_versions_v2 FOR SELECT TO ttl_app_runtime
    USING (current_setting('ttl.platform_owner_directory', true) = 'true');


-- Platform-owner audit reads are limited to the owner-console directory access events.
DROP POLICY IF EXISTS ttl_platform_owner_directory_audit_select_v1 ON public.audit_events;
CREATE POLICY ttl_platform_owner_directory_audit_select_v1
    ON public.audit_events FOR SELECT TO ttl_app_runtime
    USING (
        current_setting('ttl.platform_owner_audit_read', true) = 'true'
        AND provenance_scope = 'PLATFORM'
        AND workspace_id IS NULL
        AND event_type = 'PLATFORM_OWNER_DIRECTORY_READ'
        AND entity_type = 'platform_owner_resource'
    );
