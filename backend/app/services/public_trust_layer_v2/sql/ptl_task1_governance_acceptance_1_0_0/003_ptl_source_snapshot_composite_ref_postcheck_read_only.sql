BEGIN READ ONLY;

-- TTL PTL Source Snapshot Composite Reference Repair 1.0.0
-- READ-ONLY POSTCHECK. Run only after the guarded apply commits.

DO $ptl_source_ref_postcheck$
DECLARE
    v_index_count integer;
    v_owner text;
    v_rls boolean;
    v_force_rls boolean;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_POSTCHECK_WRONG_DATABASE';
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_POSTCHECK_WRONG_ROLE';
    END IF;
    SELECT count(*) INTO v_index_count
      FROM pg_catalog.pg_index i
      JOIN pg_catalog.pg_class ix ON ix.oid=i.indexrelid
      JOIN pg_catalog.pg_class tbl ON tbl.oid=i.indrelid
      JOIN pg_catalog.pg_namespace n ON n.oid=tbl.relnamespace
     WHERE n.nspname='public'
       AND tbl.relname='ttl_ptl_publication_snapshots_v2'
       AND ix.relname='uq_ttl_ptl08_source_snapshot_ref_v2'
       AND i.indisunique IS TRUE AND i.indisvalid IS TRUE AND i.indisready IS TRUE
       AND pg_catalog.pg_get_indexdef(i.indexrelid) ILIKE
           '%(workspace_id, publication_id, publication_version, snapshot_id, snapshot_sha256)%';
    IF v_index_count <> 1 THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_POSTCHECK_EXPECTED_EXACTLY_ONE_VALID_UNIQUE_INDEX: got %', v_index_count;
    END IF;
    SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity
      INTO v_owner, v_rls, v_force_rls
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_ptl_publication_snapshots_v2';
    IF v_owner <> 'neondb_owner' OR v_rls IS NOT TRUE OR v_force_rls IS NOT TRUE THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_POSTCHECK_PARENT_TABLE_OWNER_OR_RLS_CHANGED';
    END IF;
    RAISE NOTICE 'PTL_SOURCE_REF_POSTCHECK_PASS: exact composite unique reference exists; parent owner and forced RLS preserved';
END;
$ptl_source_ref_postcheck$;

SELECT current_database() AS database_name,
       current_user AS operator_role,
       pg_catalog.pg_get_indexdef('public.uq_ttl_ptl08_source_snapshot_ref_v2'::regclass) AS index_definition,
       (SELECT count(*) FROM public.ttl_ptl_publication_snapshots_v2) AS existing_source_snapshot_rows,
       'PTL_SOURCE_REF_POSTCHECK_PASS_READ_ONLY' AS result;

COMMIT;
