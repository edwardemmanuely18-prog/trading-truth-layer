-- PTL D08 acceptance apply. Add one publication audience constraint and install
-- the recipient resolver. No historical records are updated, deleted or reclassified.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='60s';
DO $ptl_d08_acceptance_apply_guard$
DECLARE v_bad_rows bigint;
BEGIN
    IF current_database() <> 'neondb' THEN RAISE EXCEPTION 'PTL_D08_APPLY_WRONG_DATABASE'; END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN RAISE EXCEPTION 'PTL_D08_APPLY_WRONG_ROLE'; END IF;
    IF to_regclass('public.ttl_ptl_publications_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publication_disclosure_snapshots_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_grants_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_D08_APPLY_REQUIRED_TABLES_MISSING';
    END IF;
    IF to_regprocedure('public.ttl_ptl08_reject_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'PTL_D08_APPLY_IMMUTABILITY_GUARD_MISSING';
    END IF;
    IF to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NOT NULL
       OR EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_publications_v2'::regclass
                  AND conname='ck_ttl_ptl08_publication_audience_purpose_v2') THEN
        RAISE EXCEPTION 'PTL_D08_APPLY_PARTIAL_OR_EXISTING_STATE_REQUIRES_RECONCILIATION';
    END IF;
    SELECT count(*) INTO v_bad_rows FROM public.ttl_ptl_publications_v2
      WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
         OR (audience_class IS NULL) <> (purpose_code IS NULL);
    IF v_bad_rows <> 0 THEN
        RAISE EXCEPTION 'PTL_D08_APPLY_UNSUPPORTED_EXISTING_PUBLICATION_AUDIENCE_ROWS: %', v_bad_rows;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls IS TRUE) THEN
        RAISE EXCEPTION 'PTL_D08_APPLY_ROLE_SECURITY_CONTRACT_INVALID';
    END IF;
END;
$ptl_d08_acceptance_apply_guard$;
LOCK TABLE public.ttl_ptl_publications_v2 IN ACCESS EXCLUSIVE MODE;
ALTER TABLE public.ttl_ptl_publications_v2
ADD CONSTRAINT ck_ttl_ptl08_publication_audience_purpose_v2 CHECK (
    (audience_class IS NULL AND purpose_code IS NULL) OR
    (audience_class='ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR
    (audience_class='REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR
    (audience_class='INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR
    (audience_class='MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR
    (audience_class='INTERNAL_USER' AND purpose_code='INTERNAL_OVERSIGHT')
);

CREATE FUNCTION public.ttl_ptl_resolve_recipient_access_v2(
    p_token_sha256 text,
    p_recipient_reference_sha256 text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
SET statement_timeout = '5s'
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
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RETURN NULL;
    END IF;
    IF p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_recipient_reference_sha256 IS NULL
       OR p_recipient_reference_sha256 !~ '^[0-9a-f]{64}$' THEN
        RETURN NULL;
    END IF;

    PERFORM set_config('ttl.ptl08_definer_access', 'true', true);
    SELECT d.disclosure_payload, g.workspace_id, g.publication_id, g.grant_id,
           g.disclosure_snapshot_id, g.publication_version, g.audience_class,
           g.purpose_code, g.recipient_reference_sha256
      INTO v_payload, v_workspace_id, v_publication_id, v_grant_id, v_snapshot_id,
           v_publication_version, v_audience_class, v_purpose_code, v_recipient_reference_sha256
      FROM public.ttl_ptl_recipient_grants_v2 g
      JOIN public.ttl_ptl_publications_v2 p
        ON p.workspace_id=g.workspace_id AND p.publication_id=g.publication_id
      JOIN public.ttl_ptl_publication_disclosure_snapshots_v2 d
        ON d.workspace_id=g.workspace_id AND d.snapshot_id=g.disclosure_snapshot_id
       AND d.disclosure_sha256=g.disclosure_sha256
      JOIN public.ttl_ptl_subjects_v2 s
        ON s.workspace_id=p.workspace_id AND s.subject_id=p.subject_id
     WHERE g.token_sha256=p_token_sha256
       AND g.expires_at > statement_timestamp()
       AND p.lifecycle_state='PUBLISHED'
       AND (p.valid_from IS NULL OR p.valid_from <= statement_timestamp())
       AND (p.valid_to IS NULL OR p.valid_to > statement_timestamp())
       AND p.publication_version=g.publication_version
       AND p.audience_class=g.audience_class
       AND p.purpose_code=g.purpose_code
       AND d.publication_version=g.publication_version
       AND d.audience_class=g.audience_class
       AND d.purpose_code=g.purpose_code
       AND p.source_profile_version=s.version
       AND s.profile_status='ACTIVE'
       AND g.audience_class IN ('ALLOCATOR','REGULATOR','INDEPENDENT_AUDITOR','MANAGEMENT_REPRESENTATIVE','INTERNAL_USER')
       AND g.recipient_reference_sha256=p_recipient_reference_sha256
       AND NOT EXISTS (
           SELECT 1 FROM public.ttl_ptl_recipient_grant_events_v2 r
            WHERE r.workspace_id=g.workspace_id AND r.grant_id=g.grant_id AND r.event_type='REVOKED'
       )
     LIMIT 1;

    IF v_payload IS NOT NULL THEN
        INSERT INTO public.ttl_ptl_recipient_access_events_v2 (
            workspace_id, publication_id, grant_id, disclosure_snapshot_id,
            publication_version, audience_class, purpose_code, recipient_reference_sha256
        ) VALUES (
            v_workspace_id, v_publication_id, v_grant_id, v_snapshot_id,
            v_publication_version, v_audience_class, v_purpose_code, v_recipient_reference_sha256
        );
    END IF;
    PERFORM set_config('ttl.ptl08_definer_access', '', true);
    RETURN v_payload;
END;
$ptl09_recipient$;
ALTER FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) FROM ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) TO ttl_app_runtime;
COMMENT ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) IS
    'PTL D08/D09 recipient resolver. Requires exact token and recipient-reference hashes; checks publication state, validity, source currency and revocation; appends successful access evidence.';
COMMIT;
SELECT 'PTL_D08_RECIPIENT_RESOLVER_AND_PUBLICATION_SCOPE_INSTALLED' AS installation_result,
       current_database() AS database_name, current_setting('neon.branch_id',true) AS branch_id;
