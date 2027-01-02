import { apiFetch, browserFetch } from "./api";
import { isIISAccessPurposeHeaderByteSafe, normalizeIISAccessPurposeHeaderValue } from "./iis-text-integrity";

export type PTLSubjectType = "INSTITUTION" | "FUND" | "STRATEGY" | "ACCOUNT";
export type PTLSubjectStatus = "DRAFT" | "ACTIVE" | "ARCHIVED";

export type PTLSubject = {
  subject_id: string;
  workspace_id: number;
  subject_type: PTLSubjectType;
  iec_institutional_profile_id: string | null;
  workspace_account_id: string | null;
  subject_code: string;
  account_identity?: PTLAccountIdentityProjection | null;
  display_name: string;
  legal_name: string | null;
  jurisdiction: string | null;
  website_url: string | null;
  description: string | null;
  profile_status: PTLSubjectStatus;
  version: number;
  created_at: string | null;
  updated_at: string | null;
};

export type PTLAccountIdentityProjection = {
  workspace_id: number;
  workspace_account_id: string;
  provider_id: string;
  provider_name: string;
  platform: string | null;
  environment: string;
  provider_account_id_masked: string;
  account_name: string | null;
  account_type: string | null;
  currency: string | null;
  identity_state: "DISCOVERED" | "VERIFIED" | "STALE" | "REVOKED" | "UNKNOWN" | string;
  first_seen_at: string | null;
  last_seen_at: string | null;
  source_count: number;
  active_source_count: number;
  active_provider_connection_count: number;
  active_provider_source_context_count: number;
  active_authoritative_binding_count: number;
  broker_account_reconciliation: {
    state: "NOT_RECONCILED" | string;
    notice: string;
  };
};

export type PTLAccountSubjectCandidate = PTLAccountIdentityProjection & {
  already_linked: boolean;
  available_for_profile: boolean;
  eligibility_state: "ALREADY_LINKED" | "AVAILABLE" | "IDENTITY_NOT_VERIFIED" | "AUTHORITATIVE_SOURCE_BINDING_REQUIRED" | string;
};

export type PTLAccountSubjectCandidateList = {
  workspace_id: number;
  items: PTLAccountSubjectCandidate[];
  page: number;
  page_size: number;
  total: number;
  has_more: boolean;
  source_of_truth: "INSTITUTIONAL_SOURCE_TOPOLOGY" | string;
  broker_account_reconciliation: "NOT_RECONCILED" | string;
};

export type PTLAccountSubjectCreate = {
  workspace_account_id: string;
};

export type PTLSubjectList = {
  items: PTLSubject[];
  page: number;
  page_size: number;
  total: number;
  has_more: boolean;
};

export type PTLSubjectDetail = PTLSubject & {
  profile_configuration: PTLProfileConfiguration;
};

export type PTLRelationship = {
  relationship_id: string;
  workspace_id: number;
  source_subject_id: string;
  target_subject_id: string;
  relationship_type: string;
  effective_from: string;
  effective_to: string | null;
  status: "ACTIVE" | "ENDED";
  created_at: string | null;
};

export type PTLRelationshipGraph = {
  workspace_id: number;
  subject_id: string;
  items: PTLRelationship[];
  subjects: PTLSubject[];
  scan: {
    edge_limit: number;
    edges_returned: number;
    truncated: boolean;
  };
};

export type PTLProfileConfiguration = {
  version: number;
  included_sections: string[];
  section_order: string[];
  available_sections: string[];
  updated_at: string | null;
};


export type PTLOwnershipEntity = {
  entity_ref: string;
  entity_type: "LEGAL_ENTITY" | "NATURAL_PERSON" | "TRUST" | "OTHER";
  display_name: string;
  legal_name?: string | null;
  jurisdiction?: string | null;
  registration_authority?: string | null;
  registration_reference?: string | null;
  notes?: string | null;
};

export type PTLOwnershipRelationship = {
  relationship_ref: string;
  source_kind: "ENTITY" | "SUBJECT";
  source_entity_ref?: string | null;
  target_kind: "ENTITY" | "SUBJECT";
  target_entity_ref?: string | null;
  relationship_type: "SHAREHOLDER_OF" | "BENEFICIAL_OWNER_OF" | "CONTROLS" | "PARENT_OF" | "VOTING_RIGHTS_HOLDER_OF" | "NOMINEE_FOR" | "TRUSTEE_OF" | "SETTLOR_OF" | "BENEFICIARY_OF";
  ownership_nature: "DIRECT" | "INDIRECT" | "NOT_APPLICABLE" | "UNKNOWN";
  percentage_basis: "SHARE_CAPITAL" | "VOTING_RIGHTS" | "PROFIT_OR_ECONOMIC_INTEREST" | "OTHER" | "NOT_STATED";
  percentage?: string | null;
  effective_from?: string | null;
  effective_to?: string | null;
  notes?: string | null;
};

export type PTLOwnershipEvidenceReference = {
  canonical_evidence_id: string;
  evidence_version: number;
  evidence_hash: string;
  evidentiary_role: "SUPPORTS_IDENTITY" | "SUPPORTS_OWNERSHIP" | "SUPPORTS_CONTROL" | "SUPPORTS_EFFECTIVE_PERIOD" | "OTHER";
};

export type PTLOwnershipStructurePayload = {
  as_of_date: string;
  entities: PTLOwnershipEntity[];
  relationships: PTLOwnershipRelationship[];
  evidence_references: PTLOwnershipEvidenceReference[];
  declaration_notes?: string | null;
};

export type PTLOwnershipStructureVersion = {
  record_id: string;
  workspace_id: number;
  subject_id: string;
  record_version: number;
  lifecycle_state: "DRAFT" | "SUBMITTED" | "WORKSPACE_REVIEWED" | "WORKSPACE_REVIEW_CONFLICTED" | "WITHDRAWN";
  source_classification: "DRAFT_DECLARATION" | "SUBJECT_DECLARED";
  independent_verification: "NOT_ESTABLISHED";
  structure_payload: PTLOwnershipStructurePayload;
  payload_sha256: string;
  attestation: Record<string, unknown> | null;
  review: Record<string, unknown> | null;
  withdrawal: Record<string, unknown> | null;
  created_by_user_id: number;
  submitted_by_user_id: number | null;
  reviewed_by_user_id: number | null;
  withdrawn_by_user_id: number | null;
  created_at: string | null;
  submitted_at: string | null;
  reviewed_at: string | null;
  withdrawn_at: string | null;
  review_notice: string;
};

export type PTLOwnershipStructureResponse = {
  workspace_id: number;
  subject_id: string;
  subject_type: "INSTITUTION";
  availability: "AVAILABLE" | "NOT_RECORDED";
  current: PTLOwnershipStructureVersion | null;
  history: PTLOwnershipStructureVersion[];
  history_truncated: boolean;
  independent_verification: "NOT_ESTABLISHED";
  notice: string;
};

export type PTLPublicationDraft = {
  publication_id: string;
  workspace_id: number;
  subject_id: string;
  publication_type: "SUBJECT_PROFILE";
  lifecycle_state: "DRAFT";
  publication_version: number;
  source_profile_version: number | null;
  audience_class: null;
  purpose_code: null;
  published_at: null;
  created_at: string | null;
  updated_at: string | null;
  latest_snapshot: {
    snapshot_id: string;
    publication_version: number;
    snapshot_kind: "DRAFT_PREVIEW";
    snapshot_sha256: string;
    created_at: string | null;
  } | null;
  external_access_enabled: false;
};

export type PTLDraftSnapshot = {
  snapshot_id: string;
  publication_id: string;
  publication_version: number;
  snapshot_kind: "DRAFT_PREVIEW";
  schema_version: number;
  snapshot_sha256: string;
  snapshot_payload: Record<string, unknown>;
  external_access_enabled: false;
  created_at: string | null;
};

function workspaceRoot(workspaceId: number): string {
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    throw new Error("A valid workspace ID is required for Public Trust Layer operations.");
  }
  return `/workspaces/${workspaceId}/public-trust-layer`;
}

export function listPTLSubjects(
  workspaceId: number,
  page = 1,
  pageSize = 100,
  subjectType?: PTLSubjectType,
): Promise<PTLSubjectList> {
  if (!Number.isInteger(page) || page < 1) throw new Error("PTL subject page must be a positive integer.");
  if (!Number.isInteger(pageSize) || pageSize < 1 || pageSize > 100) throw new Error("PTL subject page size must be between 1 and 100.");
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  if (subjectType) params.set("subject_type", subjectType);
  return apiFetch<PTLSubjectList>(`${workspaceRoot(workspaceId)}/subjects?${params.toString()}`, {
    method: "GET",
    cache: "no-store",
  });
}

export function listPTLAccountSubjectCandidates(
  workspaceId: number,
  page = 1,
  pageSize = 50,
): Promise<PTLAccountSubjectCandidateList> {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  return apiFetch<PTLAccountSubjectCandidateList>(
    `${workspaceRoot(workspaceId)}/account-subject-candidates?${params.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function createPTLAccountSubject(
  workspaceId: number,
  payload: PTLAccountSubjectCreate,
): Promise<PTLSubjectDetail> {
  return apiFetch<PTLSubjectDetail>(
    `${workspaceRoot(workspaceId)}/subjects/account`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function getPTLSubject(workspaceId: number, subjectId: string): Promise<PTLSubjectDetail> {
  if (!subjectId.trim()) throw new Error("A PTL subject ID is required.");
  return apiFetch<PTLSubjectDetail>(`${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}`, {
    method: "GET",
    cache: "no-store",
  });
}

export type PTLInstitutionalEvidenceItem = {
  canonical_evidence_id: string;
  evidence_type: string;
  evidence_version: number;
  evidence_hash: string;
  lifecycle: string;
  registered_at: string | null;
  source_label: string;
  record_type: string | null;
  source_environment: string | null;
};

export type PTLInstitutionalEvidenceProjection = {
  workspace_id: number;
  subject_id: string;
  institutional_profile_id: string;
  source_topology: {
    source_node_count: number;
    system_connection_count: number;
    system_connections: Array<{
      system_name: string;
      vendor_name: string;
      source_role: string;
      state: string;
      environment: string;
      transport_type: string;
      auth_mode: string;
      source_node_state: string;
      last_http_status: number | null;
      last_test_at: string | null;
      last_discovery_at: string | null;
    }>;
  };
  availability: "AVAILABLE" | "NO_MATCHING_RECORDS" | "NOT_CONNECTED";
  evidence_count: number;
  evidence: PTLInstitutionalEvidenceItem[];
  distributions: {
    evidence_types: Array<{ label: string; count: number }>;
    lifecycles: Array<{ label: string; count: number }>;
    providers: Array<{ provider_name: string; provider_platform: string; count: number }>;
    source_environments: Array<{ label: string; count: number }>;
  };
  scan: {
    strategy: "DATABASE_FILTERED_EXACT_MATCH";
    matching_record_count: number;
    sample_limit: number;
    sample_truncated: boolean;
  };
  generated_at: string;
};

export type PTLClaimCEISummaryAvailability =
  | "CURRENT_HASH_MATCH"
  | "NO_CURRENT_HASH_MATCH"
  | "CEI_NOT_MATERIALIZED"
  | "IDENTITY_MISMATCH"
  | "UNSUPPORTED_CEI_SCHEMA";

export type PTLClaimCEISummary = {
  availability: PTLClaimCEISummaryAvailability;
  authority: "CLAIM_OPERATIONS_CEI";
  workspace_id: number;
  claim_id: number;
  version_number: number;
  schema_version: string | null;
  decision_state: string | null;
  decision_title: string | null;
  decision_summary: string | null;
  question_alignment_state: string | null;
  effective_question_state: string | null;
  applicable_requirement_count: number | null;
  evaluated_applicable_requirement_count: number | null;
  requirements_with_evidence_gaps: number | null;
  profile_requirement_count: number | null;
  evaluated_requirement_count: number | null;
  observed_registry_object_count: number | null;
  revalidation_temporal_state: string | null;
  revalidation_required: boolean | null;
  sections: Record<string, { state: string | null; item_count: number | null }>;
  snapshot: {
    snapshot_revision_id: string | null;
    composite_snapshot_id: string | null;
    generated_at: string | null;
    provenance_status: string | null;
  } | null;
  materialized_at: string | null;
  notice: string;
};

export type PTLCEISectionProjection = {
  state?: string;
  item_count?: number | null;
  items?: Array<Record<string, unknown>>;
  items_truncated?: boolean;
  empty_state_explanation?: string | null;
  [key: string]: unknown;
};

export type PTLClaimCEIDetail = {
  availability: string;
  authority?: "CLAIM_OPERATIONS_CEI";
  workspace_id: number;
  // Current available snapshots carry identity inside `claim`; not-found /
  // unavailable responses carry the same identity at the root. Both are valid.
  claim_id?: number;
  version_number?: number;
  claim?: {
    claim_id: number;
    claim_number: number | null;
    name: string | null;
    claim_type: string | null;
    pillar_number: number | null;
    version_number: number;
    lifecycle: string | null;
    visibility: string | null;
  };
  snapshot?: {
    snapshot_revision_id: string | null;
    composite_snapshot_id: string | null;
    upstream_composite_snapshot_id: string | null;
    source_claim_hash: string | null;
    provenance_status: string;
    generated_at: string | null;
    materialized_at: string | null;
    schema_version: string | null;
    engine_version: string | null;
  };
  groups: {
    assessment?: Record<string, unknown>;
    decision_intelligence?: Record<string, PTLCEISectionProjection>;
    evidence_quality?: Record<string, PTLCEISectionProjection>;
    continuous_assurance?: Record<string, unknown>;
  };
  notice?: string;
  notices?: string[];
};

export type PTLClaimPortfolioPillar = {
  pillar_number: number;
  title: string;
  role: "DOMAIN_PILLAR" | "CROSS_PILLAR_SYNTHESIS";
  eligible_claim_version_count: number;
  current_hash_matched_snapshot_count: number;
  current_cei_projection_count: number;
};

export type PTLClaimPortfolioSummary = {
  scope: "WORKSPACE_LOCKED_PUBLIC_CLAIM_VERSIONS";
  eligible_claim_version_count: number;
  current_hash_matched_snapshot_count: number;
  current_cei_projection_count: number;
  represented_pillar_count: number;
  pillars: PTLClaimPortfolioPillar[];
  authority: string;
  notice: string;
};

export type PTLInstitutionalClaimTVSAvailability =
  | "CANONICAL_VERIFICATION_AVAILABLE"
  | "CANONICAL_VERIFICATION_UNAVAILABLE"
  | "NOT_IN_LOCKED_PUBLIC_SCOPE";

export type PTLInstitutionalClaimTVSSummary = {
  availability: PTLInstitutionalClaimTVSAvailability;
  authority: "TVS";
  workspace_id: number;
  claim_id: number;
  version_number: number;
  verification_path: string | null;
  snapshot: {
    snapshot_revision_id: string | null;
    composite_snapshot_id: string | null;
    generated_at: string | null;
    provenance_status: string | null;
  } | null;
  notice: string;
};

export type PTLInstitutionalClaim = {
  claim_id: number | null;
  claim_number: number | null;
  name: string;
  claim_type: string;
  pillar_number: number;
  version_number: number;
  lifecycle: string;
  visibility: string;
  claim_hash: string | null;
  verified_at: string | null;
  published_at: string | null;
  mapped_connection_count: number;
  claim_evidence_intelligence?: PTLClaimCEISummary | null;
  tvs_verification?: PTLInstitutionalClaimTVSSummary | null;
};

export type PTLAccountClaim = PTLInstitutionalClaim & {
  canonical_claim_pillar_number: number;
  account_scope_attribution: string;
  direct_account_evidence: boolean;
  mapping_basis: "CLAIM_TYPE_AND_ASSERTION_EVIDENCE_CONTRACT";
  mapping_evidence_types: string[];
  mapping_assertion_terms: string[];
  assessment_status: "NOT_ASSESSED_BY_PTL";
};

export type PTLAccountPillar = {
  pillar_number: number;
  pillar_key: string;
  slug: string;
  title: string;
  layer: string;
  purpose: string;
  examples: string[];
  role: "DOMAIN_PILLAR";
  synthesis_of_pillars: [];
  mapped_claim_count: number;
  claims: PTLAccountClaim[];
  contextual_claim_count: number;
  contextual_claims: PTLAccountClaim[];
  mapping_basis: "CANONICAL_CLAIM_TYPE_RELEVANCE_ONLY";
  assessment_status: "NOT_ASSESSED_BY_PTL";
};

export type PTLAccountClaimsProjection = {
  workspace_id: number;
  subject_id: string;
  subject_type: "ACCOUNT";
  account: {
    workspace_account_id: string;
    provider_id: string;
    provider_name: string;
    platform: string | null;
    environment: string;
    account_type: string | null;
    currency: string | null;
    identity_state: string;
    provider_account_reference_masked: string | null;
    source_binding_count: number;
  };
  availability: "AVAILABLE" | "NO_DIRECT_MATCHING_RECORDS";
  total_direct_mapped_claim_versions: number;
  total_contextual_claim_versions: number;
  pillar_count: 12;
  pillars: PTLAccountPillar[];
  trust_intelligence_role: null;
  trust_intelligence_synthesizes_pillars: [];
  claim_scan: { candidate_limit: number; may_have_more: boolean };
  mapping_notice: string;
  generated_at: string;
};

export type PTLInstitutionalClaimTVSDetail = {
  availability: "CANONICAL_VERIFICATION_AVAILABLE" | "CANONICAL_VERIFICATION_UNAVAILABLE" | "NOT_IN_LOCKED_PUBLIC_SCOPE";
  authority: "TVS";
  workspace_id: number;
  claim_id: number;
  version_number: number;
  verification: {
    available: boolean;
    certificate_id?: string | null;
    state?: string | null;
    band?: string | null;
    score?: number | null;
    maximum?: number | null;
    version?: string | null;
    generated_at?: string | null;
    limitations?: string[];
    notes?: string[];
  };
  verification_path: string | null;
  canonical_snapshot: {
    snapshot_id?: string | null;
    generated_at?: string | null;
    snapshot_revision_id?: string | null;
    provenance_status?: string | null;
    is_current?: boolean;
  } | null;
  notice: string;
};

export type PTLInstitutionalClaimEvidenceAssuranceDetail = {
  workspace_id: number;
  subject_id: string;
  claim: {
    claim_id: number;
    claim_number: number | null;
    name: string;
    claim_type: string;
    pillar_number: number;
    version_number: number;
    lifecycle: string;
    visibility: string;
  };
  subject_linkage: {
    basis: "EXACT_ACTIVE_IEC_INSTITUTION_SOURCE_CONNECTION";
    validated: boolean;
  };
  claim_evidence_intelligence: PTLClaimCEIDetail;
  tvs_verification: PTLInstitutionalClaimTVSDetail;
  assurance: {
    availability: string;
    authority: "CLAIM_OPERATIONS_CEI";
    continuous_assurance: Record<string, unknown> | null;
    notice: string;
  };
  read_mode: "EXACT_CLAIM_VERSION_BOUNDED_READ_ONLY";
  generated_at: string;
};

export type PTLInstitutionalClaimPillar = {
  pillar_number: number;
  claim_type: string;
  title: string;
  role: "DOMAIN_PILLAR" | "CROSS_PILLAR_SYNTHESIS";
  synthesis_of_pillars: number[];
  mapped_claim_count: number;
  claims: PTLInstitutionalClaim[];
};

export type PTLInstitutionalClaimsProjection = {
  workspace_id: number;
  subject_id: string;
  institutional_profile_id: string;
  availability: "AVAILABLE" | "NO_MATCHING_RECORDS" | "NOT_CONNECTED";
  total_mapped_claim_versions: number;
  source_connection_count: number;
  pillar_count: 12;
  pillars: PTLInstitutionalClaimPillar[];
  trust_intelligence_role: "CROSS_PILLAR_SYNTHESIS";
  trust_intelligence_synthesizes_pillars: number[];
  claim_scan: { candidate_limit: number; may_have_more: boolean };
  generated_at: string;
};

export type PTLInstitutionalClaimVersionTIAnalyticsProjection = {
  domain: "trust-intelligence";
  contract_version: string;
  workspace_id: number;
  claim_id: number;
  version_number: number;
  availability: {
    status: string;
    materialized: boolean;
    reason: string;
    message: string;
  };
  state: {
    current: string | null;
    historical: unknown;
    confidence: string | null;
    readiness: unknown;
    stability: string | null;
    trend: string | null;
    state_id: string;
  };
  canonical_state: Record<string, unknown>;
  pillar_intelligence: Record<string, {
    pillar: string;
    state: { current: string | null };
    claim_id: number | null;
    version_number: number | null;
    lifecycle: string | null;
    snapshot_id: string | null;
    snapshot_generated_at: string | null;
    verified_at: string | null;
    certificate_id: string | null;
    coverage_state: string | null;
    freshness_state: string | null;
    verification_state: string | null;
    verification_band: string | null;
    claim_verdict: string | null;
    analytics: {
      available: boolean;
      observation_count: number | null;
      computed_observation_count: number | null;
      coverage_ratio: number | null;
      signals: unknown[];
    };
    limitations: string[];
    source: string;
  }>;
  subdomains: Record<string, unknown>;
  limitations: string[];
  provenance: Record<string, unknown>;
  metadata: Record<string, unknown>;
};


export type PTLInstitutionalClaimVersionAnalyticsProjection = {
  workspace_id: number;
  subject_id: string;
  claim: {
    claim_id: number;
    claim_number: number | null;
    claim_type: string;
    pillar_number: number;
    version_number: number;
    name: string;
  };
  authority: { expected_owners: string[]; read_mode: string };
  availability: string;
  analytics: {
    availability: string;
    claim_type: string;
    claim_profile_version: string | null;
    analytics_version: string | null;
    analytics_families: string[];
    domains_executed: string[];
    interpretation: unknown;
    applicable_output_count: number | null;
    applicable_output_coverage_ratio: number | null;
    das: {
      availability: string; owner: "DAS"; output_count: number; computed_count: number;
      unavailable_count: number; insufficient_count: number; not_applicable_count: number;
      unknown_count: number; coverage_ratio: number | null;
      outputs: Record<string, unknown>; output_states: Record<string, unknown>;
      output_metadata: Record<string, unknown>;
    };
    tps: {
      availability: string; owner: "TPS"; performance: Record<string, unknown>;
      metrics: unknown[]; equity_curve: unknown; timeline: unknown[];
      trade_distribution: unknown; pnl: unknown; exposure: unknown;
    };
    warnings: string[];
    limitations: string[];
    generated_at: string | null;
    boundary: string;
  } | null;
  performance: Record<string, unknown> | null;
  provenance: Record<string, unknown> | null;
  notice: string;
};

export type PTLInstitutionalClaimVersionEvidenceMarketDependencies = {
  workspace_id: number;
  subject_id: string;
  claim_id: number;
  version_number: number;
  claim_type: string;
  pillar_number: number;
  availability: string;
  evidence: {
    availability: string;
    owner: string;
    reference_count: number | null;
    observed_registry_object_count: number | null;
    canonical_reference_id_count: number;
    eligible_reference_count: number | null;
    excluded_reference_count: number | null;
    source_count: number | null;
    mapped_object_count: number | null;
    eligible_object_count: number | null;
    excluded_object_count: number | null;
    mapped_excluded_object_count: number | null;
    unmapped_count: number | null;
    non_eligible_or_unmapped_count: number | null;
    independent_source_count: number | null;
    evidence_type_counts: Record<string, number>;
    eligible_evidence_type_counts: Record<string, number>;
    object_coverage_ratio: number | null;
    eligible_object_coverage_ratio: number | null;
    evidence_class_coverage_ratio: number | null;
    required_evidence_class_count: number | null;
    observed_required_evidence_class_count: number | null;
    eligible_required_evidence_class_count: number | null;
    eligible_evidence_class_coverage_ratio: number | null;
    required_coverage_ratio: number | null;
    required_requirement_count: number | null;
    mapped_required_requirement_count: number | null;
    matched_required_requirement_count: number | null;
    missing_required_requirement_count: number | null;
    requirement_mapping_coverage_ratio: number | null;
    requirement_status: Record<string, unknown>;
    missing_required: string[];
    conflicts: string[];
    capabilities: Array<Record<string, unknown>>;
    evidence_quality: string | null;
    primary_tier: string | null;
    freshness_status: string | null;
    reconciliation_status: string | null;
    coverage_basis: string | null;
    source_count_state: string | null;
    registry_generated_at: string | null;
    registry_snapshot_id: string | null;
    references: Array<{
      canonical_evidence_id: string;
      evidence_type: string;
      evidence_version: number;
      evidence_hash: string;
      lifecycle: string;
      registered_at: string | null;
    }>;
    references_returned: number;
    sample_limit: number;
    references_truncated: boolean;
    notice: string;
  };
  market_context: Record<string, unknown>;
  dependencies: {
    availability: string; owner: string; supports: unknown[]; consumed_by: unknown[];
    depends_on: unknown[]; related_claims: unknown[]; relationship_edges: unknown[];
    relationship_edges_total: number; relationship_edges_truncated: boolean;
    relationship_summary: string | null; materialization_status: unknown;
    intelligence_version: string | null; generated_at: string | null;
  };
  provenance: Record<string, unknown> | null;
  read_mode: string;
};


export type PTLInstitutionalClaimVersionMarketContext = {
  workspace_id: number;
  subject_id: string;
  claim_id: number;
  version_number: number;
  claim_type: string;
  pillar_number: number;
  availability: string;
  owner: "MARKET_ENVIRONMENT";
  market_context: {
    snapshot_id: string;
    snapshot_version: number;
    snapshot_hash: string;
    context_status: string;
    market_scope_code: string;
    period_start: string | null;
    period_end: string | null;
    dimension_codes: string[];
    observation_reference_count: number;
    environment_state_reference_count: number;
    materialized_at: string | null;
    relevance_basis: Record<string, unknown>;
    observation_references?: Array<{
      observation_id: number;
      series_id: string;
      dimension_code?: string | null;
      dimension_name?: string | null;
      series_code?: string | null;
      series_name?: string | null;
      source_series_key?: string | null;
      provider_code?: string | null;
      provider_name?: string | null;
      producer_authority?: string | null;
      dataset_code?: string | null;
      dataset_name?: string | null;
      frequency?: string | null;
      seasonal_adjustment?: string | null;
      period: string;
      period_end?: string | null;
      observed_at?: string | null;
      value?: string | null;
      unit?: string | null;
      vintage_date?: string | null;
      released_at?: string | null;
      temporal_availability_basis?: string | null;
      evidence_timestamp_source?: string | null;
      revision_number?: number | null;
      release_id?: string | null;
      release_name?: string | null;
      release_published_at?: string | null;
      release_vintage_date?: string | null;
    }>;
    observation_references_truncated?: boolean;
    environment_state_references?: Array<{
      id: string;
      snapshot_id?: string | null;
      scope_code: string;
      dimension_code: string;
      dimension_name?: string | null;
      as_of_date: string;
      generated_at?: string | null;
      state_label?: string | null;
      directional_state?: string | null;
      confidence_band?: string | null;
      series_observed?: number | null;
      series_expected?: number | null;
      freshness_status?: string | null;
      coherence_status?: string | null;
      methodology_version?: string | null;
      scope_mapping?: Record<string, unknown> | null;
    }>;
    environment_state_references_truncated?: boolean;
  } | null;
  notice: string;
  read_mode?: string;
};

export type PTLInstitutionalClaimVersionInvestigation = {
  case: Record<string, unknown>;
  findings: Array<Record<string, unknown>>;
  remediations: Array<Record<string, unknown>>;
  events: Array<Record<string, unknown>>;
  read_mode: string;
};

export type PTLInstitutionalClaimVersionInvestigations = {
  workspace_id: number;
  subject_id: string;
  claim_id: number;
  version_number: number;
  pillar_number: number;
  availability: string;
  investigation_count: number;
  investigations: PTLInstitutionalClaimVersionInvestigation[];
  candidate_limit: number;
  may_have_more: boolean;
  generated_at: string;
  notice: string;
};

export type PTLInstitutionalTemporalEpisodeWindow = {
  window_type: "PRE_EVENT" | "DURING_EVENT" | "POST_EVENT";
  starts_at: string;
  ends_at: string;
  timezone: string;
  calendar_code: string;
  boundary_semantics?: string | null;
  methodology_name: string;
  methodology_version: string;
  allow_overlap?: boolean;
  overlap_reason?: string | null;
};

export type PTLInstitutionalTemporalRecord = {
  record_type: string;
  title: string;
  description?: string | null;
  source_domain: string;
  source_timezone: string;
  event_time_precision: string;
  epistemic_support: string;
  evidence_condition: string;
  processing_lifecycle: string;
  event_occurred_at?: string | null;
  effective_from?: string | null;
  effective_to?: string | null;
  observation_period_start?: string | null;
  observation_period_end?: string | null;
  source_published_at?: string | null;
  source_as_of_at?: string | null;
  source_vintage_date?: string | null;
  acquired_at?: string | null;
  registered_at?: string | null;
  processed_at?: string | null;
  analyzed_at?: string | null;
  safe_context?: Record<string, string | number | boolean>;
};

export type PTLInstitutionalClaimVersionInvestigationTimeline = {
  workspace_id: number;
  subject_id: string;
  claim_id: number;
  version_number: number;
  pillar_number: number;
  availability: string;
  investigation_count: number;
  investigations: Array<{
    case: {
      investigation_id: string;
      title: string;
      case_type?: string;
      status?: string;
      case_classification?: string;
      materiality?: string;
      detected_at?: string | null;
    };
    temporal_availability: string;
    episode_windows: PTLInstitutionalTemporalEpisodeWindow[];
    temporal_records: PTLInstitutionalTemporalRecord[];
    notice: string;
  }>;
  candidate_limit: number;
  may_have_more: boolean;
  generated_at: string;
  notice: string;
};

export type PTLInstitutionalClaimVersionTimelineEvent = {
  event_id: string;
  event_type: string;
  source_type: string;
  dependency_key: string;
  source_reference: string | null;
  materiality: string;
  effective_at: string | null;
  observed_at: string | null;
  timestamp_basis: "EFFECTIVE_AT" | "OBSERVED_AT";
  affected_pillars: string[];
  revalidation_scope: string | null;
  trigger_family: string | null;
  state_observation: Record<string, unknown>;
};

export type PTLInstitutionalClaimVersionEventsTimeline = {
  workspace_id: number;
  subject_id: string;
  claim_id: number;
  version_number: number;
  count: number;
  limit: number;
  may_be_truncated: boolean;
  events: PTLInstitutionalClaimVersionTimelineEvent[];
  source: "TTL_TEMPORAL_CHANGE_EVENT_LEDGER";
  owner: "TEMPORAL_TRUST";
  read_mode: "EXACT_CLAIM_VERSION_BOUNDED_READ_ONLY";
  historical_state_preserved: boolean;
};

export type PTLInstitutionalInvestigation = {
  investigation_id: string;
  title: string;
  case_type: string;
  status: string;
  case_classification: string;
  detected_at: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type PTLInstitutionalInvestigationsProjection = {
  workspace_id: number;
  subject_id: string;
  institutional_profile_id: string;
  availability: "AVAILABLE" | "NO_AUTHORIZED_MATCHING_CASES";
  accessible_case_count: number;
  cases: PTLInstitutionalInvestigation[];
  candidate_limit: number;
  may_have_more: boolean;
  generated_at: string;
};

function institutionalIntelligencePath(workspaceId: number, subjectId: string, section: string): string {
  if (!subjectId.trim()) throw new Error("An institutional PTL subject ID is required.");
  return `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/institutional-intelligence/${section}`;
}

export function getPTLInstitutionalEvidence(
  workspaceId: number,
  subjectId: string,
): Promise<PTLInstitutionalEvidenceProjection> {
  return apiFetch<PTLInstitutionalEvidenceProjection>(
    institutionalIntelligencePath(workspaceId, subjectId, "evidence"),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLInstitutionalClaims(
  workspaceId: number,
  subjectId: string,
): Promise<PTLInstitutionalClaimsProjection> {
  return apiFetch<PTLInstitutionalClaimsProjection>(
    institutionalIntelligencePath(workspaceId, subjectId, "claims"),
    { method: "GET", cache: "no-store" },
  );
}

function accountIntelligencePath(workspaceId: number, subjectId: string, section: string): string {
  if (!subjectId.trim()) throw new Error("An Account PTL subject ID is required.");
  return `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/account-intelligence/${section}`;
}

export function getPTLAccountClaims(
  workspaceId: number,
  subjectId: string,
): Promise<PTLAccountClaimsProjection> {
  return apiFetch<PTLAccountClaimsProjection>(
    accountIntelligencePath(workspaceId, subjectId, "claims"),
    { method: "GET", cache: "no-store" },
  );
}

export type PTLAccountEvidenceSectionCoverage = {
  record_count: number;
  availability: "AVAILABLE" | "NOT_FOUND_IN_MATCHED_ACCOUNT_EVIDENCE";
};

export type PTLAccountEvidenceSectionKey =
  | "holder_relationship"
  | "ownership_and_authorised_parties"
  | "account_mandate_and_configuration"
  | "account_documentation"
  | "access_and_administration";

export type PTLAccountEvidenceValue = {
  availability: "AVAILABLE" | "CONFLICTING_VALUES" | "NOT_FOUND_IN_MATCHED_ACCOUNT_EVIDENCE";
  value: string | null;
  record_count: number;
  distinct_value_count: number;
};

export type PTLAccountEvidenceProjection = {
  workspace_id: number;
  subject_id: string;
  subject_type: "ACCOUNT";
  workspace_account_id: string;
  availability: "AVAILABLE" | "NO_MATCHING_ACCOUNT_EVIDENCE" | "ACCOUNT_IDENTITY_NOT_RESOLVED";
  evidence_count: number;
  evidence_type_count: number;
  evidence_types: Array<{
    evidence_type: string;
    record_count: number;
    first_registered_at: string | null;
    last_registered_at: string | null;
  }>;
  evidence_references?: Array<{
    canonical_evidence_id: string;
    evidence_type: string;
    evidence_version: number;
    evidence_hash: string;
    lifecycle: string;
    registered_at: string | null;
    provider_name: string;
    provider_platform: string;
    broker_server: string | null;
  }>;
  evidence_reference_sample_limit?: number;
  evidence_references_truncated?: boolean;
  section_coverage: Partial<Record<PTLAccountEvidenceSectionKey, PTLAccountEvidenceSectionCoverage>>;
  account_type: PTLAccountEvidenceValue;
  broker: PTLAccountEvidenceValue;
  broker_server: PTLAccountEvidenceValue;
  provider_account_configuration: {
    margin_mode: PTLAccountEvidenceValue;
    leverage: PTLAccountEvidenceValue;
    limited_risk: PTLAccountEvidenceValue;
    french_risk: PTLAccountEvidenceValue;
    provider_access_rights: PTLAccountEvidenceValue;
  };
  provider_user_evidence_count?: number;
  account_snapshot_evidence_count?: number;
  financial_snapshot_evidence_count?: number;
  first_registered_at: string | null;
  last_registered_at: string | null;
  scope_basis: string;
  mapping_notice: string;
  generated_at: string;
};

export type PTLAccountClaimVersionIdentity = {
  workspace_id: number;
  subject_id: string;
  claim: {
    claim_id: number;
    claim_number: number | null;
    name: string;
    claim_type: string;
    canonical_claim_pillar_number: number;
    pillar_number: number;
    pillar_key: string;
    version_number: number;
    lifecycle: string;
    visibility: string;
    claim_hash: string | null;
    account_scope_attribution: string;
  };
};

export type PTLAccountClaimVersionAnalytics = PTLAccountClaimVersionIdentity & {
  availability: string;
  analytics: Record<string, unknown> | null;
  performance: Record<string, unknown> | null;
  provenance: Record<string, unknown> | null;
  read_mode?: string;
  notice?: string;
};

export type PTLAccountClaimVersionEvidenceDependencies = PTLAccountClaimVersionIdentity & {
  availability: string;
  evidence: Record<string, unknown>;
  market_context: Record<string, unknown>;
  dependencies: Record<string, unknown>;
  provenance: Record<string, unknown> | null;
  read_mode: string;
};

export type PTLAccountClaimVersionMarketContext = PTLAccountClaimVersionIdentity & {
  availability: string;
  owner: string;
  market_context: Record<string, unknown> | null;
  notice: string;
  read_mode?: string;
};

export type PTLAccountClaimVersionTimeline = PTLAccountClaimVersionIdentity & {
  count: number;
  limit: number;
  may_be_truncated: boolean;
  events: Array<Record<string, unknown>>;
  source: string;
  owner: string;
  read_mode: string;
  historical_state_preserved: boolean;
};

export type PTLAccountClaimVersionInvestigations = PTLAccountClaimVersionIdentity & {
  availability: string;
  investigation_count: number;
  investigations: Array<Record<string, unknown>>;
  candidate_limit: number;
  may_have_more: boolean;
  generated_at: string;
  notice: string;
};

export type PTLAccountClaimVersionAssurance = PTLAccountClaimVersionIdentity & {
  availability: string;
  claim_evidence_intelligence: Record<string, unknown>;
  tvs_verification: Record<string, unknown>;
  assurance: Record<string, unknown>;
  read_mode: string;
};

export type PTLAccountClaimVersionGovernance = PTLAccountClaimVersionIdentity & {
  availability: string;
  audit_timeline: Array<Record<string, unknown>>;
  governance_records: Array<Record<string, unknown>>;
  read_mode: string;
};

function accountClaimVersionPath(
  workspaceId: number,
  subjectId: string,
  pillarNumber: number,
  claimId: number,
  versionNumber: number,
  section: string,
): string {
  if (!subjectId.trim()) throw new Error("An Account PTL subject ID is required.");
  if (!Number.isSafeInteger(pillarNumber) || pillarNumber < 1 || pillarNumber > 12) {
    throw new Error("A valid Account pillar number from 1 to 12 is required.");
  }
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A positive canonical Account claim ID and version are required.");
  }
  return `${accountIntelligencePath(workspaceId, subjectId, `pillars/${pillarNumber}/claims/${claimId}/versions/${versionNumber}`)}/${section}`;
}

export function getPTLAccountClaimVersionAnalytics(
  workspaceId: number, subjectId: string, pillarNumber: number, claimId: number, versionNumber: number,
): Promise<PTLAccountClaimVersionAnalytics> {
  return apiFetch<PTLAccountClaimVersionAnalytics>(
    accountClaimVersionPath(workspaceId, subjectId, pillarNumber, claimId, versionNumber, "analytics"),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLAccountClaimVersionEvidenceDependencies(
  workspaceId: number, subjectId: string, pillarNumber: number, claimId: number, versionNumber: number,
): Promise<PTLAccountClaimVersionEvidenceDependencies> {
  return apiFetch<PTLAccountClaimVersionEvidenceDependencies>(
    accountClaimVersionPath(workspaceId, subjectId, pillarNumber, claimId, versionNumber, "evidence-market-dependencies"),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLAccountClaimVersionMarketContext(
  workspaceId: number, subjectId: string, pillarNumber: number, claimId: number, versionNumber: number,
): Promise<PTLAccountClaimVersionMarketContext> {
  return apiFetch<PTLAccountClaimVersionMarketContext>(
    accountClaimVersionPath(workspaceId, subjectId, pillarNumber, claimId, versionNumber, "market-context"),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLAccountClaimVersionEventsTimeline(
  workspaceId: number, subjectId: string, pillarNumber: number, claimId: number, versionNumber: number, limit = 100,
): Promise<PTLAccountClaimVersionTimeline> {
  if (!Number.isSafeInteger(limit) || limit < 1 || limit > 100) {
    throw new Error("The event timeline limit must be between 1 and 100.");
  }
  const query = new URLSearchParams({ limit: String(limit) });
  return apiFetch<PTLAccountClaimVersionTimeline>(
    `${accountClaimVersionPath(workspaceId, subjectId, pillarNumber, claimId, versionNumber, "events-timeline")}?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLAccountClaimVersionInvestigations(
  workspaceId: number, subjectId: string, pillarNumber: number, claimId: number, versionNumber: number, accessPurpose: string,
): Promise<PTLAccountClaimVersionInvestigations> {
  const normalizedPurpose = normalizeIISAccessPurposeHeaderValue(accessPurpose);
  if (normalizedPurpose.length < 8 || normalizedPurpose.length > 2_000 || !isIISAccessPurposeHeaderByteSafe(normalizedPurpose)) {
    throw new Error("A valid applied IIS access purpose between 8 and 2,000 header-safe characters is required.");
  }
  return apiFetch<PTLAccountClaimVersionInvestigations>(
    accountClaimVersionPath(workspaceId, subjectId, pillarNumber, claimId, versionNumber, "investigations"),
    { method: "GET", cache: "no-store", headers: { "X-IIS-Access-Purpose": normalizedPurpose } },
  );
}

export function getPTLAccountClaimVersionInvestigationTimeline(
  workspaceId: number, subjectId: string, pillarNumber: number, claimId: number, versionNumber: number, accessPurpose: string,
): Promise<PTLAccountClaimVersionInvestigations> {
  const normalizedPurpose = normalizeIISAccessPurposeHeaderValue(accessPurpose);
  if (normalizedPurpose.length < 8 || normalizedPurpose.length > 2_000 || !isIISAccessPurposeHeaderByteSafe(normalizedPurpose)) {
    throw new Error("A valid applied IIS temporal access purpose between 8 and 2,000 header-safe characters is required.");
  }
  return apiFetch<PTLAccountClaimVersionInvestigations>(
    accountClaimVersionPath(workspaceId, subjectId, pillarNumber, claimId, versionNumber, "investigation-timeline"),
    { method: "GET", cache: "no-store", headers: { "X-IIS-Access-Purpose": normalizedPurpose } },
  );
}

export function getPTLAccountClaimVersionAssurance(
  workspaceId: number, subjectId: string, pillarNumber: number, claimId: number, versionNumber: number,
): Promise<PTLAccountClaimVersionAssurance> {
  return apiFetch<PTLAccountClaimVersionAssurance>(
    accountClaimVersionPath(workspaceId, subjectId, pillarNumber, claimId, versionNumber, "evidence-assurance-detail"),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLAccountClaimVersionGovernance(
  workspaceId: number, subjectId: string, pillarNumber: number, claimId: number, versionNumber: number,
): Promise<PTLAccountClaimVersionGovernance> {
  return apiFetch<PTLAccountClaimVersionGovernance>(
    accountClaimVersionPath(workspaceId, subjectId, pillarNumber, claimId, versionNumber, "governance"),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLAccountEvidence(
  workspaceId: number,
  subjectId: string,
): Promise<PTLAccountEvidenceProjection> {
  return apiFetch<PTLAccountEvidenceProjection>(
    accountIntelligencePath(workspaceId, subjectId, "evidence"),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLInstitutionalClaimEvidenceAssuranceDetail(
  workspaceId: number,
  subjectId: string,
  claimId: number,
  versionNumber: number,
): Promise<PTLInstitutionalClaimEvidenceAssuranceDetail> {
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A positive canonical claim ID and version number are required.");
  }
  return apiFetch<PTLInstitutionalClaimEvidenceAssuranceDetail>(
    institutionalIntelligencePath(
      workspaceId,
      subjectId,
      `claims/${encodeURIComponent(String(claimId))}/versions/${encodeURIComponent(String(versionNumber))}/evidence-assurance-detail`,
    ),
    { method: "GET", cache: "no-store" },
  );
}


export function getPTLInstitutionalClaimVersionAnalytics(
  workspaceId: number,
  subjectId: string,
  claimId: number,
  versionNumber: number,
): Promise<PTLInstitutionalClaimVersionAnalyticsProjection> {
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A positive canonical claim ID and version number are required.");
  }
  return apiFetch<PTLInstitutionalClaimVersionAnalyticsProjection>(
    institutionalIntelligencePath(
      workspaceId,
      subjectId,
      `claims/${encodeURIComponent(String(claimId))}/versions/${encodeURIComponent(String(versionNumber))}/analytics`,
    ),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLInstitutionalClaimVersionEvidenceMarketDependencies(
  workspaceId: number,
  subjectId: string,
  claimId: number,
  versionNumber: number,
): Promise<PTLInstitutionalClaimVersionEvidenceMarketDependencies> {
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A positive canonical claim ID and version number are required.");
  }
  return apiFetch<PTLInstitutionalClaimVersionEvidenceMarketDependencies>(
    institutionalIntelligencePath(
      workspaceId,
      subjectId,
      `claims/${encodeURIComponent(String(claimId))}/versions/${encodeURIComponent(String(versionNumber))}/evidence-market-dependencies`,
    ),
    { method: "GET", cache: "no-store" },
  );
}


export function getPTLInstitutionalClaimVersionMarketContext(
  workspaceId: number,
  subjectId: string,
  claimId: number,
  versionNumber: number,
): Promise<PTLInstitutionalClaimVersionMarketContext> {
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A positive canonical claim ID and version number are required.");
  }
  return apiFetch<PTLInstitutionalClaimVersionMarketContext>(
    institutionalIntelligencePath(
      workspaceId,
      subjectId,
      `claims/${encodeURIComponent(String(claimId))}/versions/${encodeURIComponent(String(versionNumber))}/market-context`,
    ),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLInstitutionalClaimVersionInvestigations(
  workspaceId: number,
  subjectId: string,
  claimId: number,
  versionNumber: number,
  accessPurpose: string,
): Promise<PTLInstitutionalClaimVersionInvestigations> {
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A positive canonical claim ID and version number are required.");
  }
  const normalizedPurpose = normalizeIISAccessPurposeHeaderValue(accessPurpose);
  if (normalizedPurpose.length < 8 || normalizedPurpose.length > 2_000 || !isIISAccessPurposeHeaderByteSafe(normalizedPurpose)) {
    throw new Error("A valid applied IIS access purpose between 8 and 2,000 header-safe characters is required.");
  }
  return apiFetch<PTLInstitutionalClaimVersionInvestigations>(
    institutionalIntelligencePath(
      workspaceId,
      subjectId,
      `claims/${encodeURIComponent(String(claimId))}/versions/${encodeURIComponent(String(versionNumber))}/investigations`,
    ),
    {
      method: "GET",
      cache: "no-store",
      headers: { "X-IIS-Access-Purpose": normalizedPurpose },
    },
  );
}

export function getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics(
  workspaceId: number,
  subjectId: string,
  claimId: number,
  versionNumber: number,
): Promise<PTLInstitutionalClaimVersionTIAnalyticsProjection> {
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A positive canonical claim ID and version number are required.");
  }
  return apiFetch<PTLInstitutionalClaimVersionTIAnalyticsProjection>(
    institutionalIntelligencePath(
      workspaceId,
      subjectId,
      `claims/${encodeURIComponent(String(claimId))}/versions/${encodeURIComponent(String(versionNumber))}/trust-intelligence-analytics`,
    ),
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLInstitutionalClaimVersionEventsTimeline(
  workspaceId: number,
  subjectId: string,
  claimId: number,
  versionNumber: number,
  limit = 25,
): Promise<PTLInstitutionalClaimVersionEventsTimeline> {
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A positive canonical claim ID and version number are required.");
  }
  if (!Number.isSafeInteger(limit) || limit < 1 || limit > 100) {
    throw new Error("The event timeline limit must be between 1 and 100.");
  }
  const query = new URLSearchParams({ limit: String(limit) });
  return apiFetch<PTLInstitutionalClaimVersionEventsTimeline>(
    `${institutionalIntelligencePath(
      workspaceId,
      subjectId,
      `claims/${encodeURIComponent(String(claimId))}/versions/${encodeURIComponent(String(versionNumber))}/events-timeline`,
    )}?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLInstitutionalClaimVersionInvestigationTimeline(
  workspaceId: number,
  subjectId: string,
  claimId: number,
  versionNumber: number,
  accessPurpose: string,
): Promise<PTLInstitutionalClaimVersionInvestigationTimeline> {
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A positive canonical claim ID and version number are required.");
  }
  const normalizedPurpose = normalizeIISAccessPurposeHeaderValue(accessPurpose);
  if (normalizedPurpose.length < 8 || normalizedPurpose.length > 2_000 || !isIISAccessPurposeHeaderByteSafe(normalizedPurpose)) {
    throw new Error("A valid applied IIS temporal access purpose between 8 and 2,000 header-safe characters is required.");
  }
  return apiFetch<PTLInstitutionalClaimVersionInvestigationTimeline>(
    institutionalIntelligencePath(
      workspaceId,
      subjectId,
      `claims/${encodeURIComponent(String(claimId))}/versions/${encodeURIComponent(String(versionNumber))}/investigation-timeline`,
    ),
    {
      method: "GET",
      cache: "no-store",
      headers: { "X-IIS-Access-Purpose": normalizedPurpose },
    },
  );
}

export function getPTLInstitutionalInvestigations(
  workspaceId: number,
  subjectId: string,
  accessPurpose: string,
): Promise<PTLInstitutionalInvestigationsProjection> {
  const normalizedPurpose = normalizeIISAccessPurposeHeaderValue(accessPurpose);
  if (normalizedPurpose.length < 8 || normalizedPurpose.length > 2_000 || !isIISAccessPurposeHeaderByteSafe(normalizedPurpose)) {
    throw new Error("A valid applied IIS access purpose between 8 and 2,000 header-safe characters is required.");
  }
  return apiFetch<PTLInstitutionalInvestigationsProjection>(
    institutionalIntelligencePath(workspaceId, subjectId, "investigations"),
    {
      method: "GET",
      cache: "no-store",
      headers: { "X-IIS-Access-Purpose": normalizedPurpose },
    },
  );
}


export function startPTLEntityDiscoveryRun(
  workspaceId: number,
  institutionSubjectId: string,
  payload: { max_registry_records?: number; after_registered_at?: string; after_evidence_id?: string } = {},
): Promise<PTLEntityDiscoveryRun> {
  return apiFetch<PTLEntityDiscoveryRun>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(institutionSubjectId)}/entity-discovery-runs`,
    {
      method: "POST",
      body: JSON.stringify(payload),
      cache: "no-store",
    },
  );
}

export function dispatchPTLEntityDiscoveryRun(
  workspaceId: number,
  institutionSubjectId: string,
  discoveryRunId: string,
): Promise<PTLEntityDiscoveryRun> {
  return apiFetch<PTLEntityDiscoveryRun>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(institutionSubjectId)}/entity-discovery-runs`,
    { method: "POST", body: JSON.stringify({ discovery_run_id: discoveryRunId }) },
  );
}

export function listPTLEntityDiscoveryRuns(
  workspaceId: number,
  institutionSubjectId: string,
  page = 1,
  pageSize = 10,
): Promise<PTLEntityDiscoveryRunList> {
  const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  return apiFetch<PTLEntityDiscoveryRunList>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(institutionSubjectId)}/entity-discovery-runs?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLEntityDiscoveryRun(
  workspaceId: number,
  institutionSubjectId: string,
  discoveryRunId: string,
): Promise<PTLEntityDiscoveryRun> {
  return apiFetch<PTLEntityDiscoveryRun>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(institutionSubjectId)}/entity-discovery-runs/${encodeURIComponent(discoveryRunId)}`,
    { method: "GET", cache: "no-store" },
  );
}

export function listPTLEntityDiscoveryCandidates(
  workspaceId: number,
  institutionSubjectId: string,
  filters: {
    entity_kind?: "FUND" | "STRATEGY";
    candidate_status?: PTLEntityDiscoveryCandidateStatus;
    search?: string;
    page?: number;
    page_size?: number;
  } = {},
): Promise<PTLEntityDiscoveryCandidateList> {
  const query = new URLSearchParams();
  if (filters.entity_kind) query.set("entity_kind", filters.entity_kind);
  if (filters.candidate_status) query.set("candidate_status", filters.candidate_status);
  if (filters.search) query.set("search", filters.search);
  query.set("page", String(filters.page ?? 1));
  query.set("page_size", String(filters.page_size ?? 25));
  return apiFetch<PTLEntityDiscoveryCandidateList>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(institutionSubjectId)}/entity-discovery-candidates?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLEntityDiscoveryCandidate(
  workspaceId: number,
  institutionSubjectId: string,
  candidateId: string,
): Promise<PTLEntityDiscoveryCandidateDetail> {
  return apiFetch<PTLEntityDiscoveryCandidateDetail>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(institutionSubjectId)}/entity-discovery-candidates/${encodeURIComponent(candidateId)}`,
    { method: "GET", cache: "no-store" },
  );
}

export function listPTLEntityDiscoveryCandidateDecisions(
  workspaceId: number,
  institutionSubjectId: string,
  candidateId: string,
  page = 1,
  pageSize = 25,
): Promise<PTLEntityDiscoveryDecisionList> {
  const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  return apiFetch<PTLEntityDiscoveryDecisionList>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(institutionSubjectId)}/entity-discovery-candidates/${encodeURIComponent(candidateId)}/decisions?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function submitPTLEntityDiscoveryCandidateDecision(
  workspaceId: number,
  institutionSubjectId: string,
  candidateId: string,
  payload: PTLEntityDiscoveryDecisionCreate,
): Promise<PTLEntityDiscoveryDecision> {
  return apiFetch<PTLEntityDiscoveryDecision>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(institutionSubjectId)}/entity-discovery-candidates/${encodeURIComponent(candidateId)}/decisions`,
    {
      method: "POST",
      body: JSON.stringify(payload),
      cache: "no-store",
    },
  );
}

export function createPTLSubject(
  workspaceId: number,
  payload: {
    subject_type: PTLSubjectType;
    subject_code: string;
    display_name: string;
    legal_name?: string | null;
    jurisdiction?: string | null;
    website_url?: string | null;
    description?: string | null;
  },
): Promise<PTLSubject> {
  return apiFetch<PTLSubject>(`${workspaceRoot(workspaceId)}/subjects`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function activatePTLSubject(
  workspaceId: number,
  subjectId: string,
  payload: { expected_version: number; reason: string },
): Promise<PTLSubject> {
  return apiFetch<PTLSubject>(`${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/activate`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}


export function createPTLLinkedInstitutionSubject(
  workspaceId: number,
  payload: {
    subject_type: "INSTITUTION";
    subject_code: string;
    display_name: string;
    legal_name?: string | null;
    jurisdiction?: string | null;
    website_url?: string | null;
    description?: string | null;
    iec_institutional_profile_id: string;
  },
): Promise<PTLSubject> {
  return apiFetch<PTLSubject>(`${workspaceRoot(workspaceId)}/subjects/linked-institution`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updatePTLSubject(
  workspaceId: number,
  subjectId: string,
  payload: {
    expected_version: number;
    display_name: string;
    legal_name?: string | null;
    jurisdiction?: string | null;
    website_url?: string | null;
    description?: string | null;
  },
): Promise<PTLSubject> {
  return apiFetch<PTLSubject>(`${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function listPTLRelationships(workspaceId: number, subjectId: string): Promise<{ items: PTLRelationship[] }> {
  return apiFetch(`${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/relationships`, {
    method: "GET",
    cache: "no-store",
  });
}

export function getPTLRelationshipGraph(workspaceId: number, subjectId: string): Promise<PTLRelationshipGraph> {
  if (!subjectId.trim()) throw new Error("A PTL subject ID is required for relationship graph retrieval.");
  const query = new URLSearchParams({ include_related_subjects: "true" });
  return apiFetch<PTLRelationshipGraph>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/relationships?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function createPTLRelationship(
  workspaceId: number,
  subjectId: string,
  payload: { target_subject_id: string; relationship_type: string; effective_from: string },
): Promise<PTLRelationship> {
  return apiFetch<PTLRelationship>(`${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/relationships`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function endPTLRelationship(workspaceId: number, relationshipId: string, effectiveTo: string): Promise<PTLRelationship> {
  return apiFetch<PTLRelationship>(`${workspaceRoot(workspaceId)}/relationships/${encodeURIComponent(relationshipId)}/end`, {
    method: "POST",
    body: JSON.stringify({ effective_to: effectiveTo }),
  });
}

export function getPTLProfileConfiguration(workspaceId: number, subjectId: string): Promise<PTLProfileConfiguration> {
  return apiFetch<PTLProfileConfiguration>(`${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/profile-configuration`, {
    method: "GET",
    cache: "no-store",
  });
}

export function savePTLProfileConfiguration(
  workspaceId: number,
  subjectId: string,
  payload: { expected_version: number; included_sections: string[]; section_order: string[] },
): Promise<PTLProfileConfiguration> {
  return apiFetch<PTLProfileConfiguration>(`${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/profile-configuration`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getPTLOwnershipStructure(
  workspaceId: number,
  subjectId: string,
): Promise<PTLOwnershipStructureResponse> {
  return apiFetch<PTLOwnershipStructureResponse>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/ownership-structure`,
    { method: "GET", cache: "no-store" },
  );
}

export function savePTLOwnershipStructureDraft(
  workspaceId: number,
  subjectId: string,
  payload: PTLOwnershipStructurePayload & { expected_version: number },
): Promise<PTLOwnershipStructureResponse> {
  return apiFetch<PTLOwnershipStructureResponse>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/ownership-structure`,
    { method: "PUT", body: JSON.stringify(payload) },
  );
}

export function submitPTLOwnershipStructure(
  workspaceId: number,
  subjectId: string,
  payload: { expected_version: number; attestation_confirmed: true; declarant_capacity: string; declaration_statement: string },
): Promise<PTLOwnershipStructureResponse> {
  return apiFetch<PTLOwnershipStructureResponse>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/ownership-structure/submit`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function reviewPTLOwnershipStructure(
  workspaceId: number,
  subjectId: string,
  payload: { expected_version: number; decision: "ACCEPTED" | "CONFLICTED"; review_reason: string },
): Promise<PTLOwnershipStructureResponse> {
  return apiFetch<PTLOwnershipStructureResponse>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/ownership-structure/review`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function withdrawPTLOwnershipStructure(
  workspaceId: number,
  subjectId: string,
  payload: { expected_version: number; reason: string },
): Promise<PTLOwnershipStructureResponse> {
  return apiFetch<PTLOwnershipStructureResponse>(
    `${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/ownership-structure/withdraw`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function listPTLPublicationDrafts(workspaceId: number, subjectId?: string): Promise<{ items: PTLPublicationDraft[] }> {
  const query = new URLSearchParams();
  if (subjectId) query.set("subject_id", subjectId);
  const suffix = query.size ? "?" + query.toString() : "";
  return apiFetch(workspaceRoot(workspaceId) + "/publication-drafts" + suffix, {
    method: "GET",
    cache: "no-store",
  });
}

export function createPTLPublicationDraft(workspaceId: number, subjectId: string): Promise<PTLPublicationDraft> {
  return apiFetch<PTLPublicationDraft>(`${workspaceRoot(workspaceId)}/subjects/${encodeURIComponent(subjectId)}/publication-drafts`, {
    method: "POST",
    body: JSON.stringify({ confirmation: "CREATE_INTERNAL_DRAFT" }),
  });
}

export function createPTLDraftSnapshot(workspaceId: number, publicationId: string): Promise<PTLDraftSnapshot> {
  return apiFetch<PTLDraftSnapshot>(`${workspaceRoot(workspaceId)}/publication-drafts/${encodeURIComponent(publicationId)}/snapshots`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}


export type PTLEntityDiscoveryRunStatus = "QUEUED" | "RUNNING" | "COMPLETED" | "PARTIAL" | "FAILED" | "CANCELLED";
export type PTLEntityDiscoveryCandidateStatus =
  | "DISCOVERED"
  | "NEEDS_REVIEW"
  | "IDENTITY_CONFLICT"
  | "MATCH_PROPOSED"
  | "LINKED"
  | "REJECTED"
  | "SUPERSEDED";

export type PTLEntityDiscoveryRun = {
  discovery_run_id: string;
  workspace_id: number;
  institution_subject_id: string;
  iec_institutional_profile_id: string;
  algorithm_version: string;
  run_status: PTLEntityDiscoveryRunStatus;
  source_connection_count: number;
  evidence_source_count: number;
  registry_records_scanned: number;
  candidate_count: number;
  conflict_count: number;
  unresolved_relationship_count: number;
  evidence_registered_at_watermark: string | null;
  evidence_id_watermark: string | null;
  query_started_at: string | null;
  query_completed_at: string | null;
  error_code: string | null;
  run_context: Record<string, unknown>;
  worker_attempt_count: number;
  worker_heartbeat_at: string | null;
  dispatch_available: boolean;
  created_at: string | null;
};

export type PTLEntityDiscoveryRunList = {
  items: PTLEntityDiscoveryRun[];
  page: number;
  page_size: number;
  total: number;
};

export type PTLEntityDiscoveryCandidate = {
  candidate_id: string;
  workspace_id: number;
  institutional_profile_id: string;
  entity_kind: "FUND" | "STRATEGY";
  candidate_status: PTLEntityDiscoveryCandidateStatus;
  candidate_display_name: string | null;
  candidate_legal_name: string | null;
  name_resolution_state: "UNKNOWN" | "OBSERVED" | "CONFLICTED" | "REVIEWED";
  identity_basis: string | null;
  source_systems: string[];
  conflicting_fields: string[];
  accepted_subject_id: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  version_number: number;
  identifier_count: number;
  evidence_observation_count: number;
  relationship_observation_count: number;
};

export type PTLEntityDiscoveryCandidateList = {
  items: PTLEntityDiscoveryCandidate[];
  page: number;
  page_size: number;
  total: number;
};

export type PTLEntityDiscoveryCandidateDetail = {
  candidate: PTLEntityDiscoveryCandidate;
  candidate_context: Record<string, unknown>;
  identifiers: Array<{
    identifier_id: string;
    entity_kind: "FUND" | "STRATEGY";
    source_namespace_key: string;
    source_system_id: string | null;
    source_system_key: string | null;
    provider_id: string | null;
    native_entity_id: string;
    native_entity_type: string | null;
    source_name: string | null;
    identifier_status: string;
    is_primary: boolean;
    first_seen_at: string | null;
    last_seen_at: string | null;
  }>;
  evidence_observations: Array<{
    observation_id: string;
    discovery_run_id: string;
    canonical_evidence_id: string;
    evidence_version: number;
    evidence_hash: string | null;
    provider_id: string | null;
    source_system_id: string | null;
    source_system_key: string | null;
    source_node_id: string | null;
    psc_id: string | null;
    connection_id: string | null;
    source_record_type: string;
    source_record_id: string;
    observed_at: string | null;
    effective_at: string | null;
    evidence_registered_at: string | null;
    observation_kind: string;
    source_field_path: string;
    source_field_value: string;
    value_fingerprint: string;
    observation_fingerprint: string;
  }>;
  source_relationship_observations: Array<{
    source_relationship_observation_id: string;
    discovery_run_id: string;
    canonical_evidence_id: string;
    evidence_version: number;
    evidence_hash: string | null;
    source_system_id: string | null;
    source_system_key: string | null;
    source_record_type: string;
    source_record_id: string;
    source_relationship_id: string | null;
    relationship_type_raw: string | null;
    parent_entity_ref: string | null;
    child_entity_ref: string | null;
    parent_candidate_id: string | null;
    child_candidate_id: string | null;
    relationship_id_field_path: string | null;
    relationship_type_field_path: string | null;
    parent_ref_field_path: string | null;
    child_ref_field_path: string | null;
    evidence_registered_at: string | null;
    observation_fingerprint: string;
    resolution_state: "RESOLVED" | "UNRESOLVED";
  }>;
};

export type PTLEntityDiscoveryDecisionType =
  | "LINK_EXISTING_SUBJECT"
  | "PROPOSE_SUBJECT_CREATION"
  | "REJECT_CANDIDATE"
  | "CONFIRM_SOURCE_IDENTIFIER"
  | "REJECT_SOURCE_IDENTIFIER"
  | "REQUEST_CANDIDATE_MERGE";

export type PTLEntityDiscoveryDecisionCreate = {
  decision_id: string;
  expected_candidate_version: number;
  decision_type: PTLEntityDiscoveryDecisionType;
  rationale: string;
  target_subject_id?: string | null;
  target_candidate_id?: string | null;
  expected_target_candidate_version?: number | null;
  source_identifier_id?: string | null;
  evidence_observation_id?: string | null;
  decision_context_json?: Record<string, unknown>;
};

export type PTLEntityDiscoveryDecision = {
  decision_id: string;
  workspace_id: number;
  institutional_profile_id: string;
  candidate_id: string | null;
  source_identifier_id: string | null;
  source_relationship_observation_id: string | null;
  decision_type: PTLEntityDiscoveryDecisionType;
  target_subject_id: string | null;
  target_candidate_id: string | null;
  rationale: string;
  decision_context: Record<string, unknown>;
  decided_by_user_id: number;
  created_at: string | null;
};

export type PTLEntityDiscoveryDecisionList = {
  items: PTLEntityDiscoveryDecision[];
  page: number;
  page_size: number;
  total: number;
};

export type PTLPublicClaimRecord = {
  public_record_id: string | null;
  public_record_status: string;
  verification_path: string | null;
  claim: {
    claim_id: number;
    claim_number: number | null;
    name: string | null;
    claim_type: string | null;
    pillar_number: number | null;
    version: number;
    purpose: string | null;
    institutional_question: string | null;
    claim_hash: string | null;
  };
  claim_evidence_intelligence: PTLClaimCEISummary;
  claim_lifecycle: {
    status: string;
    visibility: string;
    verified_at: string | null;
    published_at: string | null;
    locked_at: string | null;
    authority: string;
  };
  observed_scope: {
    period_start: string | null;
    period_end: string | null;
    asset_classes: string[];
    symbols: string[];
    strategies: string[];
    currencies: string[];
    jurisdictions: string[];
    evidence_types: string[];
    scope_kind: "OBSERVED_EVIDENCE_SCOPE";
  };
  evidence_basis: {
    evidence_count: number | null;
    evidence_type_count: number | null;
    source_count: number | null;
    coverage_ratio: number | null;
    required_coverage_ratio: number | null;
    quality: string | null;
    condition_status: "NOT_CLASSIFIED_BY_PTL";
    authority: string;
  };
  verification: {
    available: boolean;
    certificate_id: string | null;
    state: string | null;
    band: string | null;
    score: number | null;
    maximum: number | null;
    version: string | null;
    generated_at: string | null;
    limitations: string[];
    notes: string[];
    authority: "TVS";
  };
  ptl_publication: {
    status: "NOT_A_PTL_PUBLICATION";
    external_access_enabled: false;
    authority: string;
  };
  temporal_validity: {
    status: "NOT_ASSESSED_BY_PTL";
    authority: string;
  };
  canonical_snapshot: {
    snapshot_id: string | null;
    generated_at: string | null;
  };
  notices: string[];
};

export type PTLPublicClaimList = {
  items: PTLPublicClaimRecord[];
  workspace_id: number;
  total: number;
  page_size: number;
  sort: "NEWEST" | "OLDEST";
  has_next: boolean;
  next_cursor: string | null;
  filters: {
    lifecycle: "LOCKED";
    visibility: "PUBLIC";
    claim_type: string | null;
    pillar_number?: number | null;
    search: string | null;
  };
  portfolio_summary?: PTLClaimPortfolioSummary | null;
  source_authority: Record<string, string>;
  ptl_publication_created: false;
  external_access_enabled: false;
};

export function listPTLPublicClaims(
  workspaceId: number,
  options: {
    search?: string;
    claimType?: string;
    sort?: "NEWEST" | "OLDEST";
    pageSize?: number;
    cursor?: string | null;
    pillarNumber?: number;
    includeSummary?: boolean;
  } = {},
): Promise<PTLPublicClaimList> {
  const query = new URLSearchParams();
  query.set("page_size", String(options.pageSize ?? 20));
  query.set("sort", options.sort ?? "NEWEST");
  if (options.search?.trim()) query.set("search", options.search.trim());
  if (options.claimType) query.set("claim_type", options.claimType);
  if (options.cursor) query.set("cursor", options.cursor);
  if (options.pillarNumber !== undefined) query.set("pillar_number", String(options.pillarNumber));
  if (options.includeSummary) query.set("include_summary", "true");

  return apiFetch<PTLPublicClaimList>(`${workspaceRoot(workspaceId)}/public-claims?${query.toString()}`, {
    method: "GET",
    cache: "no-store",
  });
}

export function getPTLPublicClaimCEIDetail(
  workspaceId: number,
  claimId: number,
  versionNumber: number,
): Promise<PTLClaimCEIDetail> {
  if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new RangeError("A positive exact claim ID and version number are required for CEI detail.");
  }
  const query = new URLSearchParams({
    include_cei_detail: "true",
    claim_id: String(claimId),
    version_number: String(versionNumber),
    page_size: "1",
  });
  return apiFetch<PTLClaimCEIDetail>(`${workspaceRoot(workspaceId)}/public-claims?${query.toString()}`, {
    method: "GET",
    cache: "no-store",
  });
}

/**
 * Load the complete cursor-paginated set of eligible public claim versions.
 * The public-claims endpoint is capped at 50 records per page; callers that
 * populate exact-version selectors must not silently stop at the first page.
 */
export async function listAllPTLPublicClaims(
  workspaceId: number,
  options: {
    search?: string;
    claimType?: string;
    sort?: "NEWEST" | "OLDEST";
    pageSize?: number;
  } = {},
): Promise<PTLPublicClaimList> {
  const pageSize = options.pageSize ?? 50;
  if (!Number.isInteger(pageSize) || pageSize < 1 || pageSize > 50) {
    throw new RangeError("Public claim page size must be an integer between 1 and 50.");
  }

  const items: PTLPublicClaimRecord[] = [];
  const seenCursors = new Set<string>();
  const seenClaimVersions = new Set<string>();
  let cursor: string | null = null;

  // A guard prevents a malformed/repeating cursor from keeping the UI in an
  // unbounded loading state. Reaching it fails visibly instead of truncating.
  const MAX_PAGES = 100;
  for (let pageNumber = 1; pageNumber <= MAX_PAGES; pageNumber += 1) {
    const page = await listPTLPublicClaims(workspaceId, {
      ...options,
      pageSize,
      cursor,
    });

    for (const item of page.items) {
      const identity = `${item.claim.claim_id}:${item.claim.version}`;
      if (seenClaimVersions.has(identity)) {
        throw new Error(`The public-claim source returned a duplicate canonical version (${identity}). Refresh and retry.`);
      }
      seenClaimVersions.add(identity);
      items.push(item);
    }

    if (!page.has_next) {
      return {
        ...page,
        items,
        page_size: pageSize,
        has_next: false,
        next_cursor: null,
      };
    }

    const nextCursor = page.next_cursor;
    if (!nextCursor || seenCursors.has(nextCursor)) {
      throw new Error("The public-claim source returned an invalid or repeating pagination cursor. No partial selector list was accepted.");
    }
    if (page.items.length === 0) {
      throw new Error("The public-claim source reported another page without returning records. No partial selector list was accepted.");
    }

    seenCursors.add(nextCursor);
    cursor = nextCursor;
  }

  throw new Error(`The public-claim selector exceeded the ${MAX_PAGES}-page safety limit. Refine the claim search rather than using an incomplete list.`);
}

export type PTLEvidenceTransparencyItem = {
  evidence_type: string;
  registry_lifecycle: string;
  registry_evidence_version: number | null;
  relationship: {
    type: "INCLUDED_IN_OBSERVED_EVIDENCE_SCOPE";
    authority: "UCS_CLAIM_SNAPSHOT_OBSERVED_SCOPE";
    interpretation: string;
  };
  source: {
    status: string;
    provider_name: string | null;
    provider_platform: string | null;
    provider_source_context_detail: string;
    authority: string;
  };
  provenance: {
    status: string;
    acquisition_engines: string[];
    acquisition_methods: string[];
    transformation: Record<string, string | null>;
    transformation_status: string;
    provenance_received_at: string | null;
    source_observed_at: string | null;
    provider_controlled: boolean | null;
  };
  integrity: {
    reference_available: boolean;
    reference_type: string;
    algorithm: string | null;
    fingerprint_prefix: string | null;
    full_reference_exposed: false;
    semantic_limit: string;
  };
  timestamps: {
    registry_registered_at: string | null;
  };
  version_history: {
    current_registry_version: number | null;
    supersession_chain_status: string;
    note: string;
  };
};

export type PTLClaimEvidenceTransparency = {
  claim: {
    claim_id: number;
    claim_number: number | null;
    name: string | null;
    claim_type: string | null;
    version: number;
    lifecycle: "LOCKED";
    visibility: "PUBLIC";
    authority: "CLAIM_OPERATIONS_UCS";
  };
  canonical_snapshot: {
    snapshot_id: string | null;
    generated_at: string | null;
  };
  disclosure: {
    level: "LEVEL_1_PUBLIC_EVIDENCE_SUMMARY_PREVIEW";
    status: "INTERNAL_PREVIEW_NOT_APPROVED_FOR_EXTERNAL_DISCLOSURE";
    external_access_enabled: false;
    raw_evidence_included: false;
    level_2_authorized_inspection: string;
    level_3_restricted_source_inspection: string;
  };
  source_context: {
    evidence_reference_candidates: number;
    references_scanned: number;
    canonical_registry_records_matched: number;
    records_projected: number;
    archived_records_withheld: number;
    unmatched_reference_candidates: number | null;
    unscanned_reference_candidates: number;
    resolution_state: string;
    identifier_disclosure: string;
    raw_payload_disclosure: string;
  };
  observed_evidence_scope: {
    period: {
      period_start: string | null;
      period_end: string | null;
      basis: string;
      not_claim_declared_scope: true;
      timezone_state: string | null;
    };
    evidence_types: string[];
    evidence_count_reported_by_ucs: number | null;
    source_count_reported_by_ucs: number | null;
    resolution_status_reported_by_ucs: string | null;
    generated_at: string | null;
    semantics: string;
  };
  coverage: {
    assessment_state: string;
    authority: string;
    basis: string | null;
    coverage_ratio: number | null;
    required_evidence_coverage_ratio: number | null;
    eligible_object_coverage_ratio: number | null;
    eligible_evidence_class_coverage_ratio: number | null;
    required_evidence_class_count: number | null;
    observed_required_evidence_class_count: number | null;
    denominators: Record<string, unknown>;
    ptl_reassessment_performed: false;
    interpretation: string;
  };
  freshness: {
    status: string;
    authority: string;
    last_registry_registered_at: string | null;
    no_client_side_freshness_calculation: true;
  };
  evidence_relationships: {
    items: PTLEvidenceTransparencyItem[];
    relationship_semantics: string;
  };
  version_history: {
    evidence_record_versions_shown: true;
    supersession_relationships: string;
    historical_reconstruction: string;
  };
  limitations: string[];
  source_authority: Record<string, string>;
  ptl_publication_created: false;
  external_access_enabled: false;
};

export function getPTLClaimEvidenceTransparency(
  workspaceId: number,
  claimId: number,
  versionNumber: number,
): Promise<PTLClaimEvidenceTransparency> {
  if (!Number.isSafeInteger(claimId) || claimId < 1) {
    throw new Error("A valid canonical claim ID is required.");
  }
  if (!Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A valid canonical claim version is required.");
  }
  return apiFetch<PTLClaimEvidenceTransparency>(
    `${workspaceRoot(workspaceId)}/public-claims/${claimId}/versions/${versionNumber}/evidence-transparency`,
    {
      method: "GET",
      cache: "no-store",
    },
  );
}

export type PTLTrustIntelligenceDisclosure = {
  workspace_id: number;
  claim: {
    claim_id: number;
    claim_number: number | null;
    name: string | null;
    claim_type: string;
    version_number: number;
    lifecycle: "LOCKED";
    visibility: "PUBLIC";
    subject_link_status: string;
  };
  assessment: {
    availability: "AVAILABLE" | "NOT_AVAILABLE";
    availability_basis?: string;
    owner: "TRUST_INTELLIGENCE";
    state: string;
    confidence: string;
    readiness: string;
    stability: string;
    trend: string;
    historical_state: string;
    generated_at: string | null;
    snapshot_contract_version: string | null;
    methodology_version: string | null;
    basis: string | null;
    state_reference_status: string;
  };
  scope: {
    basis: string;
    claim_version: number;
    subject_period_scope: string;
    profile_subject_link: string;
  };
  coverage: {
    assessment_state: string;
    evaluation_status: string;
    required_pillar_count: number | null;
    selected_pillar_count: number | null;
    represented_pillar_count: number | null;
    current_pillar_count: number | null;
    stale_pillar_count: number | null;
    missing_pillar_count: number | null;
    unavailable_pillar_count: number | null;
    unresolved_pillar_count: number | null;
    consistency: { current: string; selected: string };
    interpretation: string;
  };
  pillar_states: Array<{
    pillar: string;
    posture: string;
    snapshot_state: string;
    dependency_health: string;
    analytics_state: string;
    freshness_state: string;
    dependency_state: string;
    coverage_state: string;
    authority_state: string;
    revalidation_state: string;
    limitations: string[];
  }>;
  history: {
    status: string;
    authority: string;
    items: Array<{
      state: string;
      generated_at: string | null;
      timestamp_basis: string;
      methodology_version: string | null;
    }>;
    truncated: boolean;
    limitation: string | null;
  };
  material_change: {
    status: string;
    prior_state: string | null;
    current_state: string | null;
    changed_dimensions: string[];
    affected_pillars: string[];
    revalidation_state: string;
    limitations: string[];
  };
  temporal_context: {
    state: string;
    revalidation_required: boolean | null;
    stale_since: string | null;
    prior_state: string | null;
    prior_generated_at: string | null;
    authority: string;
  };
  signals: { status: string; items: string[] };
  score_and_band_disclosure: {
    status: string;
    scores_included: false;
    bands_included: false;
    confidence_dimensions_included: false;
  };
  limitations: string[];
  disclosure: {
    status: "INTERNAL_PREVIEW_ONLY";
    approval_status: "NOT_ESTABLISHED";
    audience_class: null;
    purpose_code: null;
    external_access_enabled: false;
    publication_snapshot_created: false;
    authority: string;
  };
  source_authority: Record<string, string>;
  limitations_notice: string;
};

export function getPTLClaimTrustIntelligenceDisclosure(
  workspaceId: number,
  claimId: number,
  versionNumber: number,
): Promise<PTLTrustIntelligenceDisclosure> {
  return apiFetch<PTLTrustIntelligenceDisclosure>(
    `${workspaceRoot(workspaceId)}/public-claims/${claimId}/versions/${versionNumber}/trust-intelligence-disclosure`,
    { method: "GET", cache: "no-store" },
  );
}

export type PTLHistoricalRegisterRecord = {
  record_type: "SOURCE_EVIDENCE_OBSERVATION" | "SOURCE_METRIC_REPORT" | "MARKET_OBSERVATION" | "ANALYTICAL_OUTPUT_CHANGE_OBSERVED";
  title?: string | null;
  [key: string]: unknown;
};

export type PTLHistoricalSeries = {
  metric_key: string;
  status: string;
  point_count: number;
  points: Array<{ timestamp: string; value: number; timestamp_basis: string }>;
  unit?: string | null;
  display_unit?: string | null;
  display_scale?: number;
  currency_code?: string | null;
  methodology?: string | null;
  limitations?: string[];
  authority?: string;
};

export type PTLHistoricalProfileIntelligence = {
  workspace_id: number;
  claim: {
    claim_id: number;
    version_number: number;
    name: string | null;
    claim_type: string | null;
    lifecycle: "LOCKED";
    visibility: "PUBLIC";
    declared_period_start: string | null;
    declared_period_end: string | null;
    observed_period_start: string | null;
    observed_period_end: string | null;
    declared_strategy_scope_count: number;
    declared_account_scope_count: number;
    declared_account_scope_disclosed: false;
  };
  canonical_snapshot: {
    composite_snapshot_present: boolean;
    snapshot_generated_at: string | null;
    performance_snapshot_present: boolean;
    evidence_snapshot_present: boolean;
    analytics_version: string | null;
    analytics_generated_at: string | null;
    reconstructed_from_exact_claim_version: boolean;
    provenance_status?: string | null;
    snapshot_revision_id?: string | null;
    source_claim_hash?: string | null;
    is_current?: boolean;
  };
  time_axis: {
    basis: string;
    claim_period_start: string | null;
    claim_period_end: string | null;
    selected_start_date: string | null;
    selected_end_date: string | null;
    shared_across_tracks: boolean;
    chronology_precision: string;
    mixed_timestamp_qualification_notice: string;
  };
  tracks: {
    market_state: {
      status: string;
      points: Array<Record<string, unknown>>;
      snapshot_versions: number[];
      snapshot_history_truncated: boolean;
      snapshot_integrity_failures: number;
      latest_context: Record<string, unknown>;
      notice: string;
      authority: string;
    };
    strategy_performance: {
      status: string;
      capital_base_observations_status: string;
      capital_base_observations: PTLHistoricalSeries | null;
      return_series: unknown[];
      return_basis: string;
      canonical_performance_summary_available: boolean;
      canonical_performance_version: string | null;
      canonical_performance_generated_at: string | null;
      scalar_performance_values_disclosed: false;
      notice: string;
      authority: string;
    };
    drawdown_recovery: {
      status: string;
      series: PTLHistoricalSeries[];
      canonical_summaries: Array<Record<string, unknown>>;
      notice: string;
      authority: string;
    };
    material_events: {
      status: string;
      source_observation_count: number;
      source_evidence_observation_count: number;
      source_metric_report_count: number;
      analytical_output_change_count: number;
      account_strategy_event_records_available: boolean;
      notice: string;
      authority: string;
    };
    evidence_coverage: {
      status: string;
      assessment_state: string;
      observed_scope_resolution: string;
      observed_period_start: string | null;
      observed_period_end: string | null;
      required_evidence_coverage_ratio: number | null;
      eligible_evidence_class_coverage_ratio: number | null;
      object_coverage_ratio: number | null;
      required_requirement_count: number | null;
      missing_required_requirement_count: number | null;
      registered_evidence_count: number | null;
      eligible_evidence_count: number | null;
      coverage_basis: string | null;
      temporal_interval_coverage: string;
      notice: string;
      authority: string;
    };
  };
  episode_windows: { status: string; windows: unknown[]; reason: string };
  historical_findings: { status: string; items: unknown[]; reason: string };
  register: {
    items: PTLHistoricalRegisterRecord[];
    pagination: {
      page: number;
      page_size: number;
      total_filtered_records: number;
      has_next: boolean;
      source_history_truncated: boolean;
      omitted_source_evidence_events: number;
      register_projection_limit: number;
    };
    filters: { record_type: string | null; start_date: string | null; end_date: string | null };
  };
  source_authority: Record<string, string>;
  interpretation_guardrails: Record<string, boolean | string>;
  disclosure: {
    status: string;
    approval_status: string;
    audience_class: string;
    external_access_enabled: false;
    publication_snapshot_created: false;
    recipient_grant_created: false;
    authority: string;
  };
  notices: string[];
};

export function getPTLClaimHistoricalProfileIntelligence(
  workspaceId: number,
  claimId: number,
  versionNumber: number,
  options: {
    startDate?: string | null;
    endDate?: string | null;
    recordType?: string | null;
    search?: string | null;
    page?: number;
    pageSize?: number;
  } = {},
): Promise<PTLHistoricalProfileIntelligence> {
  if (!Number.isSafeInteger(claimId) || claimId < 1) {
    throw new Error("A valid canonical claim ID is required.");
  }
  if (!Number.isSafeInteger(versionNumber) || versionNumber < 1) {
    throw new Error("A valid canonical claim version is required.");
  }
  const query = new URLSearchParams();
  if (options.startDate) query.set("start_date", options.startDate);
  if (options.endDate) query.set("end_date", options.endDate);
  if (options.recordType) query.set("record_type", options.recordType);
  if (options.search?.trim()) query.set("search", options.search.trim().slice(0, 100));
  query.set("page", String(options.page ?? 1));
  query.set("page_size", String(options.pageSize ?? 25));
  return apiFetch<PTLHistoricalProfileIntelligence>(
    `${workspaceRoot(workspaceId)}/public-claims/${claimId}/versions/${versionNumber}/historical-profile-intelligence?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export type PTLIISHandoffReviewState =
  | "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW"
  | "EXPIRED_BEFORE_PTL_REVIEW"
  | "BLOCKED_INTEGRITY_NOT_ESTABLISHED";

export type PTLIISHandoffListItem = {
  handoff_id: string;
  review_state: PTLIISHandoffReviewState;
  publication_state: "NOT_PUBLISHED";
  publication_authorized: false;
  public_url_created: false;
  handoff_recorded_at: string;
  report: {
    title: string;
    report_type: string;
    version_number: number;
    disclosure_layer: string;
    source_report_version: string;
    effective_at: string | null;
    created_at: string | null;
  } | null;
  approval: {
    quorum_status: "VERIFIED" | "NOT_ESTABLISHED";
    required_approvals?: number;
    approved_count?: number;
  };
  integrity: Record<string, string | number>;
  projection: null;
  limitations: string[];
  grant_expires_at?: string;
};

export type PTLIISHandoffDetail = Omit<PTLIISHandoffListItem, "report" | "approval" | "projection" | "grant_expires_at"> & {
  report: NonNullable<PTLIISHandoffListItem["report"]>;
  approval: { quorum_status: "VERIFIED"; required_approvals: 2; approved_count: 2 };
  grant_expires_at: string;
  projection: {
    metadata: Record<string, unknown>;
    source_lineage: Record<string, unknown>;
    sections: Array<Record<string, unknown>>;
  };
  disclosure_created_at: string;
  purpose: "PUBLICATION_REVIEW";
  audience: "ALLOCATOR_REDACTED_PREVIEW";
  review_authority_required: "PUBLIC_TRUST_LAYER:PUBLISH";
  publication_performed: false;
};

export type PTLIISHandoffList = {
  items: PTLIISHandoffListItem[];
  page: number;
  page_size: number;
  has_next: boolean;
  items_returned: number;
  review_authority_required: "PUBLIC_TRUST_LAYER:PUBLISH";
  publication_performed: false;
};

export function listPTLIISHandoffs(
  workspaceId: number,
  options: { page?: number; pageSize?: number } = {},
): Promise<PTLIISHandoffList> {
  const query = new URLSearchParams();
  query.set("page", String(options.page ?? 1));
  query.set("page_size", String(options.pageSize ?? 25));
  return apiFetch<PTLIISHandoffList>(
    `${workspaceRoot(workspaceId)}/investigation-disclosure-handoffs?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLIISHandoff(workspaceId: number, handoffId: string): Promise<PTLIISHandoffDetail> {
  if (!handoffId.trim() || handoffId.length > 256) {
    throw new Error("A valid IIS disclosure handoff reference is required.");
  }
  return apiFetch<PTLIISHandoffDetail>(
    `${workspaceRoot(workspaceId)}/investigation-disclosure-handoffs/${encodeURIComponent(handoffId)}`,
    { method: "GET", cache: "no-store" },
  );
}


// PTL-07 — immutable internal artifacts. PTL-08 will own all publication and sharing controls.
export type PTLArtifactType =
  | "VERIFICATION_CERTIFICATE"
  | "ALLOCATOR_DUE_DILIGENCE_REPORT"
  | "INSTITUTIONAL_CLAIM_REPORT"
  | "EVIDENCE_BUNDLE"
  | "INVESTIGATION_REPORT_PROJECTION";

export type PTLArtifactRecord = {
  artifact_id: string;
  artifact_version: number;
  artifact_type: PTLArtifactType;
  title: string;
  classification: string;
  intended_audience: string;
  purpose_code: string;
  artifact_status: "GENERATED_INTERNAL_PREVIEW";
  file_name: string;
  media_type: string;
  content_sha256: string;
  byte_length: number;
  render_input_sha256: string;
  renderer: Record<string, unknown>;
  source_summary: {
    source_count: number;
    method_count: number;
    source_domains: string[];
    limitations: string[];
  };
  scope: Record<string, unknown>;
  publication_authorized: false;
  external_access_enabled: false;
  created_at: string | null;
  download_available: boolean;
  version_relationship?: { kind: "INITIAL_VERSION" | "NEW_VERSION"; predecessor_version: number | null };
  publication_readiness?: PTLArtifactPublicationReadiness;
};

export type PTLArtifactPublicationReadiness = {
  source_adapter_supported: boolean;
  rpt2_locator_status: "PENDING_PUBLICATION" | "MISSING" | "INVALID";
  aiv2_link_present: boolean;
  candidate_for_review: boolean;
  handoff_id: string | null;
  public_summary_only: true;
  pdf_file_access_authorized: false;
  blockers: string[];
};

export type PTLArtifactDetail = PTLArtifactRecord & {
  integrity: {
    artifact_id: string;
    artifact_version: number;
    manifest_sha256: string;
    signing_key_id: string;
  } | null;
  publication_readiness: PTLArtifactPublicationReadiness;
  integrity_verification?: {
    verification_status: string;
    signature_valid?: boolean;
    signing_key_trusted_at_issuance?: boolean;
    [key: string]: unknown;
  };
};

export type PTLArtifactList = {
  items: PTLArtifactRecord[];
  page: number;
  page_size: number;
  total: number;
  has_more: boolean;
  publication_performed: false;
};

export type PTLArtifactCreatePayload = {
  artifact_type: PTLArtifactType;
  artifact_id?: string;
  title?: string;
  claim?: { claim_id: number; version_number: number };
  claims?: Array<{ claim_id: number; version_number: number }>;
  subject_id?: string;
  handoff_id?: string;
  included_artifacts?: Array<{ artifact_id: string; artifact_version: number }>;
  recipient_access_ready?: boolean;
};

export function listPTLArtifacts(
  workspaceId: number,
  options: { page?: number; pageSize?: number; artifactType?: PTLArtifactType } = {},
): Promise<PTLArtifactList> {
  const query = new URLSearchParams();
  query.set("page", String(options.page ?? 1));
  query.set("page_size", String(options.pageSize ?? 25));
  if (options.artifactType) query.set("artifact_type", options.artifactType);
  return apiFetch<PTLArtifactList>(`${workspaceRoot(workspaceId)}/artifacts?${query.toString()}`, {
    method: "GET",
    cache: "no-store",
  });
}

export function createPTLArtifact(workspaceId: number, payload: PTLArtifactCreatePayload): Promise<PTLArtifactRecord> {
  return apiFetch<PTLArtifactRecord>(`${workspaceRoot(workspaceId)}/artifacts`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getPTLArtifact(
  workspaceId: number,
  artifactId: string,
  artifactVersion: number,
): Promise<PTLArtifactDetail> {
  if (!artifactId.trim() || !Number.isSafeInteger(artifactVersion) || artifactVersion < 1) {
    throw new Error("A valid exact PTL artifact version is required.");
  }
  return apiFetch<PTLArtifactDetail>(
    `${workspaceRoot(workspaceId)}/artifacts/${encodeURIComponent(artifactId)}?artifact_version=${artifactVersion}`,
    { method: "GET", cache: "no-store" },
  );
}

export async function downloadPTLArtifact(
  workspaceId: number,
  artifactId: string,
  artifactVersion: number,
): Promise<{ blob: Blob; fileName: string }> {
  if (!artifactId.trim() || !Number.isSafeInteger(artifactVersion) || artifactVersion < 1) {
    throw new Error("A valid PTL artifact version is required.");
  }
  const response = await browserFetch(
    `/api${workspaceRoot(workspaceId)}/artifacts/${encodeURIComponent(artifactId)}/download?artifact_version=${artifactVersion}`,
    { method: "GET", cache: "no-store" },
  );
  if (!response.ok) {
    let message = `Artifact download failed (${response.status}).`;
    try {
      const payload = await response.clone().json() as { detail?: { message?: string } | string };
      if (typeof payload.detail === "string") message = payload.detail;
      else if (payload.detail && typeof payload.detail === "object" && payload.detail.message) message = payload.detail.message;
    } catch {
      // Preserve the status-derived message when the response is not JSON.
    }
    throw new Error(message);
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = disposition.match(/filename="?([^";]+)"?/i);
  return { blob: await response.blob(), fileName: match?.[1] ?? `ptl-artifact-v${artifactVersion}` };
}


export type PTLReportPublicationReviewEvent = {
  event_id: string;
  event_sequence: number;
  event_type: string;
  approval_stage: "DISCLOSURE_REVIEW" | "PUBLICATION_AUTHORIZATION" | null;
  decision: "APPROVED" | "REJECTED" | null;
  reason: string;
  actor_user_id: number;
  event_sha256: string;
  created_at: string;
};

export type PTLReportPublicationReview = {
  review_id: string;
  public_report_id: string;
  report_type: string;
  report_title: string;
  report_version: number;
  report_series_id: string;
  source_type: string;
  source_reference: string;
  source_version: string;
  ptl_artifact_id: string;
  ptl_artifact_version: number;
  integrity_artifact_version: number;
  integrity_manifest_sha256: string;
  source_classification: string;
  public_summary: string;
  disclosure_mode: "SUMMARY_ONLY" | "REDACTED_SUMMARY";
  projection_sha256: string;
  submitted_by_user_id: number;
  review_status: string;
  publication_authorized: boolean;
  publication_status: "NOT_PUBLISHED" | "PUBLISHED" | "REVOKED";
  events: PTLReportPublicationReviewEvent[];
};

export type PTLReportPublicationReviewList = {
  items: PTLReportPublicationReview[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
};

export type PTLReportPublicationReviewCreatePayload = {
  source_kind: "PTL_ARTIFACT" | "IIS_HANDOFF";
  ptl_artifact_id: string;
  ptl_artifact_version: number;
  handoff_id?: string;
  report_title: string;
  public_summary: string;
  disclosure_mode: "SUMMARY_ONLY" | "REDACTED_SUMMARY";
  report_version?: number;
};

export function listPTLReportPublicationReviews(
  workspaceId: number,
  options: { page?: number; pageSize?: number } = {},
): Promise<PTLReportPublicationReviewList> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 25),
  });
  return apiFetch<PTLReportPublicationReviewList>(
    `${workspaceRoot(workspaceId)}/report-publication-reviews?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function getPTLReportPublicationReview(
  workspaceId: number,
  reviewId: string,
): Promise<PTLReportPublicationReview> {
  return apiFetch<PTLReportPublicationReview>(
    `${workspaceRoot(workspaceId)}/report-publication-reviews/${encodeURIComponent(reviewId)}`,
    { method: "GET", cache: "no-store" },
  );
}

export function createPTLReportPublicationReview(
  workspaceId: number,
  payload: PTLReportPublicationReviewCreatePayload,
): Promise<{ review_id: string; public_report_id: string; report_type: string; report_title: string; report_version: number; report_series_id: string; projection_sha256: string; review_status: string; publication_authorized: false; public_url_created: false }> {
  return apiFetch(
    `${workspaceRoot(workspaceId)}/report-publication-reviews`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function decidePTLReportPublicationReview(
  workspaceId: number,
  reviewId: string,
  payload: {
    approval_stage: "DISCLOSURE_REVIEW" | "PUBLICATION_AUTHORIZATION";
    decision: "APPROVED" | "REJECTED";
    reason: string;
  },
): Promise<{ approval_stage: string; decision: string; actor_user_id: number; review_status: string; publication_authorized: false }> {
  return apiFetch(
    `${workspaceRoot(workspaceId)}/report-publication-reviews/${encodeURIComponent(reviewId)}/decisions`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function publishPTLReportPublicationReview(
  workspaceId: number,
  reviewId: string,
  reason: string,
): Promise<Record<string, unknown>> {
  return apiFetch(
    `${workspaceRoot(workspaceId)}/report-publication-reviews/${encodeURIComponent(reviewId)}/publish`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
}

// PTL-08 Publication, Sharing & Disclosure Governance.
export type PTLAudienceClass =
  | "ALLOCATOR"
  | "REGULATOR"
  | "INDEPENDENT_AUDITOR"
  | "MANAGEMENT_REPRESENTATIVE"
  | "INTERNAL_USER";

export type PTLPurposeCode =
  | "ALLOCATOR_DUE_DILIGENCE"
  | "REGULATORY_REQUEST"
  | "INDEPENDENT_AUDIT"
  | "LEGAL_PROCESS"
  | "INTERNAL_OVERSIGHT"
  | "MANAGEMENT_RESPONSE";

export type PTLGovernancePublication = {
  publication_id: string;
  workspace_id: number;
  subject_id: string;
  lifecycle_state: string;
  publication_version: number;
  source_profile_version: number | null;
  audience_class: PTLAudienceClass | null;
  purpose_code: PTLPurposeCode | null;
  valid_from: string | null;
  valid_to: string | null;
  published_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  latest_disclosure_snapshot: {
    snapshot_id: string;
    disclosure_sha256: string;
    audience_class: PTLAudienceClass;
    purpose_code: PTLPurposeCode;
    policy_version: string;
  } | null;
  latest_source_snapshot: {
    snapshot_id: string;
    snapshot_sha256: string;
    publication_version: number;
    snapshot_kind: "DRAFT_PREVIEW";
    created_at: string | null;
  } | null;
  active_recipient_grant_count: number;
  external_access_enabled: boolean;
  source_profile_current: boolean;
  effective_access_state: string;
};

export type PTLDisclosureSnapshot = {
  snapshot_id: string;
  publication_version: number;
  source_snapshot_id: string;
  source_snapshot_sha256: string;
  audience_class: PTLAudienceClass;
  purpose_code: PTLPurposeCode;
  policy_version: string;
  permitted_fields: string[];
  disclosure_sha256: string;
  disclosure_payload: Record<string, unknown>;
  created_by_user_id: number;
  created_at: string | null;
};

export type PTLPublicationApproval = {
  approval_id: string;
  publication_version: number;
  disclosure_snapshot_id: string;
  disclosure_sha256: string;
  approval_stage: "INSTITUTIONAL_ATTESTATION" | "TTL_PUBLICATION_APPROVAL";
  decision: "APPROVED" | "REJECTED";
  decision_reason: string | null;
  actor_user_id: number;
  created_at: string | null;
};

export type PTLRecipientGrantRecord = {
  grant_id: string;
  publication_version: number;
  audience_class: PTLAudienceClass;
  purpose_code: PTLPurposeCode;
  recipient_reference_fingerprint: string;
  issued_by_user_id: number;
  created_at: string | null;
  expires_at: string | null;
  revoked: boolean;
  revoked_at: string | null;
  token_is_retrievable: false;
};

export type PTLRecipientAccessEvent = {
  event_id: string;
  grant_id: string;
  disclosure_snapshot_id: string;
  publication_version: number;
  audience_class: PTLAudienceClass;
  purpose_code: PTLPurposeCode;
  recipient_reference_fingerprint: string;
  accessed_at: string | null;
};

export type PTLPublicationGovernanceEvent = {
  event_id: string;
  event_sequence: number;
  event_type: string;
  actor_user_id: number;
  event_payload: Record<string, unknown>;
  disclosure_snapshot_id: string | null;
  recipient_grant_id: string | null;
  previous_event_sha256: string | null;
  event_sha256: string;
  created_at: string | null;
};

export type PTLPublicationGovernanceDetail = {
  publication: PTLGovernancePublication;
  eligibility: {
    eligible: boolean;
    source_snapshot_id: string | null;
    source_snapshot_sha256: string | null;
    source_profile_version: number;
    reasons: string[];
    supported_sections: string[];
    supported_fields: string[];
    policy_version: string;
  } | null;
  disclosure_snapshots: PTLDisclosureSnapshot[];
  approvals: PTLPublicationApproval[];
  recipient_grants: PTLRecipientGrantRecord[];
  recipient_access_events: PTLRecipientAccessEvent[];
  events: PTLPublicationGovernanceEvent[];
  event_chain_integrity: "VERIFIED";
  policy_version: string;
};

export type PTLRecipientGrantIssueResult = {
  grant_id: string;
  publication_id: string;
  publication_version: number;
  audience_class: PTLAudienceClass;
  purpose_code: PTLPurposeCode;
  recipient_reference_fingerprint: string;
  expires_at: string;
  recipient_token: string;
  token_delivery_notice: string;
};

function governanceRoot(workspaceId: number): string {
  return `${workspaceRoot(workspaceId)}/governance`;
}

export function listPTLGovernancePublications(workspaceId: number): Promise<{
  items: PTLGovernancePublication[];
  count: number;
  policy_version: string;
}> {
  return apiFetch<{ items: PTLGovernancePublication[]; count: number; policy_version: string }>(`${governanceRoot(workspaceId)}/publications`, { method: "GET", cache: "no-store" });
}

export function getPTLPublicationGovernance(
  workspaceId: number,
  publicationId: string,
): Promise<PTLPublicationGovernanceDetail> {
  return apiFetch<PTLPublicationGovernanceDetail>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}`, {
    method: "GET",
    cache: "no-store",
  });
}

export function getPTLPublicationEligibility(
  workspaceId: number,
  publicationId: string,
): Promise<PTLPublicationGovernanceDetail["eligibility"]> {
  return apiFetch<PTLPublicationGovernanceDetail["eligibility"]>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}/eligibility`, {
    method: "GET",
    cache: "no-store",
  });
}

export function createPTLDisclosureSnapshot(
  workspaceId: number,
  publicationId: string,
  payload: {
    source_snapshot_id: string;
    audience_class: PTLAudienceClass;
    purpose_code: PTLPurposeCode;
    permitted_fields: string[];
  },
): Promise<PTLDisclosureSnapshot> {
  return apiFetch<PTLDisclosureSnapshot>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}/disclosure-snapshots`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function submitPTLPublicationForReview(
  workspaceId: number,
  publicationId: string,
  disclosureSnapshotId: string,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}/submit-review`, {
    method: "POST",
    body: JSON.stringify({ disclosure_snapshot_id: disclosureSnapshotId }),
  });
}

export function requestPTLPublicationApproval(
  workspaceId: number,
  publicationId: string,
  disclosureSnapshotId: string,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}/request-approval`, {
    method: "POST",
    body: JSON.stringify({ disclosure_snapshot_id: disclosureSnapshotId }),
  });
}

export function recordPTLPublicationApproval(
  workspaceId: number,
  publicationId: string,
  payload: {
    disclosure_snapshot_id: string;
    approval_stage: "INSTITUTIONAL_ATTESTATION" | "TTL_PUBLICATION_APPROVAL";
    decision: "APPROVED" | "REJECTED";
    decision_reason?: string | null;
  },
): Promise<PTLPublicationApproval> {
  return apiFetch<PTLPublicationApproval>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}/approvals`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function publishPTLPublication(
  workspaceId: number,
  publicationId: string,
  payload: { disclosure_snapshot_id: string; valid_from: string; valid_to?: string | null; reason: string },
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}/publish`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function transitionPTLPublication(
  workspaceId: number,
  publicationId: string,
  transition: "suspend" | "withdraw" | "revalidate" | "revalidation-result" | "expire",
  payload?: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}/${transition}`, {
    method: "POST",
    body: JSON.stringify(payload ?? {}),
  });
}

export function createPTLPublicationRevision(
  workspaceId: number,
  publicationId: string,
  reason: string,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}/revisions`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export function issuePTLRecipientGrant(
  workspaceId: number,
  publicationId: string,
  payload:
    | {
        disclosure_snapshot_id: string;
        recipient_reference: string;
        recipient_identity_attested: true;
        recipient_attestation_reason: string;
        recipient_user_id?: never;
        expires_at: string;
      }
    | {
        disclosure_snapshot_id: string;
        recipient_user_id: number;
        recipient_reference?: never;
        expires_at: string;
      },
): Promise<PTLRecipientGrantIssueResult> {
  return apiFetch<PTLRecipientGrantIssueResult>(`${governanceRoot(workspaceId)}/publications/${encodeURIComponent(publicationId)}/recipient-grants`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function revokePTLRecipientGrant(
  workspaceId: number,
  grantId: string,
  reason: string,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(`${governanceRoot(workspaceId)}/recipient-grants/${encodeURIComponent(grantId)}/revoke`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}
// TTL-PTL-RECIPIENT-REGISTRY-API-V5
export type PTLRecipientRegistryAudienceClass =
  | "ALLOCATOR"
  | "REGULATOR"
  | "INDEPENDENT_AUDITOR"
  | "MANAGEMENT_REPRESENTATIVE";

export type PTLRecipientRegistrationState =
  | "PENDING_VERIFICATION"
  | "VERIFIED"
  | "SUSPENDED"
  | "REVOKED";

export type PTLRecipientRegistration = {
  registration_id: string;
  workspace_id: number;
  recipient_entity_id: string;
  recipient_reference: string;
  legal_name: string;
  institution_type: string;
  jurisdiction: string | null;
  registry_authority: string | null;
  external_registry_reference: string | null;
  audience_class: PTLRecipientRegistryAudienceClass;
  lifecycle_state: PTLRecipientRegistrationState;
  identity_assurance_level: "DECLARED" | "DOCUMENTED" | "REGISTRY_CONFIRMED" | "APPROVER_ATTESTED";
  evidence_source_type: string | null;
  evidence_version: number | null;
  evidence_reference: string | null;
  evidence_reference_fingerprint: string | null;
  evidence_sha256: string | null;
  created_by_user_id: number;
  verified_by_user_id: number | null;
  verified_at: string | null;
  suspended_at: string | null;
  revoked_at: string | null;
  version_number: number;
  created_at: string | null;
  updated_at: string | null;
  event_chain_integrity: "VERIFIED";
  event_count: number;
};

export type PTLRecipientRegistrationList = {
  items: PTLRecipientRegistration[];
  count: number;
  workspace_id: number;
};

export type PTLRecipientRegistrationCreate = {
  audience_class: PTLRecipientRegistryAudienceClass;
  reason: string;
  recipient_reference?: string | null;
  legal_name?: string | null;
  institution_type?: string | null;
  jurisdiction?: string | null;
  registry_authority?: string | null;
  external_registry_reference?: string | null;
};

export type PTLRecipientRegistrationVerify = {
  identity_assurance_level: "DOCUMENTED" | "REGISTRY_CONFIRMED";
  evidence_source_type: "EVIDENCE_REGISTRY" | "DOCUMENTARY_EVIDENCE";
  evidence_reference: string;
  evidence_version: number;
  evidence_sha256: string;
  documentary_identity_attested?: boolean;
  reason: string;
};

export type PTLRecipientRegistrationTransition = { reason: string };

export type PTLRecipientIdentityDocument = {
  canonical_evidence_id: string;
  evidence_version: number;
  evidence_sha256: string;
  lifecycle: "REGISTERED" | "ARCHIVED" | string;
  file_name: string;
  media_type: string;
  byte_length: number;
  uploaded_by_user_id: number;
  uploaded_at: string | null;
  aiv2_manifest_sha256: string;
};

export type PTLRecipientIdentityDocumentList = {
  workspace_id: number;
  registration_id: string;
  items: PTLRecipientIdentityDocument[];
  count: number;
};

export type PTLRecipientIdentityDocumentUpload = {
  workspace_id: number;
  registration_id: string;
  canonical_evidence_id: string;
  evidence_version: number;
  evidence_sha256: string;
  file_name: string;
  media_type: string;
  byte_length: number;
  idempotent_replay: boolean;
};

export function uploadPTLRecipientIdentityDocument(
  workspaceId: number,
  registrationId: string,
  file: File,
  reason: string,
): Promise<PTLRecipientIdentityDocumentUpload> {
  const form = new FormData();
  form.set("file", file);
  form.set("reason", reason);
  return apiFetch<PTLRecipientIdentityDocumentUpload>(
    `${workspaceRoot(workspaceId)}/recipient-registry/registrations/${encodeURIComponent(registrationId)}/documents`,
    { method: "POST", body: form },
  );
}

export function listPTLRecipientIdentityDocuments(
  workspaceId: number,
  registrationId: string,
): Promise<PTLRecipientIdentityDocumentList> {
  return apiFetch<PTLRecipientIdentityDocumentList>(
    `${workspaceRoot(workspaceId)}/recipient-registry/registrations/${encodeURIComponent(registrationId)}/documents`,
    { method: "GET", cache: "no-store" },
  );
}

export async function downloadPTLRecipientIdentityDocument(
  workspaceId: number,
  registrationId: string,
  canonicalEvidenceId: string,
): Promise<{ blob: Blob; fileName: string }> {
  const response = await browserFetch(
    `/api${workspaceRoot(workspaceId)}/recipient-registry/registrations/${encodeURIComponent(registrationId)}/documents/${encodeURIComponent(canonicalEvidenceId)}/download`,
    { method: "GET", cache: "no-store" },
  );
  if (!response.ok) {
    let message = `Identity document download failed (${response.status}).`;
    try {
      const payload = await response.clone().json() as { detail?: { message?: string } | string };
      if (typeof payload.detail === "string") message = payload.detail;
      else if (payload.detail && typeof payload.detail === "object" && payload.detail.message) message = payload.detail.message;
    } catch {
      // Keep the response-derived error if the body is not JSON.
    }
    throw new Error(message);
  }
  if (response.headers.get("X-PTL-Document-Integrity") !== "VERIFIED") {
    throw new Error("The document did not return a verified Artifact Integrity response.");
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = disposition.match(/filename="?([^";]+)"?/i);
  return { blob: await response.blob(), fileName: match?.[1] ?? "recipient-identity-document" };
}

export function rejectPTLRecipientIdentityDocument(
  workspaceId: number,
  registrationId: string,
  canonicalEvidenceId: string,
  reason: string,
): Promise<{ workspace_id: number; registration_id: string; canonical_evidence_id: string; lifecycle: "ARCHIVED"; idempotent_replay: boolean }> {
  return apiFetch(
    `${workspaceRoot(workspaceId)}/recipient-registry/registrations/${encodeURIComponent(registrationId)}/documents/${encodeURIComponent(canonicalEvidenceId)}/reject`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
}

export function listPTLRecipientRegistrations(
  workspaceId: number,
): Promise<PTLRecipientRegistrationList> {
  return apiFetch<PTLRecipientRegistrationList>(
    `${workspaceRoot(workspaceId)}/recipient-registry/registrations`,
    { cache: "no-store" },
  );
}

export function createPTLRecipientRegistration(
  workspaceId: number,
  payload: PTLRecipientRegistrationCreate,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(
    `${workspaceRoot(workspaceId)}/recipient-registry/registrations`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function verifyPTLRecipientRegistration(
  workspaceId: number,
  registrationId: string,
  payload: PTLRecipientRegistrationVerify,
): Promise<Record<string, unknown>> {
  const operation = payload.evidence_source_type === "DOCUMENTARY_EVIDENCE"
    ? "verify-documentary"
    : "verify";
  return apiFetch<Record<string, unknown>>(
    `${workspaceRoot(workspaceId)}/recipient-registry/registrations/${encodeURIComponent(registrationId)}/${operation}`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function suspendPTLRecipientRegistration(
  workspaceId: number,
  registrationId: string,
  payload: PTLRecipientRegistrationTransition,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(
    `${workspaceRoot(workspaceId)}/recipient-registry/registrations/${encodeURIComponent(registrationId)}/suspend`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function revokePTLRecipientRegistration(
  workspaceId: number,
  registrationId: string,
  payload: PTLRecipientRegistrationTransition,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(
    `${workspaceRoot(workspaceId)}/recipient-registry/registrations/${encodeURIComponent(registrationId)}/revoke`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export type PTLArtifactFileAccessAuditEvent = {
  event_id: string;
  event_sequence: number;
  event_type: "REQUESTED" | "DISTRIBUTION_AUTHORIZED" | "APPROVED" | "REJECTED" | "CANCELLED" | "GRANT_ISSUED" | "GRANT_REVOKED" | "DOWNLOAD_CONSUMED";
  actor_user_id: number | null;
  grant_id: string | null;
  event_payload: Record<string, unknown>;
  previous_event_sha256: string | null;
  event_sha256: string;
  created_at: string | null;
};

export type PTLArtifactFileAccessRequest = {
  request_id: string;
  workspace_id: number;
  artifact_id: string;
  artifact_version: number;
  artifact_type: "ALLOCATOR_DUE_DILIGENCE_REPORT" | "EVIDENCE_BUNDLE";
  recipient_registration_id: string;
  recipient_reference: string;
  recipient_legal_name: string;
  recipient_audience_class: string;
  recipient_lifecycle_state: string;
  requester_user_id: number;
  request_status: "PENDING_APPROVAL" | "APPROVED" | "REJECTED" | "CANCELLED" | "DIRECT_AUTHORIZED";
  purpose: string;
  approver_user_id: number | null;
  decision_reason: string | null;
  decided_at: string | null;
  created_at: string | null;
  grant: {
    grant_id: string;
    expires_at: string;
    consumed: boolean;
    revoked: boolean;
  } | null;
  audit_events: PTLArtifactFileAccessAuditEvent[];
};

export type PTLArtifactFileAccessRequestList = {
  items: PTLArtifactFileAccessRequest[];
  count: number;
  workspace_id: number;
};

export type PTLArtifactFileAccessRequestCreate = {
  artifact_id: string;
  artifact_version: number;
  recipient_registration_id: string;
  purpose: string;
};

export type PTLArtifactFileAccessDecisionResult = {
  request_id: string;
  request_status: "APPROVED" | "REJECTED";
  grant_id?: string;
  recipient_file_token?: string;
  recipient_reference?: string;
  token_expires_in_seconds?: number;
  delivery_notice?: string;
};

export function listPTLArtifactFileAccessRequests(
  workspaceId: number,
  options: { requestStatus?: string; limit?: number } = {},
): Promise<PTLArtifactFileAccessRequestList> {
  const query = new URLSearchParams({ limit: String(options.limit ?? 100) });
  if (options.requestStatus) query.set("request_status", options.requestStatus);
  return apiFetch<PTLArtifactFileAccessRequestList>(
    `${workspaceRoot(workspaceId)}/recipient-file-access/requests?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function createPTLArtifactFileAccessRequest(
  workspaceId: number,
  payload: PTLArtifactFileAccessRequestCreate,
): Promise<{ request_id: string; request_status: "PENDING_APPROVAL"; artifact_id: string; artifact_version: number }> {
  return apiFetch(
    `${workspaceRoot(workspaceId)}/recipient-file-access/requests`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function decidePTLArtifactFileAccessRequest(
  workspaceId: number,
  requestId: string,
  payload: { decision: "APPROVED" | "REJECTED"; reason: string },
): Promise<PTLArtifactFileAccessDecisionResult> {
  return apiFetch(
    `${workspaceRoot(workspaceId)}/recipient-file-access/requests/${encodeURIComponent(requestId)}/decision`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function revokePTLArtifactFileAccessGrant(
  workspaceId: number,
  grantId: string,
  payload: { reason: string },
): Promise<{ grant_id: string; revoked: true }> {
  return apiFetch(
    `${workspaceRoot(workspaceId)}/recipient-file-access/grants/${encodeURIComponent(grantId)}/revoke`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}


export type PTLPrivateDistributionEligibleReport = {
  publication_review_id: string;
  public_report_id: string;
  publication_review: {
    review_id: string;
    disclosure_review_status: "APPROVED";
    publication_authorization_status: "APPROVED";
    publication_status: "PUBLISHED";
  };
  artifact: {
    artifact_id: string;
    artifact_version: number;
    artifact_type: "ALLOCATOR_DUE_DILIGENCE_REPORT";
    title: string;
    classification: "CONFIDENTIAL" | "RESTRICTED";
    file_name: string;
    media_type: "application/pdf";
  };
  aiv2: {
    verification_status: "VERIFIED";
    manifest_sha256: string;
    content_sha256: string;
    byte_length: number;
    signing_key_trusted_at_issuance: true;
  };
};

export type PTLPrivateDistributionEligibleReportList = {
  workspace_id: number;
  items: PTLPrivateDistributionEligibleReport[];
  count: number;
};

export type PTLPrivateReportDistributionGrant = PTLArtifactFileAccessRequest & {
  artifact_title: string;
  classification: "CONFIDENTIAL" | "RESTRICTED";
  publication_review_id: string;
  publication_review: { review_id: string } | null;
  request_status: "DIRECT_AUTHORIZED";
};

export type PTLPrivateReportDistributionGrantList = {
  workspace_id: number;
  items: PTLPrivateReportDistributionGrant[];
  count: number;
};

export type PTLPrivateReportDistributionGrantIssue = {
  request_id: string;
  request_status: "DIRECT_AUTHORIZED";
  grant_id: string;
  recipient_file_token: string;
  recipient_reference: string;
  token_expires_in_seconds: number;
  publication_review: PTLPrivateDistributionEligibleReport["publication_review"];
  artifact: PTLPrivateDistributionEligibleReport["artifact"];
  delivery_notice: string;
};

export function listPTLPrivateDistributionEligibleReports(
  workspaceId: number,
): Promise<PTLPrivateDistributionEligibleReportList> {
  return apiFetch<PTLPrivateDistributionEligibleReportList>(
    `${workspaceRoot(workspaceId)}/recipient-file-distribution/eligible-reports`,
    { method: "GET", cache: "no-store" },
  );
}

export function listPTLPrivateReportDistributionGrants(
  workspaceId: number,
  limit = 200,
): Promise<PTLPrivateReportDistributionGrantList> {
  const query = new URLSearchParams({ limit: String(limit) });
  return apiFetch<PTLPrivateReportDistributionGrantList>(
    `${workspaceRoot(workspaceId)}/recipient-file-distribution/grants?${query.toString()}`,
    { method: "GET", cache: "no-store" },
  );
}

export function issuePTLPrivateReportDistributionGrant(
  workspaceId: number,
  reviewId: string,
  payload: { recipient_registration_id: string; purpose: string; validity_minutes: number },
): Promise<PTLPrivateReportDistributionGrantIssue> {
  return apiFetch<PTLPrivateReportDistributionGrantIssue>(
    `${workspaceRoot(workspaceId)}/recipient-file-distribution/reports/${encodeURIComponent(reviewId)}/grants`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function revokePTLPrivateReportDistributionGrant(
  workspaceId: number,
  grantId: string,
  payload: { reason: string },
): Promise<{ grant_id: string; revoked: true }> {
  return apiFetch<{ grant_id: string; revoked: true }>(
    `${workspaceRoot(workspaceId)}/recipient-file-distribution/grants/${encodeURIComponent(grantId)}/revoke`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}
