-- ACCEPTANCE TARGET: Neon project trading-truth-layer, branch ttl-02b04a-notifications-acceptance, database neondb, role neondb_owner.
-- Verify the Neon branch selector visually before running. PostgreSQL cannot
-- independently identify the Neon branch from current_database()/current_user.
-- Final readiness gate. Read-only; requires every snapshot to use the V2 contract.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '60s';

DO $$
DECLARE
    invalid_rows BIGINT;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'STOP: expected database neondb; current database is %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'STOP: execute as neondb_owner; current role is %', current_user;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_class
        WHERE oid='public.ucs_claim_snapshots'::regclass
          AND relrowsecurity=TRUE AND relforcerowsecurity=FALSE
    ) THEN
        RAISE EXCEPTION 'Snapshot RLS state differs from expected baseline.';
    END IF;
    IF NOT has_column_privilege('ttl_app_runtime','public.ucs_claim_snapshots','public_claim_directory_projection_json','SELECT') THEN
        RAISE EXCEPTION 'Runtime projection SELECT privilege is absent.';
    END IF;

    SELECT COUNT(*) INTO invalid_rows
    FROM public.ucs_claim_snapshots
    WHERE public_claim_directory_projection_json IS NULL
       OR public_claim_directory_projection_json->>'projection_version' IS DISTINCT FROM '2'
       OR public_claim_directory_projection_json->>'projection_contract' IS DISTINCT FROM 'PTL_PUBLIC_CLAIM_DIRECTORY_V2'
       OR jsonb_typeof(public_claim_directory_projection_json) IS DISTINCT FROM 'object'
       OR jsonb_typeof(public_claim_directory_projection_json->'verification') IS DISTINCT FROM 'object'
       OR jsonb_typeof(public_claim_directory_projection_json->'evidence') IS DISTINCT FROM 'object'
       OR jsonb_typeof(public_claim_directory_projection_json->'observed_scope') IS DISTINCT FROM 'object'
       OR CASE WHEN jsonb_typeof(public_claim_directory_projection_json->'verification')='object' THEN ((SELECT COUNT(*) FROM jsonb_object_keys(public_claim_directory_projection_json->'verification')) <> 9 OR NOT (public_claim_directory_projection_json->'verification' ?& ARRAY['certificate_id','state','band','score','maximum','version','generated_at','limitations','notes'])) ELSE TRUE END
       OR CASE WHEN jsonb_typeof(public_claim_directory_projection_json->'evidence')='object' THEN ((SELECT COUNT(*) FROM jsonb_object_keys(public_claim_directory_projection_json->'evidence')) <> 6 OR NOT (public_claim_directory_projection_json->'evidence' ?& ARRAY['evidence_count','evidence_type_count','source_count','coverage_ratio','required_evidence_coverage_ratio','evidence_quality'])) ELSE TRUE END
       OR CASE WHEN jsonb_typeof(public_claim_directory_projection_json->'observed_scope')='object' THEN ((SELECT COUNT(*) FROM jsonb_object_keys(public_claim_directory_projection_json->'observed_scope')) <> 8 OR NOT (public_claim_directory_projection_json->'observed_scope' ?& ARRAY['period_start','period_end','asset_classes','symbols','strategies','currencies','jurisdictions','evidence_types'])) ELSE TRUE END
       OR jsonb_typeof(public_claim_directory_projection_json->'verification'->'notes') IS DISTINCT FROM 'array'
       OR jsonb_typeof(public_claim_directory_projection_json->'verification'->'limitations') IS DISTINCT FROM 'array'
       OR octet_length(public_claim_directory_projection_json::text) > 65536
       OR public_claim_directory_projection_json->>'workspace_id' IS DISTINCT FROM workspace_id::text
       OR public_claim_directory_projection_json->>'claim_id' IS DISTINCT FROM claim_id::text
       OR public_claim_directory_projection_json->>'version_number' IS DISTINCT FROM version_number::text
       OR public_claim_directory_projection_json->>'composite_snapshot_id' IS DISTINCT FROM composite_snapshot_id
       OR public_claim_directory_projection_json->>'generated_at' IS DISTINCT FROM bundle_json->>'generated_at'
       OR public_claim_directory_projection_json->>'certificate_id' IS DISTINCT FROM bundle_json #>> '{verification,certificate_id}';

    IF invalid_rows <> 0 THEN
        RAISE EXCEPTION 'PTL V2 directory projection is not ready: % invalid rows remain.', invalid_rows;
    END IF;
END
$$;

SELECT
    current_database() AS database_name,
    COUNT(*) AS validated_snapshot_rows,
    COUNT(*) FILTER (WHERE public_claim_directory_projection_json->>'projection_contract'='PTL_PUBLIC_CLAIM_DIRECTORY_V2') AS rows_with_v2_contract,
    COUNT(*) FILTER (WHERE octet_length(public_claim_directory_projection_json::text)<=65536) AS rows_within_size_limit,
    has_column_privilege('ttl_app_runtime','public.ucs_claim_snapshots','public_claim_directory_projection_json','SELECT') AS runtime_projection_select,
    'PTL_ACCEPTANCE_DIRECTORY_PROJECTION_V2_FINAL_READY' AS verification_result
FROM public.ucs_claim_snapshots;

ROLLBACK;
