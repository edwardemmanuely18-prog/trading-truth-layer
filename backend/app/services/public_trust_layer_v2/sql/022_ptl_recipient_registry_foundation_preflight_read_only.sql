-- TTL PTL Recipient Registry Foundation V1
-- Read-only preflight. Run only through the TTL Database Target Router.
-- Expected target: notifications_acceptance / neondb / PostgreSQL 17.12.

BEGIN;
SET TRANSACTION READ ONLY;

DO $preflight$
DECLARE
    v_db text := current_database();
    v_role text := current_user;
    v_branch text := current_setting('neon.branch_id', true);
    v_project text := current_setting('neon.project_id', true);
    v_present integer;
BEGIN
    IF v_db <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_PREFLIGHT_DATABASE_MISMATCH: %', v_db;
    END IF;
    IF v_role <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_PREFLIGHT_REQUIRES_SCHEMA_OWNER: %', v_role;
    END IF;
    IF v_branch IS DISTINCT FROM 'br-round-dust-al1pfdjf' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_PREFLIGHT_BRANCH_MISMATCH';
    END IF;
    IF v_project IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_PREFLIGHT_PROJECT_MISMATCH';
    END IF;
    IF current_setting('transaction_read_only') <> 'on' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_PREFLIGHT_NOT_READ_ONLY';
    END IF;

    IF to_regclass('public.workspaces') IS NULL OR to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_PREFLIGHT_BASE_TABLE_MISSING';
    END IF;

    SELECT count(*) INTO v_present
    FROM unnest(ARRAY[
        'ttl_ptl_recipient_entities_v2',
        'ttl_ptl_workspace_recipient_registrations_v2',
        'ttl_ptl_workspace_recipient_events_v2'
    ]) AS expected(table_name)
    WHERE to_regclass('public.' || expected.table_name) IS NOT NULL;

    IF v_present <> 0 AND v_present <> 3 THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_PARTIAL_INSTALL_DETECTED: % of 3 tables exist; stop for reconciliation', v_present;
    END IF;

    IF v_present = 3 THEN
        RAISE NOTICE 'PTL recipient registry tables already exist. Do not reapply blindly; run the V1 postcheck and reconcile.';
    ELSE
        RAISE NOTICE 'PTL recipient registry foundation is absent and eligible for additive installation.';
    END IF;

    RAISE NOTICE 'PTL_RECIPIENT_REGISTRY_PREFLIGHT_PASS target=notifications_acceptance db=% role=% branch=% project=%', v_db, v_role, v_branch, v_project;
END;
$preflight$;

ROLLBACK;
