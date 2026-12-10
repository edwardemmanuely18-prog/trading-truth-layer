-- PTL D08 recipient audience restriction (forward-only).
-- Execute only after 015 preflight PASS, on the isolated ttl244_acceptance DB,
-- as neondb_owner. This file is never run by the package installer.
BEGIN;
DO $ptld08_apply_guard$
DECLARE v_bad_rows bigint; v_def text; v_fn oid;
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTLD08_APPLY_WRONG_DATABASE: expected ttl244_acceptance';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTLD08_APPLY_WRONG_ROLE';
    END IF;
    IF to_regclass('public.ttl_ptl_publications_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publication_disclosure_snapshots_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_grants_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NULL THEN
        RAISE EXCEPTION 'PTLD08_APPLY_REQUIRED_TABLES_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
        RAISE EXCEPTION 'PTLD08_APPLY_RUNTIME_ROLE_MISSING';
    END IF;
    SELECT count(*) INTO v_bad_rows FROM (
        SELECT audience_class FROM public.ttl_ptl_publications_v2 WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
        UNION ALL SELECT audience_class FROM public.ttl_ptl_publication_disclosure_snapshots_v2 WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
        UNION ALL SELECT audience_class FROM public.ttl_ptl_recipient_grants_v2 WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
        UNION ALL SELECT audience_class FROM public.ttl_ptl_recipient_access_events_v2 WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
    ) q;
    IF v_bad_rows > 0 THEN
        RAISE EXCEPTION 'PTLD08_APPLY_UNSUPPORTED_AUDIENCE_ROWS_FOUND: %; stop without deleting/reclassifying records', v_bad_rows;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_publication_disclosure_snapshots_v2'::regclass AND conname='ck_ttl_ptl08_disclosure_audience_purpose_v2')
       OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_recipient_grants_v2'::regclass AND conname='ck_ttl_ptl08_grant_audience_purpose_v2')
       OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_recipient_access_events_v2'::regclass AND conname='ck_ttl_ptl09_access_audience_purpose_v2') THEN
        RAISE EXCEPTION 'PTLD08_APPLY_CONSTRAINT_BASELINE_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE (c.conrelid='public.ttl_ptl_publication_disclosure_snapshots_v2'::regclass AND c.conname='ck_ttl_ptl08_disclosure_audience_purpose_v2')
           OR (c.conrelid='public.ttl_ptl_recipient_grants_v2'::regclass AND c.conname='ck_ttl_ptl08_grant_audience_purpose_v2')
        GROUP BY c.conrelid
        HAVING bool_or(pg_get_constraintdef(c.oid) ILIKE '%PUBLIC%' OR pg_get_constraintdef(c.oid) ILIKE '%AUTHORIZED_EXTERNAL%')
            OR NOT bool_and(pg_get_constraintdef(c.oid) ILIKE '%ALLOCATOR%'
                AND pg_get_constraintdef(c.oid) ILIKE '%REGULATOR%'
                AND pg_get_constraintdef(c.oid) ILIKE '%INDEPENDENT_AUDITOR%'
                AND pg_get_constraintdef(c.oid) ILIKE '%MANAGEMENT_REPRESENTATIVE%'
                AND pg_get_constraintdef(c.oid) ILIKE '%INTERNAL_USER%')
    ) THEN
        RAISE EXCEPTION 'PTLD08_APPLY_SNAPSHOT_OR_GRANT_CONSTRAINT_NOT_D08_RESTRICTED';
    END IF;
    IF (
        SELECT count(*) FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
          AND c.conname='ck_ttl_ptl09_access_audience_purpose_v2'
          AND pg_get_constraintdef(c.oid) ILIKE '%PUBLIC%'
          AND pg_get_constraintdef(c.oid) ILIKE '%AUTHORIZED_EXTERNAL%'
    ) <> 1 THEN
        RAISE EXCEPTION 'PTLD08_APPLY_ACCESS_LEDGER_CONSTRAINT_NOT_EXPECTED_SQL005_BASELINE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_publications_v2'::regclass AND conname='ck_ttl_ptl08_publication_audience_purpose_v2') THEN
        RAISE EXCEPTION 'PTLD08_APPLY_PUBLICATION_AUDIENCE_CONSTRAINT_ALREADY_PRESENT';
    END IF;
    v_fn := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_fn IS NULL THEN
        RAISE EXCEPTION 'PTLD08_APPLY_RECIPIENT_RESOLVER_MISSING_OR_SIGNATURE_DRIFTED';
    END IF;
    SELECT pg_get_functiondef(v_fn) INTO v_def;
    IF v_def NOT ILIKE '%SECURITY DEFINER%'
       OR v_def NOT ILIKE '%search_path%pg_catalog, public%'
       OR v_def NOT ILIKE '%session_user <> ''ttl_app_runtime''%'
       OR v_def NOT ILIKE '%current_user <> ''neondb_owner''%'
       OR v_def NOT ILIKE '%p_token_sha256 !~ ''^[0-9a-f]{64}$''%'
       OR v_def NOT ILIKE '%g.expires_at > statement_timestamp()%'
       OR v_def NOT ILIKE '%p.lifecycle_state = ''PUBLISHED''%'
       OR v_def NOT ILIKE '%p.valid_from%'
       OR v_def NOT ILIKE '%p.valid_to%'
       OR v_def NOT ILIKE '%p.publication_version = g.publication_version%'
       OR v_def NOT ILIKE '%p.audience_class = g.audience_class%'
       OR v_def NOT ILIKE '%p.purpose_code = g.purpose_code%'
       OR v_def NOT ILIKE '%d.publication_version = g.publication_version%'
       OR v_def NOT ILIKE '%d.audience_class = g.audience_class%'
       OR v_def NOT ILIKE '%d.purpose_code = g.purpose_code%'
       OR v_def NOT ILIKE '%p.source_profile_version = s.version%'
       OR v_def NOT ILIKE '%s.profile_status = ''ACTIVE''%'
       OR v_def NOT ILIKE '%g.audience_class = ''PUBLIC'' OR%'
       OR v_def NOT ILIKE '%p_recipient_reference_sha256 IS NOT NULL%'
       OR v_def NOT ILIKE '%g.recipient_reference_sha256 = p_recipient_reference_sha256%'
       OR v_def NOT ILIKE '%event_type = ''REVOKED''%'
       OR v_def NOT ILIKE '%INSERT INTO public.ttl_ptl_recipient_access_events_v2%'
       OR v_def NOT ILIKE '%ttl.ptl08_definer_access%'
    THEN
        RAISE EXCEPTION 'PTLD08_APPLY_RECIPIENT_RESOLVER_BASELINE_NOT_CONFIRMED';
    END IF;
END;
$ptld08_apply_guard$;

LOCK TABLE public.ttl_ptl_publications_v2,
           public.ttl_ptl_publication_disclosure_snapshots_v2,
           public.ttl_ptl_recipient_grants_v2,
           public.ttl_ptl_recipient_access_events_v2
IN ACCESS EXCLUSIVE MODE;

ALTER TABLE public.ttl_ptl_publications_v2
    ADD CONSTRAINT ck_ttl_ptl08_publication_audience_purpose_v2
    CHECK (
        (audience_class IS NULL AND purpose_code IS NULL) OR
        (audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR
        (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR
        (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR
        (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR
        (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')
    );

ALTER TABLE public.ttl_ptl_recipient_access_events_v2
    DROP CONSTRAINT ck_ttl_ptl09_access_audience_purpose_v2;
ALTER TABLE public.ttl_ptl_recipient_access_events_v2
    ADD CONSTRAINT ck_ttl_ptl09_access_audience_purpose_v2 
-- D08 allowed named recipient classes and purpose combinations.
CHECK (
    (audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR
    (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR
    (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR
    (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR
    (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')
);

CREATE OR REPLACE FUNCTION public.ttl_ptl_resolve_recipient_access_v2(
    p_token_sha256 text,
    p_recipient_reference_sha256 text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ptl09_recipient$
DECLARE
    v_payload jsonb;
    v_workspace_id integer;
    v_publication_id uuid;
    v_grant_id uuid;
    v_snapshot_id uuid;
    v_publication_version integer;
    v_audience_class varchar(32);
    v_purpose_code varchar(64);
    v_recipient_reference_sha256 varchar(64);
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN
        RETURN NULL;
    END IF;
    IF p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RETURN NULL;
    END IF;

    PERFORM set_config('ttl.ptl08_definer_access', 'true', true);
    SELECT
        d.disclosure_payload,
        g.workspace_id,
        g.publication_id,
        g.grant_id,
        g.disclosure_snapshot_id,
        g.publication_version,
        g.audience_class,
        g.purpose_code,
        g.recipient_reference_sha256
    INTO
        v_payload,
        v_workspace_id,
        v_publication_id,
        v_grant_id,
        v_snapshot_id,
        v_publication_version,
        v_audience_class,
        v_purpose_code,
        v_recipient_reference_sha256
    FROM public.ttl_ptl_recipient_grants_v2 g
    JOIN public.ttl_ptl_publications_v2 p
      ON p.workspace_id = g.workspace_id AND p.publication_id = g.publication_id
    JOIN public.ttl_ptl_publication_disclosure_snapshots_v2 d
      ON d.workspace_id = g.workspace_id AND d.snapshot_id = g.disclosure_snapshot_id
     AND d.disclosure_sha256 = g.disclosure_sha256
    JOIN public.ttl_ptl_subjects_v2 s
      ON s.workspace_id = p.workspace_id AND s.subject_id = p.subject_id
    WHERE g.token_sha256 = p_token_sha256
      AND g.expires_at > statement_timestamp()
      AND p.lifecycle_state = 'PUBLISHED'
      AND (p.valid_from IS NULL OR p.valid_from <= statement_timestamp())
      AND (p.valid_to IS NULL OR p.valid_to > statement_timestamp())
      AND p.publication_version = g.publication_version
      AND p.audience_class = g.audience_class
      AND p.purpose_code = g.purpose_code
      AND d.publication_version = g.publication_version
      AND d.audience_class = g.audience_class
      AND d.purpose_code = g.purpose_code
      AND p.source_profile_version = s.version
      AND s.profile_status = 'ACTIVE'
      AND g.audience_class IN (
          'ALLOCATOR', 'REGULATOR', 'INDEPENDENT_AUDITOR',
          'MANAGEMENT_REPRESENTATIVE', 'INTERNAL_USER'
      )
      AND p_recipient_reference_sha256 IS NOT NULL
      AND g.recipient_reference_sha256 = p_recipient_reference_sha256
      AND NOT EXISTS (
          SELECT 1 FROM public.ttl_ptl_recipient_grant_events_v2 r
          WHERE r.workspace_id = g.workspace_id AND r.grant_id = g.grant_id AND r.event_type = 'REVOKED'
      )
    LIMIT 1;

    IF v_payload IS NOT NULL THEN
        INSERT INTO public.ttl_ptl_recipient_access_events_v2 (
            workspace_id,
            publication_id,
            grant_id,
            disclosure_snapshot_id,
            publication_version,
            audience_class,
            purpose_code,
            recipient_reference_sha256
        ) VALUES (
            v_workspace_id,
            v_publication_id,
            v_grant_id,
            v_snapshot_id,
            v_publication_version,
            v_audience_class,
            v_purpose_code,
            v_recipient_reference_sha256
        );
    END IF;

    PERFORM set_config('ttl.ptl08_definer_access', '', true);
    RETURN v_payload;
END;
$ptl09_recipient$;

REVOKE ALL ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) TO ttl_app_runtime;

COMMIT;
