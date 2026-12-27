-- PTL recipient-specific report-file access governance preflight.
-- READ ONLY. Run against the explicitly approved non-production acceptance database
-- as schema owner before applying 026. Never run this script against Production.
DO $preflight$
DECLARE
    v_existing text[];
BEGIN
    SELECT array_agg(x.name ORDER BY x.name) INTO v_existing
    FROM unnest(ARRAY[
        'ttl_ptl_artifact_access_requests_v2',
        'ttl_ptl_artifact_access_grants_v2',
        'ttl_ptl_artifact_access_events_v2'
    ]) AS x(name)
    WHERE to_regclass('public.' || x.name) IS NOT NULL;

    IF v_existing IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_PREFLIGHT_TARGET_EXISTS: %. Inspect existing objects; do not overwrite.', v_existing;
    END IF;

    IF to_regclass('public.ttl_ptl_artifacts_v2') IS NULL
       OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
       OR to_regclass('public.users') IS NULL
       OR to_regclass('public.workspaces') IS NULL THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_PREFLIGHT_REQUIRED_PARENT_MISSING';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_artifacts_v2'::regclass
          AND contype='p'
          AND pg_get_constraintdef(oid) LIKE 'PRIMARY KEY (workspace_id, artifact_id, artifact_version)%'
    ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_PREFLIGHT_ARTIFACT_COMPOSITE_KEY_MISMATCH';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
          AND conname='uq_ttl_ptl_recipient_registration_workspace_id_v2'
    ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_PREFLIGHT_RECIPIENT_COMPOSITE_KEY_MISSING';
    END IF;

    RAISE NOTICE 'PTL_FILE_ACCESS_PREFLIGHT_PASS: additive targets absent; parent keys present. No data changed.';
END;
$preflight$;
