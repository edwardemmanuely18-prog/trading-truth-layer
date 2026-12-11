import { apiFetch } from "./api";

export type DashboardUpstreamDomain =
  | "evidence_acquisition"
  | "evidence_registry"
  | "claim_operations_tvs"
  | "trust_intelligence"
  | "institutional_investigation_centre"
  | "market_environment"
  | "public_trust_layer"
  | "administration";

export type DashboardSourceStatus =
  | "available"
  | "partial"
  | "stale"
  | "unavailable"
  | "not_authorized"
  | "not_reported"
  | "not_applicable";

export type DashboardOverviewSource = {
  domain: DashboardUpstreamDomain;
  status: DashboardSourceStatus;
  observed_at: string | null;
  source_updated_at: string | null;
  retrieved_at: string | null;
  source_reference: string | null;
  limitation_code: string | null;
  limitation_message: string | null;
};

export type DashboardEvidenceAcquisitionEngineSummary = {
  provider_definitions: number;
  eligible_validated_adapters: number | null;
  configured_connections: number;
  connected_connections: number;
  healthy_connections: number;
  verified_connections: number;
};

export type DashboardEvidenceAcquisitionSummary = {
  provider_definitions: number;
  provider_catalogue_scope: "application_runtime";
  eligible_validated_adapters: number | null;
  configured_connections: number;
  connected_connections: number;
  healthy_connections: number;
  verified_connections: number;
  latest_connection_record_updated_at: string | null;
  by_engine: Record<string, DashboardEvidenceAcquisitionEngineSummary>;
};



export type DashboardMarketEnvironmentSummary = {
  total_runs: number;
  succeeded_runs: number;
  failed_runs: number;
  pending_runs: number;
  running_runs: number;
  cancelled_runs: number;
  last_success_at: string | null;
};

export type DashboardDataGovernanceSummary = {
  eligible_record_families: number;
  classified_record_families: number;
  unclassified_record_families: number;
  coverage_percentage: number;
  is_complete: boolean;
  stored_assignments: number;
  assignments_outside_effective_window: number;
  assignments_without_active_catalogue_entry: number;
  retention_policy_count: number;
  retention_policy_status_counts: Record<string, number>;
};

export type DashboardTrustIntelligenceState = {
  current: string | null;
  historical: string | null;
  confidence: string | null;
  readiness: string | null;
  stability: string | null;
  trend: string | null;
  state_id: string | null;
};

export type DashboardTrustIntelligencePillarState = {
  label: string;
  current: string | null;
  confidence: string | null;
  readiness: string | null;
  stability: string | null;
  trend: string | null;
  verification_state: string | null;
  verification_band: string | null;
};

export type DashboardTrustIntelligenceSummary = {
  state: DashboardTrustIntelligenceState;
  pillar_states: Record<string, DashboardTrustIntelligencePillarState>;
  temporal_status: string | null;
  temporal_determination_state: string | null;
  temporal_owner: string | null;
  temporal_limitation: string | null;
  canonical_generated_at: string | null;
};

export type DashboardAdministrationSettingsSummary = {
  workspace_identity_configuration: string | null;
  regional_reporting_configuration: string | null;
  institutional_profile_configuration: string | null;
  notifications_configuration: string | null;
  data_governance_implementation_status: string | null;
  workspace_lifecycle_implementation_status: string | null;
  institutional_profile_readable: boolean;
  settings_audit_readable: boolean;
  last_settings_change_at: string | null;
};

export type DashboardAdministrationSummary = {
  data_governance: DashboardDataGovernanceSummary | null;
  settings: DashboardAdministrationSettingsSummary | null;
};

export type DashboardEvidenceRegistrySummary = {
  total_records: number;
  lifecycle_counts: Record<string, number>;
  provider_counts: Record<string, number>;
  evidence_type_counts: Record<string, number>;
};

export type DashboardTVSVerificationProjection = {
  available?: boolean | null;
  version?: string | null;
  verification_score?: number | null;
  verification_maximum?: number | null;
  assessed_verification_score?: number | null;
  assessed_verification_maximum?: number | null;
  score_basis?: string | null;
  verification_band?: string | null;
  verification_state?: string | null;
  evidence_score?: number | null;
  integrity_score?: number | null;
  governance_score?: number | null;
  transparency_score?: number | null;
  stability_score?: number | null;
  network_score?: number | null;
  review_score?: number | null;
  dispute_score?: number | null;
  evidence_maximum?: number | null;
  integrity_maximum?: number | null;
  governance_maximum?: number | null;
  transparency_maximum?: number | null;
  stability_maximum?: number | null;
  network_maximum?: number | null;
  review_maximum?: number | null;
  dispute_maximum?: number | null;
  component_states?: Record<string, string> | null;
  component_details?: Record<string, Record<string, unknown>> | null;
  certificate_id?: string | null;
  notes?: string[] | null;
  limitations?: string[] | null;
  registry_generated_at?: string | null;
  generated_at?: string | null;
};

export type DashboardClaimPortfolioItem = {
  claim_id: number;
  claim_number: number;
  claim_type: string;
  name: string;
  version_number: number;
  root_claim_id: number | null;
  parent_claim_id: number | null;
  version_relationship: string;
  lifecycle: string;
  visibility: string;
  snapshot_status: "available" | "no_current_hash_match" | "unavailable";
  snapshot_reference: string | null;
  snapshot_generated_at: string | null;
  verification: DashboardTVSVerificationProjection | null;
};

export type DashboardClaimsVerificationSummary = {
  total_logical_claims: number;
  lifecycle_counts: Record<string, number>;
  claims: DashboardClaimPortfolioItem[];
  page_limit: number;
  has_more: boolean;
  snapshot_projection_status: "available" | "unavailable" | "not_required";
};

export type DashboardOverviewProjection = {
  workspace_id: number;
  projection_id: string;
  projection_version: "1.0";
  generated_at: string;
  reporting_scope: {
    scope_kind: "workspace";
    workspace_id: number;
  };
  sources: DashboardOverviewSource[];
  data: {
    trust_intelligence: DashboardTrustIntelligenceSummary | null;
    evidence_acquisition: DashboardEvidenceAcquisitionSummary | null;
    evidence_registry: DashboardEvidenceRegistrySummary | null;
    claims_verification: DashboardClaimsVerificationSummary | null;
    market_environment: DashboardMarketEnvironmentSummary | null;
    administration: DashboardAdministrationSummary | null;
    institutional_posture: Record<string, unknown>[] | null;
    material_exceptions: Record<string, unknown>[] | null;
    accountable_actions: Record<string, unknown>[] | null;
  };
  limitations: string[];
};


export type DashboardClaimsVerificationOversightData = {
  total_logical_claims: number;
  lifecycle_counts: Record<string, number>;
  claim_type_counts: Record<string, number>;
  current_hash_matched_snapshot_count: number | null;
  no_current_hash_matched_snapshot_count: number | null;
  snapshot_revision_status_counts: Record<string, number> | null;
  no_immutable_revision_count: number | null;
  latest_revision_hash_mismatch_count: number | null;
  canonical_claim_hash_unavailable_count: number | null;
  current_claim_hash_missing_count: number | null;
  legacy_snapshot_reference_count: number | null;
  tvs_available_count: number | null;
  verification_state_counts: Record<string, number> | null;
  verification_band_counts: Record<string, number> | null;
  snapshot_projection_status: "available" | "unavailable" | "not_required";
};

export type DashboardClaimsVerificationOversightResponse = {
  source: DashboardOverviewSource;
  data: DashboardClaimsVerificationOversightData | null;
};

export function getDashboardV2ClaimsVerificationOversight(
  workspaceId: number,
): Promise<DashboardClaimsVerificationOversightResponse> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    throw new Error("A valid workspace ID is required.");
  }
  return apiFetch<DashboardClaimsVerificationOversightResponse>(
    `/workspaces/${workspaceId}/dashboard/v2/claims-verification-oversight`,
    { method: "GET", cache: "no-store" },
  );
}

export function getDashboardV2InstitutionalOverview(
  workspaceId: number,
): Promise<DashboardOverviewProjection> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    throw new Error("A valid workspace ID is required.");
  }

  return apiFetch<DashboardOverviewProjection>(
    `/workspaces/${workspaceId}/dashboard/v2/overview`,
    { method: "GET", cache: "no-store" },
  );
}
