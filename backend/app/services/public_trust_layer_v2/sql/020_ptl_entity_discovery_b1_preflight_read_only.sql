-- TTL PTL Entity Discovery B1 — READ-ONLY Neon preflight.
-- Run before the apply script. This script performs SELECTs only.

SELECT
    current_database() AS database_name,
    current_user AS database_role,
    current_setting('server_version_num') AS server_version_num,
    current_setting('ttl.workspace_id', true) AS ttl_workspace_context,
    current_setting('ttl.user_id', true) AS ttl_user_context;

WITH required_objects(object_name, object_kind) AS (
    VALUES
        ('public.workspaces', 'table'),
        ('public.users', 'table'),
        ('public.ttl_ptl_subjects_v2', 'table'),
        ('public.iec_institutional_profiles', 'table'),
        ('public.v2_evidence_registry', 'table')
),
object_status AS (
    SELECT
        object_name,
        object_kind,
        to_regclass(object_name) IS NOT NULL AS exists_now
    FROM required_objects
)
SELECT * FROM object_status ORDER BY object_name;

SELECT
    r.rolname AS role_name,
    r.rolsuper AS is_superuser,
    r.rolbypassrls AS bypasses_rls
FROM pg_roles r
WHERE r.rolname = 'ttl_app_runtime';

-- Runtime role must exist, must not be a superuser, and must not have
-- BYPASSRLS. FORCE ROW LEVEL SECURITY cannot constrain a bypass role.
SELECT
    EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') AS role_exists,
    COALESCE((SELECT rolsuper FROM pg_roles WHERE rolname = 'ttl_app_runtime'), true) AS is_superuser,
    COALESCE((SELECT rolbypassrls FROM pg_roles WHERE rolname = 'ttl_app_runtime'), true) AS bypasses_rls;

-- Verify the parent column types used by the six new tables and composite FKs.
WITH expected_columns(table_name, column_name, expected_udt_name) AS (
    VALUES
        ('workspaces', 'id', 'int4'),
        ('users', 'id', 'int4'),
        ('ttl_ptl_subjects_v2', 'workspace_id', 'int4'),
        ('ttl_ptl_subjects_v2', 'subject_id', 'uuid'),
        ('iec_institutional_profiles', 'workspace_id', 'int4'),
        ('iec_institutional_profiles', 'institutional_profile_id', 'varchar'),
        ('v2_evidence_registry', 'workspace_id', 'int4'),
        ('v2_evidence_registry', 'canonical_evidence_id', 'varchar'),
        ('v2_evidence_registry', 'evidence_version', 'int4'),
        ('v2_evidence_registry', 'evidence_hash', 'varchar')
)
SELECT
    e.table_name,
    e.column_name,
    e.expected_udt_name,
    c.udt_name AS actual_udt_name,
    c.udt_name = e.expected_udt_name AS type_verified
FROM expected_columns e
LEFT JOIN information_schema.columns c
  ON c.table_schema = 'public'
 AND c.table_name = e.table_name
 AND c.column_name = e.column_name
ORDER BY e.table_name, e.column_name;

WITH target_tables(table_name) AS (
    VALUES
        ('ttl_ptl_entity_discovery_runs_v2'),
        ('ttl_ptl_entity_discovery_candidates_v2'),
        ('ttl_ptl_entity_source_identifiers_v2'),
        ('ttl_ptl_entity_evidence_observations_v2'),
        ('ttl_ptl_source_relationship_observations_v2'),
        ('ttl_ptl_entity_discovery_decisions_v2')
)
SELECT
    table_name,
    to_regclass('public.' || table_name) IS NOT NULL AS already_exists
FROM target_tables
ORDER BY table_name;

-- Verify the exact parent key contracts required by the composite tenant FKs.
SELECT
    'PTL subject workspace identity' AS contract,
    EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'ttl_ptl_subjects_v2'
          AND c.contype IN ('u', 'p')
          AND pg_get_constraintdef(c.oid) LIKE '%UNIQUE (workspace_id, subject_id)%'
    ) AS verified
UNION ALL
SELECT
    'IEC profile workspace identity',
    EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'iec_institutional_profiles'
          AND c.contype IN ('u', 'p')
          AND pg_get_constraintdef(c.oid) LIKE '%UNIQUE (workspace_id, institutional_profile_id)%'
    )
UNION ALL
SELECT
    'Evidence Registry canonical identity',
    EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'v2_evidence_registry'
          AND c.contype = 'p'
          AND pg_get_constraintdef(c.oid) LIKE '%PRIMARY KEY (canonical_evidence_id)%'
    );

-- Read-only acceptance interpretation:
-- 1. All five required parent objects must exist.
-- 2. ttl_app_runtime must exist.
-- 3. All six target tables must be absent (this is a first-install migration).
-- 4. All three parent-key contracts must return verified=true.
-- 5. Execute the apply script only against the intended Neon database.
