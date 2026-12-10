-- TTL Data Governance DG-03 Registry and Retention Foundation.
-- APPLY ONLY on Neon branch ttl-02b04a-notifications-acceptance / neondb.
-- Execute as the approved Neon schema owner (not ttl_app_runtime).
-- No production configuration or branch is used by this script.
BEGIN;

DO $$
DECLARE
    missing_role boolean;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'DG03_WRONG_DATABASE: expected neondb, found %', current_database();
    END IF;
    IF NOT has_schema_privilege(current_user, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'DG03_SCHEMA_CREATE_REQUIRED: execute through the approved Neon schema owner';
    END IF;
    SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') INTO missing_role;
    IF missing_role THEN RAISE EXCEPTION 'DG03_RUNTIME_ROLE_MISSING'; END IF;
    IF (SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
        RAISE EXCEPTION 'DG03_RUNTIME_ROLE_NOT_LEAST_PRIVILEGE';
    END IF;
    IF (SELECT data_type FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspaces' AND column_name='id') IS DISTINCT FROM 'integer' THEN
        RAISE EXCEPTION 'DG03_WORKSPACE_ID_TYPE_MISMATCH';
    END IF;
    IF to_regprocedure('gen_random_uuid()') IS NULL
       OR NOT has_function_privilege('ttl_app_runtime', 'gen_random_uuid()', 'EXECUTE') THEN
        RAISE EXCEPTION 'DG03_UUID_FUNCTION_UNAVAILABLE: gen_random_uuid() must be executable by ttl_app_runtime';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname = ANY (ARRAY[
            'ttl_dg_record_catalogue_v2',
            'ttl_dg_classification_assignments_v2',
            'ttl_dg_retention_policies_v2',
            'ttl_dg_retention_policy_versions_v2'
        ])
    ) THEN
        RAISE EXCEPTION 'DG03_TARGET_OBJECT_COLLISION: one or more governance tables already exist; inspect before applying';
    END IF;
END $$;

CREATE TABLE public.ttl_dg_record_catalogue_v2 (
    record_type_code varchar(64) PRIMARY KEY,
    record_type_label varchar(160) NOT NULL,
    description varchar(1200) NOT NULL,
    product_domain varchar(64) NOT NULL,
    source_adapter_key varchar(96) NOT NULL,
    source_entity_kind varchar(96) NOT NULL,
    scope_kind varchar(24) NOT NULL DEFAULT 'WORKSPACE',
    default_classification varchar(24) NOT NULL,
    default_sensitivity varchar(24) NOT NULL,
    integrity_requirement varchar(32) NOT NULL,
    supported_actions jsonb NOT NULL DEFAULT '[]'::jsonb,
    adapter_contract_version varchar(32) NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    effective_from timestamptz NOT NULL DEFAULT now(),
    effective_until timestamptz NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_ttl_dg_catalogue_record_scope UNIQUE (record_type_code, scope_kind),
    CONSTRAINT ck_ttl_dg_catalogue_scope CHECK (scope_kind IN ('WORKSPACE','ACCOUNT_SECURITY','PLATFORM')),
    CONSTRAINT ck_ttl_dg_catalogue_classification CHECK (default_classification IN ('PUBLIC','INTERNAL','CONFIDENTIAL','RESTRICTED')),
    CONSTRAINT ck_ttl_dg_catalogue_sensitivity CHECK (default_sensitivity IN ('INTERNAL','CONFIDENTIAL','RESTRICTED')),
    CONSTRAINT ck_ttl_dg_catalogue_integrity CHECK (integrity_requirement IN ('STANDARD','HASH_VERIFIED','IMMUTABLE_REFERENCE')),
    CONSTRAINT ck_ttl_dg_catalogue_actions_array CHECK (jsonb_typeof(supported_actions) = 'array'),
    CONSTRAINT ck_ttl_dg_catalogue_effective_window CHECK (effective_until IS NULL OR effective_until > effective_from)
);

CREATE TABLE public.ttl_dg_classification_assignments_v2 (
    assignment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    record_type_code varchar(64) NOT NULL,
    scope_kind varchar(24) NOT NULL DEFAULT 'WORKSPACE',
    classification_level varchar(24) NOT NULL,
    sensitivity_level varchar(24) NOT NULL,
    rationale varchar(1000) NOT NULL,
    legal_basis_reference varchar(500) NULL,
    assignment_version integer NOT NULL DEFAULT 1,
    created_by_user_id integer NOT NULL,
    updated_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ttl_dg_classification_workspace FOREIGN KEY (workspace_id)
        REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_classification_record_scope FOREIGN KEY (record_type_code, scope_kind)
        REFERENCES public.ttl_dg_record_catalogue_v2(record_type_code, scope_kind) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_dg_classification_scope CHECK (scope_kind = 'WORKSPACE'),
    CONSTRAINT uq_ttl_dg_classification_workspace_record UNIQUE (workspace_id, record_type_code),
    CONSTRAINT ck_ttl_dg_classification_level CHECK (classification_level IN ('PUBLIC','INTERNAL','CONFIDENTIAL','RESTRICTED')),
    CONSTRAINT ck_ttl_dg_classification_sensitivity CHECK (sensitivity_level IN ('INTERNAL','CONFIDENTIAL','RESTRICTED')),
    CONSTRAINT ck_ttl_dg_classification_version CHECK (assignment_version >= 1),
    CONSTRAINT ck_ttl_dg_classification_rationale CHECK (char_length(btrim(rationale)) >= 5)
);

CREATE TABLE public.ttl_dg_retention_policies_v2 (
    policy_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    policy_key varchar(64) NOT NULL,
    record_type_code varchar(64) NOT NULL,
    scope_kind varchar(24) NOT NULL DEFAULT 'WORKSPACE',
    created_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ttl_dg_policy_workspace FOREIGN KEY (workspace_id)
        REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_dg_policy_record_scope FOREIGN KEY (record_type_code, scope_kind)
        REFERENCES public.ttl_dg_record_catalogue_v2(record_type_code, scope_kind) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_dg_policy_scope CHECK (scope_kind = 'WORKSPACE'),
    CONSTRAINT uq_ttl_dg_policy_workspace_key UNIQUE (workspace_id, policy_key),
    CONSTRAINT uq_ttl_dg_policy_workspace_id UNIQUE (workspace_id, policy_id),
    CONSTRAINT ck_ttl_dg_policy_key CHECK (policy_key ~ '^[a-z0-9][a-z0-9._-]{2,63}$')
);

CREATE TABLE public.ttl_dg_retention_policy_versions_v2 (
    policy_version_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    policy_id uuid NOT NULL,
    version_number integer NOT NULL,
    policy_name varchar(160) NOT NULL,
    policy_description varchar(2000) NULL,
    retention_mode varchar(24) NOT NULL,
    retention_period_days integer NULL,
    retention_start_event varchar(32) NOT NULL,
    basis_type varchar(32) NOT NULL,
    basis_reference varchar(500) NOT NULL,
    basis_description varchar(2000) NULL,
    status varchar(24) NOT NULL DEFAULT 'DRAFT',
    effective_from timestamptz NULL,
    change_reason varchar(500) NOT NULL,
    created_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ttl_dg_policy_version_parent FOREIGN KEY (workspace_id, policy_id)
        REFERENCES public.ttl_dg_retention_policies_v2(workspace_id, policy_id) ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_dg_policy_version UNIQUE (workspace_id, policy_id, version_number),
    CONSTRAINT ck_ttl_dg_policy_version_positive CHECK (version_number >= 1),
    CONSTRAINT ck_ttl_dg_retention_mode CHECK (retention_mode IN ('FIXED_PERIOD','INDEFINITE','REVIEW_REQUIRED')),
    CONSTRAINT ck_ttl_dg_retention_days CHECK (
        (retention_mode = 'FIXED_PERIOD' AND retention_period_days BETWEEN 1 AND 36500)
        OR (retention_mode IN ('INDEFINITE','REVIEW_REQUIRED') AND retention_period_days IS NULL)
    ),
    CONSTRAINT ck_ttl_dg_retention_start_event CHECK (retention_start_event IN (
        'RECORD_CREATED','RECORD_FINALIZED','RELATIONSHIP_CLOSED','CASE_CLOSED','RECEIVED'
    )),
    CONSTRAINT ck_ttl_dg_retention_basis CHECK (basis_type IN (
        'LAW','REGULATION','CONTRACT','INSTITUTIONAL_POLICY','OPERATIONAL'
    )),
    CONSTRAINT ck_ttl_dg_retention_status CHECK (status = 'DRAFT'),
    CONSTRAINT ck_ttl_dg_retention_basis_reference CHECK (char_length(btrim(basis_reference)) >= 3),
    CONSTRAINT ck_ttl_dg_retention_change_reason CHECK (char_length(btrim(change_reason)) >= 5)
);

-- Seed a platform-controlled allowlist. These are stable record-family and
-- adapter keys, not user-supplied SQL table names or dynamic query targets.
INSERT INTO public.ttl_dg_record_catalogue_v2 (
    record_type_code, record_type_label, description, product_domain,
    source_adapter_key, source_entity_kind, scope_kind, default_classification,
    default_sensitivity, integrity_requirement, supported_actions,
    adapter_contract_version, is_active
) VALUES
('WORKSPACE_IDENTITY','Workspace identity','Canonical workspace identity and description.','administration','workspace_settings_v2','workspace_identity','WORKSPACE','INTERNAL','INTERNAL','STANDARD','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('WORKSPACE_MEMBERSHIP','Workspace membership','Membership, access assignment and workspace participation records.','administration','administration_v2','workspace_membership','WORKSPACE','CONFIDENTIAL','CONFIDENTIAL','HASH_VERIFIED','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('INSTITUTIONAL_PROFILE','Institutional profile','Legal, organizational and institutional profile records.','administration','workspace_settings_v2','institutional_profile','WORKSPACE','CONFIDENTIAL','CONFIDENTIAL','STANDARD','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('WORKSPACE_PREFERENCES','Workspace preferences','Workspace regional and operational preference records.','administration','workspace_settings_v2','workspace_preferences','WORKSPACE','INTERNAL','INTERNAL','STANDARD','["CLASSIFY","RETAIN","DISPOSITION_REVIEW"]','1.0',true),
('PROVIDER_CONNECTION','Provider connection','External provider connection metadata and lifecycle records.','evidence_acquisition','provider_connections_v2','provider_connection','WORKSPACE','CONFIDENTIAL','CONFIDENTIAL','HASH_VERIFIED','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('BROKER_CONNECTION','Broker connection','Broker adapter and connection metadata; excludes credentials and secrets.','evidence_acquisition','provider_connections_v2','broker_connection','WORKSPACE','CONFIDENTIAL','RESTRICTED','HASH_VERIFIED','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('TRADING_RECORD','Trading record','Trading activity and account evidence records.','evidence_acquisition','desktop_trading_engine','trading_record','WORKSPACE','CONFIDENTIAL','CONFIDENTIAL','HASH_VERIFIED','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('REGISTERED_EVIDENCE','Registered evidence','Canonical registered evidence and integrity references.','evidence_registry','evidence_registry_v2','registered_evidence','WORKSPACE','CONFIDENTIAL','RESTRICTED','IMMUTABLE_REFERENCE','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('CLAIM_RECORD','Claim record','Canonical institutional claims and their governed state.','claim_operations','claim_operations_v2','claim_record','WORKSPACE','CONFIDENTIAL','CONFIDENTIAL','HASH_VERIFIED','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('CLAIM_SNAPSHOT','Claim snapshot','Immutable claim snapshots and versioned materialization records.','claim_operations','claim_operations_v2','claim_snapshot','WORKSPACE','CONFIDENTIAL','RESTRICTED','IMMUTABLE_REFERENCE','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('INVESTIGATION_CASE','Investigation case','Institutional investigation case records and governed findings.','iis','investigation_center_v2','investigation_case','WORKSPACE','RESTRICTED','RESTRICTED','IMMUTABLE_REFERENCE','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('INVESTIGATION_PRESERVATION','Investigation preservation','Case-scoped preservation instructions and canonical evidence links.','iis','investigation_center_v2','preservation_record','WORKSPACE','RESTRICTED','RESTRICTED','IMMUTABLE_REFERENCE','["CLASSIFY","RETAIN","PRESERVATION_REVIEW"]','1.0',true),
('WORKSPACE_AUDIT_EVENT','Workspace audit event','Workspace-scoped audit evidence and configuration decisions.','administration','audit_service','workspace_audit_event','WORKSPACE','RESTRICTED','RESTRICTED','IMMUTABLE_REFERENCE','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW"]','1.0',true),
('ACCOUNT_SECURITY_EVENT','Account security event','Account-level security audit evidence independent of workspace ownership.','account_security','audit_service','account_security_event','ACCOUNT_SECURITY','RESTRICTED','RESTRICTED','IMMUTABLE_REFERENCE','["PRESERVATION_REVIEW","ARCHIVE_REVIEW"]','1.0',true),
('PLATFORM_AUDIT_EVENT','Platform audit event','Platform-level audit evidence independent of any workspace.','administration','audit_service','platform_audit_event','PLATFORM','RESTRICTED','RESTRICTED','IMMUTABLE_REFERENCE','["PRESERVATION_REVIEW","ARCHIVE_REVIEW"]','1.0',true),
('NOTIFICATION_EVENT','Notification event','Source event receipts, inbox records and delivery audit references.','administration','notifications_v2','notification_event','WORKSPACE','INTERNAL','CONFIDENTIAL','HASH_VERIFIED','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('MARKET_ENVIRONMENT_RECORD','Market environment record','Market data observations, releases and source context records.','market_environment','market_environment_v2','market_environment_record','WORKSPACE','INTERNAL','CONFIDENTIAL','HASH_VERIFIED','["CLASSIFY","RETAIN","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('PROVIDER_REPORT','Provider report','Provider reporting artifacts and source lineage records.','provider_reporting','provider_reporting_engine','provider_report','WORKSPACE','CONFIDENTIAL','CONFIDENTIAL','HASH_VERIFIED','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true),
('PUBLIC_TRUST_RECORD','Public trust record','Public verification profile and publication records.','public_trust_layer','public_trust_layer_v2','public_trust_record','WORKSPACE','INTERNAL','CONFIDENTIAL','HASH_VERIFIED','["CLASSIFY","RETAIN","PRESERVATION_REVIEW","ARCHIVE_REVIEW","DISPOSITION_REVIEW"]','1.0',true);

-- Preserve the existing schema-owner control. Application runtime is granted
-- only explicit table operations after RLS policies are in place.
ALTER TABLE public.ttl_dg_record_catalogue_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_classification_assignments_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_retention_policies_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_retention_policy_versions_v2 ENABLE ROW LEVEL SECURITY;

CREATE POLICY ttl_dg_catalogue_runtime_read ON public.ttl_dg_record_catalogue_v2
    FOR SELECT TO ttl_app_runtime USING (is_active IS TRUE);

CREATE POLICY ttl_dg_classification_workspace_select ON public.ttl_dg_classification_assignments_v2
    FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_dg_classification_workspace_insert ON public.ttl_dg_classification_assignments_v2
    FOR INSERT TO ttl_app_runtime
    WITH CHECK (
        workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
        AND updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    );
CREATE POLICY ttl_dg_classification_workspace_update ON public.ttl_dg_classification_assignments_v2
    FOR UPDATE TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (
        workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND updated_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    );

CREATE POLICY ttl_dg_retention_policy_workspace_select ON public.ttl_dg_retention_policies_v2
    FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_dg_retention_policy_workspace_insert ON public.ttl_dg_retention_policies_v2
    FOR INSERT TO ttl_app_runtime
    WITH CHECK (
        workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    );

CREATE POLICY ttl_dg_retention_version_workspace_select ON public.ttl_dg_retention_policy_versions_v2
    FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_dg_retention_version_workspace_insert ON public.ttl_dg_retention_policy_versions_v2
    FOR INSERT TO ttl_app_runtime
    WITH CHECK (
        workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
        AND status = 'DRAFT'
    );

CREATE INDEX ix_ttl_dg_classification_workspace ON public.ttl_dg_classification_assignments_v2(workspace_id, record_type_code);
CREATE INDEX ix_ttl_dg_retention_policy_workspace ON public.ttl_dg_retention_policies_v2(workspace_id, created_at DESC);
CREATE INDEX ix_ttl_dg_retention_version_workspace_policy ON public.ttl_dg_retention_policy_versions_v2(workspace_id, policy_id, version_number DESC);

REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_record_catalogue_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_classification_assignments_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_retention_policies_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_dg_retention_policy_versions_v2 FROM PUBLIC, ttl_app_runtime;

GRANT SELECT ON TABLE public.ttl_dg_record_catalogue_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_dg_classification_assignments_v2 TO ttl_app_runtime;
GRANT INSERT (
    workspace_id, record_type_code, scope_kind,
    classification_level, sensitivity_level, rationale, legal_basis_reference,
    assignment_version, created_by_user_id, updated_by_user_id
) ON TABLE public.ttl_dg_classification_assignments_v2 TO ttl_app_runtime;
GRANT UPDATE (
    classification_level, sensitivity_level, rationale, legal_basis_reference,
    assignment_version, updated_by_user_id, updated_at
) ON TABLE public.ttl_dg_classification_assignments_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_dg_retention_policies_v2 TO ttl_app_runtime;
GRANT INSERT (workspace_id, policy_key, record_type_code, created_by_user_id)
    ON TABLE public.ttl_dg_retention_policies_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_dg_retention_policy_versions_v2 TO ttl_app_runtime;
GRANT INSERT (
    workspace_id, policy_id, version_number, policy_name,
    policy_description, retention_mode, retention_period_days,
    retention_start_event, basis_type, basis_reference, basis_description,
    effective_from, change_reason, created_by_user_id
) ON TABLE public.ttl_dg_retention_policy_versions_v2 TO ttl_app_runtime;

COMMENT ON TABLE public.ttl_dg_record_catalogue_v2 IS 'Platform-controlled, allowlisted record-family catalogue. Runtime is read-only; adapter keys are never used as dynamic SQL identifiers.';
COMMENT ON TABLE public.ttl_dg_classification_assignments_v2 IS 'Workspace-scoped classification and sensitivity assignments. Runtime has column-scoped INSERT/UPDATE and no DELETE/TRUNCATE privilege.';
COMMENT ON TABLE public.ttl_dg_retention_policies_v2 IS 'Workspace-scoped retention policy identities. Draft definitions do not trigger record-level evaluation or deletion.';
COMMENT ON TABLE public.ttl_dg_retention_policy_versions_v2 IS 'Append-only workspace-scoped retention policy draft versions. DG-03 permits DRAFT status only; runtime has column-scoped INSERT and no UPDATE/DELETE.';

COMMIT;
