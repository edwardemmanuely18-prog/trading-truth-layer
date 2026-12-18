-- Additive TI workspace-history sidecar. Never mutates canonical UCS snapshot data.
CREATE TABLE public.ucs_ti_history_projections (
 workspace_id integer NOT NULL,
 claim_id bigint NOT NULL,
 version_number integer NOT NULL,
 composite_snapshot_id varchar(255) NOT NULL,
 projection_schema_version smallint NOT NULL DEFAULT 1,
 snapshot_revision_id varchar(36) NULL,
 source_kind varchar(24) NOT NULL,
 source_claim_hash varchar(128) NULL,
 source_hash_verified boolean NOT NULL DEFAULT false,
 source_projection_version smallint NULL,
 analytics_available boolean NOT NULL DEFAULT false,
 analytics_json jsonb NOT NULL DEFAULT '{}'::jsonb,
 performance_json jsonb NOT NULL DEFAULT '{}'::jsonb,
 verification_json jsonb NOT NULL DEFAULT '{}'::jsonb,
 claim_intelligence_json jsonb NOT NULL DEFAULT '{}'::jsonb,
 coverage_json jsonb NOT NULL DEFAULT '{}'::jsonb,
 projection_status varchar(16) NOT NULL DEFAULT 'PARTIAL',
 missing_fields jsonb NOT NULL DEFAULT '[]'::jsonb,
 source_generated_at timestamptz NULL,
 projected_at timestamptz NOT NULL DEFAULT now(),
 created_at timestamptz NOT NULL DEFAULT now(),
 CONSTRAINT pk_ucs_ti_history_projections PRIMARY KEY (workspace_id, claim_id, version_number, composite_snapshot_id, projection_schema_version),
 CONSTRAINT fk_ucs_ti_history_projection_revision_scope FOREIGN KEY (snapshot_revision_id, workspace_id, claim_id, version_number) REFERENCES public.ucs_claim_snapshot_revisions(snapshot_revision_id, workspace_id, claim_id, version_number) ON DELETE RESTRICT,
 CONSTRAINT ck_ucs_ti_history_projection_workspace_positive CHECK (workspace_id > 0),
 CONSTRAINT ck_ucs_ti_history_projection_claim_positive CHECK (claim_id > 0),
 CONSTRAINT ck_ucs_ti_history_projection_version_positive CHECK (version_number > 0),
 CONSTRAINT ck_ucs_ti_history_projection_schema_positive CHECK (projection_schema_version > 0),
 CONSTRAINT ck_ucs_ti_history_projection_source_kind CHECK (source_kind IN ('IMMUTABLE_REVISION', 'LEGACY_SNAPSHOT')),
 CONSTRAINT ck_ucs_ti_history_projection_provenance CHECK (
  (source_kind = 'IMMUTABLE_REVISION' AND snapshot_revision_id IS NOT NULL AND source_claim_hash ~ '^[0-9a-fA-F]{64}$' AND source_hash_verified = TRUE)
  OR (source_kind = 'LEGACY_SNAPSHOT' AND snapshot_revision_id IS NULL AND source_claim_hash IS NULL AND source_hash_verified = FALSE)
 ),
 CONSTRAINT ck_ucs_ti_history_projection_analytics_object CHECK (jsonb_typeof(analytics_json) = 'object'),
 CONSTRAINT ck_ucs_ti_history_projection_performance_object CHECK (jsonb_typeof(performance_json) = 'object'),
 CONSTRAINT ck_ucs_ti_history_projection_verification_object CHECK (jsonb_typeof(verification_json) = 'object'),
 CONSTRAINT ck_ucs_ti_history_projection_claim_intelligence_object CHECK (jsonb_typeof(claim_intelligence_json) = 'object'),
 CONSTRAINT ck_ucs_ti_history_projection_coverage_object CHECK (jsonb_typeof(coverage_json) = 'object'),
 CONSTRAINT ck_ucs_ti_history_projection_missing_fields_array CHECK (jsonb_typeof(missing_fields) = 'array'),
 CONSTRAINT ck_ucs_ti_history_projection_status CHECK (projection_status IN ('COMPLETE', 'PARTIAL'))
);
CREATE UNIQUE INDEX uq_ucs_ti_history_projection_revision_version ON public.ucs_ti_history_projections(workspace_id, snapshot_revision_id, projection_schema_version) WHERE snapshot_revision_id IS NOT NULL;
CREATE INDEX ix_ucs_ti_history_projection_claim_lookup ON public.ucs_ti_history_projections(workspace_id, claim_id, version_number, projection_schema_version);
ALTER TABLE public.ucs_ti_history_projections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ucs_ti_history_projections FORCE ROW LEVEL SECURITY;
CREATE POLICY p_ucs_ti_history_projection_select_workspace ON public.ucs_ti_history_projections FOR SELECT TO ttl_app_runtime USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY p_ucs_ti_history_projection_insert_workspace ON public.ucs_ti_history_projections FOR INSERT TO ttl_app_runtime WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
REVOKE ALL ON TABLE public.ucs_ti_history_projections FROM PUBLIC;
GRANT SELECT, INSERT ON TABLE public.ucs_ti_history_projections TO ttl_app_runtime;
CREATE OR REPLACE FUNCTION public.ttl_ti_history_projection_reject_row_mutation()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER AS $function$
BEGIN
 RAISE EXCEPTION 'ucs_ti_history_projections is append-only; UPDATE/DELETE are prohibited' USING ERRCODE = '55000';
END;
$function$;
CREATE OR REPLACE FUNCTION public.ttl_ti_history_projection_reject_truncate()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER AS $function$
BEGIN
 RAISE EXCEPTION 'ucs_ti_history_projections is append-only; TRUNCATE is prohibited' USING ERRCODE = '55000';
END;
$function$;
REVOKE ALL ON FUNCTION public.ttl_ti_history_projection_reject_row_mutation() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_history_projection_reject_truncate() FROM PUBLIC;
CREATE TRIGGER trg_ucs_ti_history_projection_no_row_mutation BEFORE UPDATE OR DELETE ON public.ucs_ti_history_projections FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_history_projection_reject_row_mutation();
CREATE TRIGGER trg_ucs_ti_history_projection_no_truncate BEFORE TRUNCATE ON public.ucs_ti_history_projections FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_ti_history_projection_reject_truncate();
COMMENT ON TABLE public.ucs_ti_history_projections IS 'Append-only tenant-scoped TI workspace-history read model; canonical UCS snapshots remain authoritative.';
