-- ACCEPTANCE TARGET: Neon project trading-truth-layer, branch ttl-02b04a-notifications-acceptance, database neondb, role neondb_owner.
-- Verify the Neon branch selector visually before running. PostgreSQL cannot
-- independently identify the Neon branch from current_database()/current_user.
-- Rebuild missing, legacy, or unmarked projections from canonical bundle_json.
-- Updates ONLY public_claim_directory_projection_json; bundle_json and
-- trust_projection_json are read-only sources and remain unchanged.
-- Run sequentially until batch_status = COMPLETE. Maximum 3 rows per run.
-- Do not run concurrently. A lock conflict times out visibly; no SKIP LOCKED.
BEGIN;
SET LOCAL lock_timeout = '5s';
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
        WHERE oid='public.ucs_claim_snapshots'::regclass AND relrowsecurity=TRUE
    ) THEN
        RAISE EXCEPTION 'STOP: snapshot RLS is not enabled.';
    END IF;
    IF NOT has_column_privilege(
        'ttl_app_runtime','public.ucs_claim_snapshots',
        'public_claim_directory_projection_json','SELECT'
    ) THEN
        RAISE EXCEPTION 'STOP: runtime projection SELECT privilege is absent.';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ucs_claim_snapshots'
          AND column_name='public_claim_directory_projection_json'
          AND data_type='jsonb' AND is_nullable='YES'
    ) THEN
        RAISE EXCEPTION 'STOP: nullable JSONB projection column is missing.';
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.ucs_claim_snapshots
        WHERE jsonb_typeof(bundle_json) IS DISTINCT FROM 'object'
    ) THEN
        RAISE EXCEPTION 'STOP: one or more canonical bundle_json values are not JSON objects.';
    END IF;
END
$$;

WITH pending AS MATERIALIZED (
    SELECT COUNT(*)::bigint AS pending_before
    FROM public.ucs_claim_snapshots
    WHERE public_claim_directory_projection_json IS NULL
       OR public_claim_directory_projection_json->>'projection_version' IS DISTINCT FROM '2'
       OR public_claim_directory_projection_json->>'projection_contract' IS DISTINCT FROM 'PTL_PUBLIC_CLAIM_DIRECTORY_V2'
       OR octet_length(public_claim_directory_projection_json::text) > 65536
),
batch AS MATERIALIZED (
    SELECT
        id, workspace_id, claim_id, version_number, composite_snapshot_id,
        public_claim_directory_projection_json AS old_projection,
        pg_column_size(public_claim_directory_projection_json)::bigint AS before_bytes,
        bundle_json
    FROM public.ucs_claim_snapshots
    WHERE public_claim_directory_projection_json IS NULL
       OR public_claim_directory_projection_json->>'projection_version' IS DISTINCT FROM '2'
       OR public_claim_directory_projection_json->>'projection_contract' IS DISTINCT FROM 'PTL_PUBLIC_CLAIM_DIRECTORY_V2'
       OR octet_length(public_claim_directory_projection_json::text) > 65536
    ORDER BY id
    LIMIT 3
    FOR UPDATE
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
updated AS (
    UPDATE public.ucs_claim_snapshots AS target
    SET public_claim_directory_projection_json = p.projection_json
    FROM projection_rows p
    WHERE target.id = p.id
      AND octet_length(p.projection_json::text) <= 65536
    RETURNING
        target.id AS snapshot_row_id,
        target.workspace_id,
        target.claim_id,
        target.version_number,
        p.before_bytes,
        pg_column_size(target.public_claim_directory_projection_json)::bigint AS after_bytes,
        octet_length(target.public_claim_directory_projection_json::text)::bigint AS after_text_bytes
),
updated_summary AS (
    SELECT
        COUNT(*)::bigint AS updated_rows,
        COALESCE(
            jsonb_agg(jsonb_build_object(
                'snapshot_row_id', snapshot_row_id,
                'workspace_id', workspace_id,
                'claim_id', claim_id,
                'version_number', version_number,
                'before_bytes', before_bytes,
                'after_bytes', after_bytes,
                'after_text_bytes', after_text_bytes,
                'reduction_percent', ROUND(100.0 * (before_bytes-after_bytes) / NULLIF(before_bytes,0), 1)
            ) ORDER BY snapshot_row_id), '[]'::jsonb
        ) AS batch_details
    FROM updated
),
projection_summary AS (
    SELECT
        COUNT(*)::bigint AS candidate_rows,
        COUNT(*) FILTER (WHERE octet_length(projection_json::text) > 65536)::bigint AS oversized_projection_candidates
    FROM projection_rows
)
SELECT
    CASE
        WHEN pending.pending_before = 0 THEN 'COMPLETE'
        WHEN updated_summary.updated_rows = 0 THEN 'NO_PROGRESS'
        WHEN pending.pending_before <= updated_summary.updated_rows THEN 'COMPLETE'
        ELSE 'PROGRESS'
    END AS batch_status,
    pending.pending_before AS projection_rows_requiring_rebuild_before,
    updated_summary.updated_rows,
    GREATEST(0, pending.pending_before-updated_summary.updated_rows) AS projection_rows_remaining_estimate,
    projection_summary.candidate_rows,
    projection_summary.oversized_projection_candidates,
    updated_summary.batch_details
FROM pending
CROSS JOIN updated_summary
CROSS JOIN projection_summary;

COMMIT;
