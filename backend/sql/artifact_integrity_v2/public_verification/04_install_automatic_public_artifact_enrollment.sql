-- TTL AIV2 Product-Wide Automatic Artifact Proof Enrollment 1.0.4
-- INSTALL/UPGRADE ONLY on the approved notifications_acceptance branch,
-- using the approved Database Target Router and neondb_owner role.
-- This script preserves all existing rows/events and never touches PDF bytes,
-- immutable storage, publication flags, or external-access flags.
BEGIN;

DO $guard$
DECLARE
    v_required integer;
    v_duplicate boolean;
    v_ptl_fk_definition text;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_WRONG_DATABASE_OR_ROLE';
    END IF;
    IF current_setting('transaction_read_only') <> 'off' THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_READ_ONLY_TRANSACTION';
    END IF;
    IF to_regclass('public.ttl_artifact_public_verification_grants_v2') IS NULL
       OR to_regclass('public.ttl_artifact_public_verification_events_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_signing_keys_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_signing_key_events_v2') IS NULL THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_REQUIRED_TABLE_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls) THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_RUNTIME_ROLE_INVALID_OR_BYPASSES_RLS';
    END IF;
    SELECT count(*) INTO v_required
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public'
      AND c.relname IN (
        'ttl_artifact_public_verification_grants_v2',
        'ttl_artifact_public_verification_events_v2',
        'ttl_artifact_integrity_records_v2',
        'ttl_artifact_integrity_signing_keys_v2',
        'ttl_artifact_integrity_signing_key_events_v2'
      )
      AND c.relrowsecurity AND c.relforcerowsecurity;
    IF v_required <> 5 THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_RLS_MUST_REMAIN_ENABLED_AND_FORCED';
    END IF;
    SELECT pg_get_constraintdef(oid) INTO v_ptl_fk_definition
    FROM pg_constraint
    WHERE conrelid = 'public.ttl_artifact_public_verification_grants_v2'::regclass
      AND conname = 'fk_ttl_artifact_public_verification_ptl_artifact_v2'
      AND contype = 'f';
    IF v_ptl_fk_definition IS NULL
       OR v_ptl_fk_definition NOT LIKE '%REFERENCES ttl_ptl_artifacts_v2%' THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_EXPECTED_CROSS_DATABASE_PTL_FK_MISSING_OR_CHANGED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.ttl_artifact_public_verification_grants_v2'::regclass
          AND conname = 'fk_ttl_artifact_public_verification_integrity_v2'
          AND contype = 'f'
          AND pg_get_constraintdef(oid) LIKE '%REFERENCES ttl_artifact_integrity_records_v2%'
    ) THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_INTEGRITY_RECORD_FK_MISSING_OR_CHANGED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.ttl_artifact_public_verification_events_v2'::regclass
          AND conname = 'fk_ttl_artifact_public_verification_event_grant_v2'
          AND contype = 'f'
    ) THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_EXISTING_EVENT_GRANT_FK_MISSING_OR_CHANGED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger tg
        WHERE tg.tgrelid = 'public.ttl_artifact_public_verification_grants_v2'::regclass
          AND tg.tgname = 'trg_ttl_artifact_public_verification_grants_immutable_v2'
          AND NOT tg.tgisinternal AND tg.tgenabled = 'O'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_trigger tg
        WHERE tg.tgrelid = 'public.ttl_artifact_public_verification_events_v2'::regclass
          AND tg.tgname = 'trg_ttl_artifact_public_verification_events_immutable_v2'
          AND NOT tg.tgisinternal AND tg.tgenabled = 'O'
    ) THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_APPEND_ONLY_GUARD_MISSING_OR_DISABLED';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.ttl_artifact_public_verification_events_v2'::regclass
          AND conname = 'fk_ttl_artifact_public_verification_event_grant_workspace_v2'
    ) THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_EVENT_FK_ALREADY_EXISTS_RECONCILE_BEFORE_RETRY';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND policyname IN (
            'ttl_app_runtime_ptl_pv_grant_reference_sel_v2',
            'ttl_app_runtime_ptl_pv_evt_reference_sel_v2',
            'ttl_artifact_integrity_records_public_ptl_reference_v2'
          )
    ) THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_POLICY_NAME_COLLISION_RECONCILE_BEFORE_RETRY';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM public.ttl_artifact_public_verification_grants_v2
        GROUP BY verification_id HAVING count(*) > 1
    ) INTO v_duplicate;
    IF v_duplicate THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_DUPLICATE_REFERENCE_IDS_REQUIRE_RECONCILIATION';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_grants_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_grants_v2', 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_events_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_events_v2', 'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_keys_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_key_events_v2', 'SELECT')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_grants_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_grants_v2', 'DELETE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_grants_v2', 'TRUNCATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_events_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_events_v2', 'DELETE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_events_v2', 'TRUNCATE') THEN
        RAISE EXCEPTION 'AIV2_AUTO_PROOF_RUNTIME_PRIVILEGES_MISSING_OR_EXCESSIVE';
    END IF;
END
$guard$;

-- The old FK points from the AIV2 branch to its local copy of the PTL table.
-- PTL source rows are authoritative in the separate Production database. The
-- service validates the exact source row in the authenticated Production
-- Session and binds it to the exact signed AIV2 identity before inserting a
-- proof. A cross-branch FK cannot enforce that relationship and blocks fresh
-- reports; dropping this constraint does not delete or rewrite any row.
ALTER TABLE public.ttl_artifact_public_verification_grants_v2
    DROP CONSTRAINT fk_ttl_artifact_public_verification_ptl_artifact_v2;

-- Certificate references remain populated for TVS-linked artifacts, but are
-- nullable for eligible institutional claim reports that have no TVS certificate.
ALTER TABLE public.ttl_artifact_public_verification_grants_v2
    ALTER COLUMN certificate_id DROP NOT NULL;
ALTER TABLE public.ttl_artifact_public_verification_events_v2
    ALTER COLUMN certificate_id DROP NOT NULL;

-- Keep every event tied to a real grant, including rows with no certificate id.
ALTER TABLE public.ttl_artifact_public_verification_events_v2
    ADD CONSTRAINT fk_ttl_artifact_public_verification_event_grant_workspace_v2
    FOREIGN KEY (workspace_id, verification_id)
    REFERENCES public.ttl_artifact_public_verification_grants_v2(workspace_id, verification_id)
    ON DELETE RESTRICT;

-- The UUIDv4 public reference must resolve to exactly one grant across workspaces.
CREATE UNIQUE INDEX uq_ttl_artifact_public_verification_reference_v2
    ON public.ttl_artifact_public_verification_grants_v2(verification_id);

-- Narrow bearer capability: each anonymous request can read one proof UUID only.
CREATE POLICY ttl_app_runtime_ptl_pv_grant_reference_sel_v2
ON public.ttl_artifact_public_verification_grants_v2
FOR SELECT TO ttl_app_runtime
USING (
    verification_id = NULLIF(current_setting('ttl.public_verification_verification_id', true), '')::uuid
);

CREATE POLICY ttl_app_runtime_ptl_pv_evt_reference_sel_v2
ON public.ttl_artifact_public_verification_events_v2
FOR SELECT TO ttl_app_runtime
USING (
    verification_id = NULLIF(current_setting('ttl.public_verification_verification_id', true), '')::uuid
);

CREATE POLICY ttl_artifact_integrity_records_public_ptl_reference_v2
ON public.ttl_artifact_integrity_records_v2
FOR SELECT TO ttl_app_runtime
USING (
    EXISTS (
        SELECT 1
        FROM public.ttl_artifact_public_verification_grants_v2 AS g
        WHERE g.verification_id = NULLIF(current_setting('ttl.public_verification_verification_id', true), '')::uuid
          AND g.workspace_id = ttl_artifact_integrity_records_v2.workspace_id
          AND g.integrity_artifact_id = ttl_artifact_integrity_records_v2.artifact_id
          AND g.integrity_artifact_version = ttl_artifact_integrity_records_v2.artifact_version
          AND g.manifest_sha256 = ttl_artifact_integrity_records_v2.manifest_sha256
          AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
          AND NOT EXISTS (
              SELECT 1
              FROM public.ttl_artifact_public_verification_events_v2 AS e
              WHERE e.workspace_id = g.workspace_id
                AND e.verification_id = g.verification_id
                AND e.event_type = 'REVOKED'
          )
    )
);

COMMENT ON POLICY ttl_app_runtime_ptl_pv_grant_reference_sel_v2
ON public.ttl_artifact_public_verification_grants_v2
IS 'Anonymous read capability is limited to the single opaque proof UUID established transaction-locally by the public artifact verifier.';
COMMENT ON POLICY ttl_artifact_integrity_records_public_ptl_reference_v2
ON public.ttl_artifact_integrity_records_v2
IS 'Expose only the exact signed AIV2 record bound to the active opaque public artifact proof reference.';

COMMIT;
