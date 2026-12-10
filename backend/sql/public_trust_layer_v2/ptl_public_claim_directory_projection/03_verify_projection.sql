-- Read-only V2 contract verification, including exact parity against canonical bundle_json.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '8min';

DO $$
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
        RAISE EXCEPTION 'Snapshot RLS state differs from expected acceptance baseline.';
    END IF;
    IF NOT has_column_privilege('ttl_app_runtime','public.ucs_claim_snapshots','public_claim_directory_projection_json','SELECT') THEN
        RAISE EXCEPTION 'Runtime projection SELECT privilege is absent.';
    END IF;
END
$$;

WITH batch AS MATERIALIZED (
    SELECT
        id, workspace_id, claim_id, version_number, composite_snapshot_id,
        pg_column_size(public_claim_directory_projection_json)::bigint AS before_bytes,
        bundle_json
    FROM public.ucs_claim_snapshots
),
source_rows AS MATERIALIZED (
    SELECT
        b.*,
        CASE WHEN jsonb_typeof(b.bundle_json->'verification')='object'
             THEN b.bundle_json->'verification' ELSE '{}'::jsonb END AS verification_source,
        CASE WHEN jsonb_typeof(b.bundle_json->'evidence')='object'
             THEN b.bundle_json->'evidence' ELSE '{}'::jsonb END AS evidence_source,
        CASE WHEN jsonb_typeof(b.bundle_json->'observed_scope')='object'
             THEN b.bundle_json->'observed_scope' ELSE '{}'::jsonb END AS observed_scope_source
    FROM batch b
),
profile_choice AS MATERIALIZED (
    SELECT s.*,
        COALESCE(
            NULLIF(s.evidence_source->'evidence_profile','null'::jsonb),
            NULLIF(s.evidence_source->'evidenceProfile','null'::jsonb),
            NULLIF(s.evidence_source->'profile','null'::jsonb)
        ) AS evidence_profile_candidate
    FROM source_rows s
),
profile_rows AS MATERIALIZED (
    SELECT p.*,
        CASE WHEN jsonb_typeof(p.evidence_profile_candidate)='object'
             THEN p.evidence_profile_candidate ELSE p.evidence_source END AS evidence_profile,
        CASE WHEN jsonb_typeof(p.evidence_source->'observed_scope')='object'
             THEN p.evidence_source->'observed_scope' ELSE '{}'::jsonb END AS evidence_observed_scope,
        CASE WHEN jsonb_typeof(p.evidence_source->'provenance')='object'
             THEN p.evidence_source->'provenance' ELSE '{}'::jsonb END AS evidence_provenance
    FROM profile_choice p
),
resolved_rows AS MATERIALIZED (
    SELECT p.*,
        CASE WHEN jsonb_typeof(p.evidence_profile->'coverage')='object'
             THEN p.evidence_profile->'coverage' ELSE '{}'::jsonb END AS evidence_coverage
    FROM profile_rows p
),
projection_rows AS MATERIALIZED (
    SELECT
        r.id, r.workspace_id, r.claim_id, r.version_number, r.composite_snapshot_id,
        r.before_bytes,
        jsonb_build_object(
            'projection_version', 2,
            'projection_contract', 'PTL_PUBLIC_CLAIM_DIRECTORY_V2',
            'workspace_id', r.workspace_id,
            'claim_id', r.claim_id,
            'version_number', r.version_number,
            'composite_snapshot_id', r.composite_snapshot_id,
            'generated_at', r.bundle_json->'generated_at',
            'certificate_id', r.verification_source->'certificate_id',
            'verification', jsonb_build_object(
                'certificate_id', r.verification_source->'certificate_id',
                'state', COALESCE(NULLIF(r.verification_source->'state','null'::jsonb), NULLIF(r.verification_source->'verification_state','null'::jsonb)),
                'band', COALESCE(NULLIF(r.verification_source->'band','null'::jsonb), NULLIF(r.verification_source->'verification_band','null'::jsonb)),
                'score', COALESCE(NULLIF(r.verification_source->'score','null'::jsonb), NULLIF(r.verification_source->'verification_score','null'::jsonb)),
                'maximum', COALESCE(NULLIF(r.verification_source->'verification_maximum','null'::jsonb), NULLIF(r.verification_source->'maximum_points','null'::jsonb), NULLIF(r.verification_source->'maximum','null'::jsonb)),
                'version', COALESCE(NULLIF(r.verification_source->'version','null'::jsonb), NULLIF(r.verification_source->'tvs_version','null'::jsonb)),
                'generated_at', COALESCE(NULLIF(r.verification_source->'generated_at','null'::jsonb), NULLIF(r.verification_source->'issued_at','null'::jsonb)),
                'limitations', CASE WHEN jsonb_typeof(r.verification_source->'limitations')='array' THEN r.verification_source->'limitations' ELSE '[]'::jsonb END,
                'notes', CASE WHEN jsonb_typeof(r.verification_source->'notes')='array' THEN r.verification_source->'notes' ELSE '[]'::jsonb END
            ),
            'evidence', jsonb_build_object(
                'evidence_count', COALESCE(
                    NULLIF(r.evidence_profile->'registered_object_count','null'::jsonb),
                    NULLIF(r.evidence_profile->'registered_count','null'::jsonb),
                    NULLIF(r.evidence_profile->'total_objects','null'::jsonb),
                    NULLIF(r.evidence_profile->'evidence_count','null'::jsonb),
                    NULLIF(r.evidence_profile->'total_records','null'::jsonb),
                    NULLIF(r.evidence_source->'registered_object_count','null'::jsonb),
                    NULLIF(r.evidence_source->'registered_count','null'::jsonb),
                    NULLIF(r.evidence_source->'total_objects','null'::jsonb),
                    NULLIF(r.evidence_source->'evidence_count','null'::jsonb),
                    NULLIF(r.evidence_source->'total_records','null'::jsonb)
                ),
                'evidence_type_count', COALESCE(
                    NULLIF(r.evidence_profile->'evidence_type_count','null'::jsonb),
                    NULLIF(r.evidence_profile->'observed_class_count','null'::jsonb),
                    NULLIF(r.evidence_source->'evidence_type_count','null'::jsonb),
                    NULLIF(r.evidence_source->'observed_class_count','null'::jsonb)
                ),
                'source_count', COALESCE(
                    NULLIF(r.evidence_observed_scope->'source_count','null'::jsonb),
                    NULLIF(r.evidence_provenance->'source_count','null'::jsonb),
                    NULLIF(r.evidence_source->'source_count','null'::jsonb)
                ),
                'coverage_ratio', COALESCE(
                    NULLIF(r.evidence_coverage->'coverage_ratio','null'::jsonb),
                    NULLIF(r.evidence_coverage->'ratio','null'::jsonb),
                    NULLIF(r.evidence_profile->'coverage_ratio','null'::jsonb),
                    NULLIF(r.evidence_source->'coverage_ratio','null'::jsonb)
                ),
                'required_evidence_coverage_ratio', COALESCE(
                    NULLIF(r.evidence_coverage->'required_evidence_coverage_ratio','null'::jsonb),
                    NULLIF(r.evidence_profile->'required_evidence_coverage_ratio','null'::jsonb),
                    NULLIF(r.evidence_source->'required_evidence_coverage_ratio','null'::jsonb)
                ),
                'evidence_quality', COALESCE(
                    NULLIF(r.evidence_profile->'evidence_quality','null'::jsonb),
                    NULLIF(r.evidence_profile->'quality','null'::jsonb),
                    NULLIF(r.evidence_source->'evidence_quality','null'::jsonb),
                    NULLIF(r.evidence_source->'quality','null'::jsonb)
                )
            ),
            'observed_scope', jsonb_build_object(
                'period_start', r.observed_scope_source->'period_start',
                'period_end', r.observed_scope_source->'period_end',
                'asset_classes', r.observed_scope_source->'asset_classes',
                'symbols', r.observed_scope_source->'symbols',
                'strategies', r.observed_scope_source->'strategies',
                'currencies', r.observed_scope_source->'currencies',
                'jurisdictions', r.observed_scope_source->'jurisdictions',
                'evidence_types', r.observed_scope_source->'evidence_types'
            )
        ) AS projection_json
    FROM resolved_rows r
),
parity AS MATERIALIZED (
    SELECT
        stored.id,
        stored.public_claim_directory_projection_json AS stored_projection,
        expected.projection_json AS expected_projection
    FROM public.ucs_claim_snapshots stored
    JOIN projection_rows expected ON expected.id=stored.id
)
SELECT
    current_database() AS database_name,
    COUNT(*) AS total_snapshot_rows,
    COUNT(*) FILTER (WHERE stored_projection IS NULL) AS missing_projection_rows,
    COUNT(*) FILTER (WHERE stored_projection->>'projection_version'='1') AS projection_v1_rows_remaining,
    COUNT(*) FILTER (WHERE stored_projection->>'projection_version'='2') AS projection_v2_rows,
    COUNT(*) FILTER (WHERE stored_projection->>'projection_contract'='PTL_PUBLIC_CLAIM_DIRECTORY_V2') AS rows_with_v2_contract_marker,
    COUNT(*) FILTER (WHERE stored_projection IS NOT NULL AND (stored_projection->>'projection_version' IS DISTINCT FROM '2' OR stored_projection->>'projection_contract' IS DISTINCT FROM 'PTL_PUBLIC_CLAIM_DIRECTORY_V2')) AS unsupported_or_unmarked_projection_rows,
    COUNT(*) FILTER (WHERE jsonb_typeof(stored_projection) IS DISTINCT FROM 'object') AS non_object_projection_rows,
    COUNT(*) FILTER (WHERE jsonb_typeof(stored_projection->'verification') IS DISTINCT FROM 'object') AS non_object_verification_rows,
    COUNT(*) FILTER (WHERE jsonb_typeof(stored_projection->'evidence') IS DISTINCT FROM 'object') AS non_object_evidence_rows,
    COUNT(*) FILTER (WHERE jsonb_typeof(stored_projection->'observed_scope') IS DISTINCT FROM 'object') AS non_object_observed_scope_rows,
    COUNT(*) FILTER (WHERE CASE WHEN jsonb_typeof(stored_projection->'verification')='object' THEN ((SELECT COUNT(*) FROM jsonb_object_keys(stored_projection->'verification')) <> 9 OR NOT (stored_projection->'verification' ?& ARRAY['certificate_id','state','band','score','maximum','version','generated_at','limitations','notes'])) ELSE TRUE END) AS verification_key_set_mismatches,
    COUNT(*) FILTER (WHERE CASE WHEN jsonb_typeof(stored_projection->'evidence')='object' THEN ((SELECT COUNT(*) FROM jsonb_object_keys(stored_projection->'evidence')) <> 6 OR NOT (stored_projection->'evidence' ?& ARRAY['evidence_count','evidence_type_count','source_count','coverage_ratio','required_evidence_coverage_ratio','evidence_quality'])) ELSE TRUE END) AS evidence_key_set_mismatches,
    COUNT(*) FILTER (WHERE CASE WHEN jsonb_typeof(stored_projection->'observed_scope')='object' THEN ((SELECT COUNT(*) FROM jsonb_object_keys(stored_projection->'observed_scope')) <> 8 OR NOT (stored_projection->'observed_scope' ?& ARRAY['period_start','period_end','asset_classes','symbols','strategies','currencies','jurisdictions','evidence_types'])) ELSE TRUE END) AS observed_scope_key_set_mismatches,
    COUNT(*) FILTER (WHERE jsonb_typeof(stored_projection->'verification'->'notes') IS DISTINCT FROM 'array' OR jsonb_typeof(stored_projection->'verification'->'limitations') IS DISTINCT FROM 'array') AS non_array_verification_notes_or_limitations,
    COUNT(*) FILTER (WHERE octet_length(stored_projection::text) > 65536) AS oversized_projection_rows,
    COUNT(*) FILTER (WHERE stored_projection->>'workspace_id' IS DISTINCT FROM s.workspace_id::text) AS workspace_identity_mismatches,
    COUNT(*) FILTER (WHERE stored_projection->>'claim_id' IS DISTINCT FROM s.claim_id::text) AS claim_identity_mismatches,
    COUNT(*) FILTER (WHERE stored_projection->>'version_number' IS DISTINCT FROM s.version_number::text) AS version_identity_mismatches,
    COUNT(*) FILTER (WHERE stored_projection->>'composite_snapshot_id' IS DISTINCT FROM s.composite_snapshot_id) AS composite_snapshot_id_mismatches,
    COUNT(*) FILTER (WHERE stored_projection IS DISTINCT FROM expected_projection) AS projection_payload_mismatches,
    ROUND(AVG(octet_length(stored_projection::text))::numeric,1) AS average_projection_text_bytes,
    MAX(octet_length(stored_projection::text)) AS maximum_projection_text_bytes
FROM parity
JOIN public.ucs_claim_snapshots s ON s.id=parity.id;

SELECT
    workspace_id,
    COUNT(*) AS snapshot_rows,
    COUNT(*) FILTER (WHERE public_claim_directory_projection_json->>'projection_version'='2' AND public_claim_directory_projection_json->>'projection_contract'='PTL_PUBLIC_CLAIM_DIRECTORY_V2') AS valid_v2_rows,
    COUNT(*) FILTER (WHERE public_claim_directory_projection_json IS NULL) AS missing_rows,
    MIN(version_number) AS minimum_claim_version,
    MAX(version_number) AS maximum_claim_version
FROM public.ucs_claim_snapshots
GROUP BY workspace_id
ORDER BY workspace_id;

ROLLBACK;
