import { apiFetch } from "./api";

export type DataGovernanceClassificationLevel = "PUBLIC" | "INTERNAL" | "CONFIDENTIAL" | "RESTRICTED";
export type DataGovernanceSensitivityLevel = "INTERNAL" | "CONFIDENTIAL" | "RESTRICTED";
export type DataGovernanceAdapterMappingStatus =
  | "MAPPED_METADATA_ONLY"
  | "PARTIAL_METADATA_ONLY"
  | "DEFERRED"
  | "NOT_WORKSPACE_SCOPED";

export type DataGovernanceSourceRelation = {
  relation_name: string;
  role: "ROOT" | "SUPPORT";
  record_key: string[];
  scope_rule: string;
  projection_fields: string[];
  evidence: string[];
};

export type DataGovernanceAdapterMapping = {
  registry_version: string;
  mapping_status: DataGovernanceAdapterMappingStatus;
  binding_status: "MATCH" | "MISMATCH" | "UNREGISTERED" | "NOT_APPLICABLE";
  activation_enabled: false;
  scope_mode: string;
  scope_summary: string;
  source_relations: DataGovernanceSourceRelation[];
  excluded_relations: { relation_name: string; reason: string }[];
  safety_notes: string[];
};

export type DataGovernanceRetentionStartEvent = "RECORD_CREATED" | "RECORD_FINALIZED" | "RELATIONSHIP_CLOSED" | "CASE_CLOSED" | "RECEIVED";

export type DataGovernanceRecordType = {
  record_type_code: string;
  record_type_label: string;
  description: string;
  product_domain: string;
  source_adapter_key: string;
  source_entity_kind: string;
  scope_kind: "WORKSPACE" | "ACCOUNT_SECURITY" | "PLATFORM";
  workspace_assignable: boolean;
  default_classification: DataGovernanceClassificationLevel;
  default_sensitivity: "INTERNAL" | "CONFIDENTIAL" | "RESTRICTED";
  integrity_requirement: "STANDARD" | "HASH_VERIFIED" | "IMMUTABLE_REFERENCE";
  supported_actions: string[];
  adapter_contract_version: string;
  is_active: boolean;
  effective_from: string;
  effective_until: string | null;
  is_currently_effective: boolean;
  workspace_governance_eligible_now: boolean;
  classification_status:
    | "NOT_WORKSPACE_SCOPED"
    | "NOT_CURRENTLY_ELIGIBLE"
    | "ASSIGNED_OUTSIDE_EFFECTIVE_WINDOW"
    | "CLASSIFIED"
    | "UNCLASSIFIED";
  retention_start_event_options: Array<{
    value: DataGovernanceRetentionStartEvent;
    label: string;
    description: string;
  }>;
  adapter_mapping: DataGovernanceAdapterMapping;
};


export type DataGovernanceSourceRecord = {
  record_type_code: string;
  source_relation: string;
  source_record_key: string;
  record_metadata: Record<string, string | number | boolean | null>;
};

export type DataGovernanceSourceAcquisitionPage = {
  schema_version: "1.0";
  workspace_id: number;
  record_type_code: string;
  source_acquisition_status:
    | "ROOT_METADATA_ACQUIRED"
    | "DEFERRED"
    | "NOT_ELIGIBLE"
    | "MAPPING_UNRESOLVED";
  reader_mode: "READ_ONLY_METADATA_ONLY";
  activation_enabled: false;
  automatic_disposition_enabled: false;
  archival_execution_enabled: false;
  source_relations_acquired?: string[];
  supporting_relations?: Array<{
    source_relation: string;
    status: "READER_AVAILABLE_NOT_QUERIED" | "NOT_ACQUIRED_PARENT_SCOPE_READER_PENDING";
    scope_rule: string;
  }>;
  deferred_reason?: string;
  records: DataGovernanceSourceRecord[];
  page: {
    offset: number;
    page_size: number;
    has_more: boolean;
    next_offset: number | null;
  };
  record_path: {
    schema_version: string;
    workspace_id: number;
    record_type_code: string;
    catalogue_status: string;
    classification_status: string;
    classification_level: string | null;
    sensitivity_level: string | null;
    assignment_version: number | null;
    source_mapping_status: string;
    source_mapping_binding_status: string;
    record_path_status: string;
    activation_enabled: false;
    catalogue_default_used: false;
  };
};

export type DataGovernanceSourceSupportRecord = DataGovernanceSourceRecord & {
  parent_record_key: string | null;
};

export type DataGovernanceSourceSupportPage = {
  schema_version: "1.0";
  workspace_id: number;
  record_type_code: string;
  source_relation: string;
  source_relation_scope_mode?: string;
  source_acquisition_status:
    | "SUPPORT_METADATA_ACQUIRED"
    | "SUPPORT_READER_UNAVAILABLE"
    | "DEFERRED"
    | "NOT_ELIGIBLE"
    | "MAPPING_UNRESOLVED";
  reader_mode: "READ_ONLY_METADATA_ONLY";
  activation_enabled: false;
  automatic_disposition_enabled: false;
  archival_execution_enabled: false;
  deferred_reason?: string;
  records: DataGovernanceSourceSupportRecord[];
  page: {
    offset: number;
    page_size: number;
    has_more: boolean;
    next_offset: number | null;
  };
  record_path: DataGovernanceSourceAcquisitionPage["record_path"];
};

export type DataGovernanceClassification = {
  record_type_code: string;
  classification_level: DataGovernanceClassificationLevel;
  sensitivity_level: DataGovernanceSensitivityLevel;
  rationale: string;
  legal_basis_reference: string | null;
  assignment_version: number;
  created_by_user_id: number;
  updated_by_user_id: number;
  created_at: string;
  updated_at: string;
};

export type DataGovernanceRetentionPolicyVersion = {
  policy_version_id: string;
  version_number: number;
  policy_name: string;
  policy_description: string | null;
  retention_mode: "FIXED_PERIOD" | "INDEFINITE" | "REVIEW_REQUIRED";
  retention_period_days: number | null;
  retention_start_event: string;
  basis_type: string;
  basis_reference: string;
  basis_description: string | null;
  status: "DRAFT";
  lifecycle_status?: "DRAFT" | "SUBMITTED_PENDING_DECISION" | "APPROVED_NOT_ACTIVE" | "REJECTED" | "CHANGES_REQUESTED" | "ACTIVE" | "SUPERSEDED";
  effective_from: string | null;
  change_reason: string;
  created_by_user_id: number;
  created_at: string;
  submission_id?: string | null;
  submitted_by_user_id?: number | null;
  submission_sha256?: string | null;
  submitted_at?: string | null;
  decision_id?: string | null;
  decision_code?: "APPROVED" | "REJECTED" | "CHANGES_REQUESTED" | null;
  decision_reason?: string | null;
  decided_by_user_id?: number | null;
  decided_at?: string | null;
  activation_event_id?: string | null;
  activated_at?: string | null;
  is_currently_active?: boolean;
};

export type DataGovernanceRetentionPolicy = {
  policy_id: string;
  policy_key: string;
  record_type_code: string;
  version_number: number | null;
  policy_name: string | null;
  policy_description: string | null;
  retention_mode: "FIXED_PERIOD" | "INDEFINITE" | "REVIEW_REQUIRED" | null;
  retention_period_days: number | null;
  retention_start_event: string | null;
  effective_from: string | null;
  basis_type: string | null;
  basis_reference: string | null;
  basis_description: string | null;
  status: "DRAFT" | null;
  lifecycle_status?: "DRAFT" | "SUBMITTED_PENDING_DECISION" | "APPROVED_NOT_ACTIVE" | "REJECTED" | "CHANGES_REQUESTED" | "ACTIVE" | "SUPERSEDED" | null;
  policy_version_id?: string | null;
  submission_id?: string | null;
  submitted_by_user_id?: number | null;
  submitted_at?: string | null;
  decision_id?: string | null;
  decision_code?: "APPROVED" | "REJECTED" | "CHANGES_REQUESTED" | null;
  decision_reason?: string | null;
  decided_by_user_id?: number | null;
  decided_at?: string | null;
  active_policy_version_id?: string | null;
  active_version_number?: number | null;
  active_since?: string | null;
  created_by_user_id: number | null;
  created_at: string;
  /** Full append-only history, newest version first. */
  versions?: DataGovernanceRetentionPolicyVersion[];
};

export type DataGovernanceRetentionPolicyMutationResult = DataGovernanceRetentionPolicyVersion & {
  workspace_id: number;
  policy_id: string;
  policy_key: string;
  record_type_code: string;
};

export type DataGovernanceClassificationCoverage = {
  eligible_families: number;
  classified_families: number;
  unclassified_families: number;
  coverage_percentage: number;
  is_complete: boolean;
  stored_assignments: number;
  assignments_outside_effective_window: number;
  assignments_without_active_catalogue_entry: number;
  unclassified_record_type_codes: string[];
  by_product_domain: Array<{
    product_domain: string;
    eligible_families: number;
    classified_families: number;
    unclassified_families: number;
    coverage_percentage: number;
  }>;
};

export type DataGovernanceOverview = {
  contract_version: "1.0";
  adapter_registry_version: "1.0";
  workspace_id: number;
  catalogue: DataGovernanceRecordType[];
  classifications: DataGovernanceClassification[];
  classification_coverage: DataGovernanceClassificationCoverage;
  retention_policies: DataGovernanceRetentionPolicy[];
  permissions: {
    read: boolean;
    manage_classifications: boolean;
    manage_retention: boolean;
    manage_archival: boolean;
    request_disposition: boolean;
    decide_disposition: boolean;
    execute_disposition: boolean;
  };
  controls: {
    record_level_retention_evaluation: "MANUAL_BOUNDED_EVALUATION_AVAILABLE";
    automatic_disposition: false;
    archival_execution: "EXPLICIT_VERIFIED_RECORD_ARCHIVAL_AVAILABLE";
    preservation_hold_management: "GOVERNED_HOLD_SUBMISSION_APPROVAL_ACTIVATION_AND_RELEASE_AVAILABLE";
    controlled_disposition: "REQUEST_AND_INDEPENDENT_DECISION_AVAILABLE_EXECUTION_DISABLED";
    source_disposition_executor: "NO_COMPILED_SOURCE_ADAPTER_REGISTERED";
    policy_creation_effect: "DRAFT_ONLY_NO_RECORDS_ARE_DELETED_OR_ARCHIVED";
    retention_policy_governance: "SUBMISSION_INDEPENDENT_DECISION_AND_MANUAL_ACTIVATION";
  };
};

export type DataGovernanceClassificationUpdate = {
  expected_version: number;
  classification_level: DataGovernanceClassificationLevel;
  sensitivity_level: DataGovernanceSensitivityLevel;
  rationale: string;
  legal_basis_reference?: string | null;
  change_reason: string;
};

export type RetentionPolicyDefinition = {
  policy_name: string;
  policy_description?: string | null;
  retention_mode: "FIXED_PERIOD" | "INDEFINITE" | "REVIEW_REQUIRED";
  retention_period_days?: number | null;
  retention_start_event: DataGovernanceRetentionStartEvent;
  basis_type: "LAW" | "REGULATION" | "CONTRACT" | "INSTITUTIONAL_POLICY" | "OPERATIONAL";
  basis_reference: string;
  basis_description?: string | null;
  effective_from?: string | null;
  change_reason: string;
};

export type RetentionPolicyCreate = RetentionPolicyDefinition & {
  policy_key: string;
  record_type_code: string;
};

export type RetentionPolicyVersionCreate = RetentionPolicyDefinition & {
  expected_latest_version: number;
};

export type RetentionPolicySubmissionCreate = {
  expected_latest_version: number;
  submission_reason: string;
};

export type RetentionPolicyDecisionCreate = {
  decision_code: "APPROVED" | "REJECTED" | "CHANGES_REQUESTED";
  decision_reason: string;
};

export type RetentionPolicyActivationCreate = {
  policy_version_id: string;
  activation_reason: string;
};

export function getDataGovernanceOverview(workspaceId: number): Promise<DataGovernanceOverview> {
  return apiFetch<DataGovernanceOverview>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/overview`,
    { cache: "no-store" },
  );
}


export function getDataGovernanceSourceRecordPage(
  workspaceId: number,
  recordTypeCode: string,
  pageSize = 50,
  offset = 0,
): Promise<DataGovernanceSourceAcquisitionPage> {
  const params = new URLSearchParams({ page_size: String(pageSize), offset: String(offset) });
  return apiFetch<DataGovernanceSourceAcquisitionPage>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/source-acquisition/${encodeURIComponent(recordTypeCode)}?${params.toString()}`,
    { cache: "no-store" },
  );
}

export function getDataGovernanceSourceSupportRecordPage(
  workspaceId: number,
  recordTypeCode: string,
  sourceRelation: string,
  pageSize = 50,
  offset = 0,
): Promise<DataGovernanceSourceSupportPage> {
  const params = new URLSearchParams({ page_size: String(pageSize), offset: String(offset) });
  return apiFetch<DataGovernanceSourceSupportPage>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/source-acquisition/${encodeURIComponent(recordTypeCode)}/relations/${encodeURIComponent(sourceRelation)}?${params.toString()}`,
    { cache: "no-store" },
  );
}

export function updateDataGovernanceClassification(
  workspaceId: number,
  recordTypeCode: string,
  payload: DataGovernanceClassificationUpdate,
): Promise<{ workspace_id: number } & DataGovernanceClassification> {
  return apiFetch<{ workspace_id: number } & DataGovernanceClassification>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/classifications/${encodeURIComponent(recordTypeCode)}`,
    { method: "PUT", body: JSON.stringify(payload) },
  );
}

export function createDataGovernanceRetentionPolicy(
  workspaceId: number,
  payload: RetentionPolicyCreate,
): Promise<DataGovernanceRetentionPolicyMutationResult> {
  return apiFetch<DataGovernanceRetentionPolicyMutationResult>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/retention-policies`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function createDataGovernanceRetentionPolicyVersion(
  workspaceId: number,
  policyId: string,
  payload: RetentionPolicyVersionCreate,
): Promise<DataGovernanceRetentionPolicyMutationResult> {
  return apiFetch<DataGovernanceRetentionPolicyMutationResult>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/retention-policies/${encodeURIComponent(policyId)}/versions`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}


export function submitDataGovernanceRetentionPolicyVersion(
  workspaceId: number,
  policyId: string,
  policyVersionId: string,
  payload: RetentionPolicySubmissionCreate,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/retention-policies/${encodeURIComponent(policyId)}/versions/${encodeURIComponent(policyVersionId)}/submit`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function decideDataGovernanceRetentionSubmission(
  workspaceId: number,
  submissionId: string,
  payload: RetentionPolicyDecisionCreate,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/retention-submissions/${encodeURIComponent(submissionId)}/decision`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function activateDataGovernanceRetentionPolicyVersion(
  workspaceId: number,
  policyId: string,
  payload: RetentionPolicyActivationCreate,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/retention-policies/${encodeURIComponent(policyId)}/activate`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}


export type DataGovernanceRetentionEvaluation = {
  record_type_code: string;
  source_relation: string;
  source_record_key: string;
  evaluation_id: string;
  policy_id?: string;
  policy_version_id?: string;
  version_number?: number;
  retention_mode: "FIXED_PERIOD" | "INDEFINITE" | "REVIEW_REQUIRED";
  retention_period_days: number | null;
  retention_start_event: DataGovernanceRetentionStartEvent;
  record_status:
    | "RETENTION_ACTIVE"
    | "EXPIRY_REACHED"
    | "RETAINED_INDEFINITE"
    | "REVIEW_REQUIRED"
    | "AWAITING_START_EVENT"
    | "INVALID_SOURCE_EVENT";
  retention_start_at: string | null;
  expires_at: string | null;
  evaluated_at: string | null;
  source_event_reference?: string | null;
  source_event_hash?: string | null;
  reason_code?: string;
  reason_detail?: string;
  evaluation_sha256?: string;
};

export type DataGovernanceRetentionEvaluationPage = {
  schema_version: "1.0";
  workspace_id: number;
  items: DataGovernanceRetentionEvaluation[];
  pagination: {
    offset: number;
    page_size: number;
    total_items: number;
    has_more: boolean;
    next_offset: number | null;
  };
  automatic_disposition_enabled: false;
  archival_execution_enabled: false;
  preservation_hold_management_enabled: false;
};

export type DataGovernanceRetentionEvaluationRun = {
  schema_version: "1.0";
  workspace_id: number;
  record_type_code: string;
  policy_id: string;
  policy_version_id: string;
  policy_version_number: number;
  retention_mode: "FIXED_PERIOD" | "INDEFINITE" | "REVIEW_REQUIRED";
  retention_start_event: DataGovernanceRetentionStartEvent;
  source_acquisition_status: string;
  records_evaluated: number;
  status_counts: Record<string, number>;
  records: DataGovernanceRetentionEvaluation[];
  page: {
    offset: number;
    page_size: number;
    has_more: boolean;
    next_offset: number | null;
  };
  automatic_disposition_enabled: false;
  archival_execution_enabled: false;
  preservation_hold_management_enabled: false;
};

export function getDataGovernanceRetentionEvaluations(
  workspaceId: number,
  recordTypeCode: string,
  pageSize = 50,
  offset = 0,
): Promise<DataGovernanceRetentionEvaluationPage> {
  const params = new URLSearchParams({
    record_type_code: recordTypeCode,
    page_size: String(pageSize),
    offset: String(offset),
  });
  return apiFetch<DataGovernanceRetentionEvaluationPage>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/retention-evaluations?${params.toString()}`,
    { cache: "no-store" },
  );
}

export function evaluateDataGovernanceRetentionRecords(
  workspaceId: number,
  recordTypeCode: string,
  pageSize = 50,
  offset = 0,
): Promise<DataGovernanceRetentionEvaluationRun> {
  return apiFetch<DataGovernanceRetentionEvaluationRun>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/retention-evaluations/${encodeURIComponent(recordTypeCode)}/evaluate`,
    {
      method: "POST",
      body: JSON.stringify({ page_size: pageSize, offset }),
    },
  );
}


export type DataGovernanceRetentionEvaluationHistoryPage = {
  schema_version: "1.0";
  workspace_id: number;
  items: Array<DataGovernanceRetentionEvaluation & {
    activation_event_id: string;
    source_event_reference: string | null;
    source_event_hash: string | null;
    source_fingerprint: string;
    evaluation_sha256: string;
    reason_code: string;
    engine_version: string;
    evaluated_by_user_id: number;
  }>;
  pagination: DataGovernanceRetentionEvaluationPage["pagination"];
  history_mode: "IMMUTABLE_APPEND_ONLY";
  automatic_disposition_enabled: false;
  archival_execution_enabled: false;
};

export function getDataGovernanceRetentionEvaluationHistory(
  workspaceId: number,
  recordTypeCode: string,
  pageSize = 50,
  offset = 0,
): Promise<DataGovernanceRetentionEvaluationHistoryPage> {
  const params = new URLSearchParams({
    record_type_code: recordTypeCode,
    page_size: String(pageSize),
    offset: String(offset),
  });
  return apiFetch<DataGovernanceRetentionEvaluationHistoryPage>(
    `/workspaces/${workspaceId}/settings/v2/data-governance/retention-evaluation-history?${params.toString()}`,
    { cache: "no-store" },
  );
}


export type DataGovernanceLegalHold = {
  hold_id: string; workspace_id: number; hold_reference: string; title: string;
  scope_kind: "WORKSPACE" | "RECORD_FAMILY" | "EXACT_RECORD";
  record_type_code: string | null; source_relation: string | null; source_record_key: string | null;
  legal_basis_type: "LAW" | "REGULATION" | "COURT_ORDER" | "CONTRACT" | "INSTITUTIONAL_POLICY" | "OTHER";
  legal_basis_reference: string; legal_basis_description: string | null; rationale: string;
  status: "DRAFT" | "PENDING_APPROVAL" | "APPROVED" | "ACTIVE" | "RELEASE_PENDING" | "RELEASED" | "REJECTED";
  created_by_user_id: number; submitted_by_user_id: number | null; approved_by_user_id: number | null;
  activated_by_user_id: number | null; release_requested_by_user_id: number | null; released_by_user_id: number | null;
  version: number; created_at: string; events?: Array<Record<string, unknown>>; acknowledgements?: Array<Record<string, unknown>>;
};
export type DataGovernanceLegalHoldCreate = {
  hold_reference: string; title: string; scope_kind: DataGovernanceLegalHold["scope_kind"];
  record_type_code?: string | null; source_relation?: string | null; source_record_key?: string | null;
  legal_basis_type: DataGovernanceLegalHold["legal_basis_type"]; legal_basis_reference: string;
  legal_basis_description?: string | null; rationale: string;
};
export function getDataGovernanceLegalHolds(workspaceId: number, status?: string): Promise<{
  workspace_id: number; items: DataGovernanceLegalHold[];
  pagination: DataGovernanceRetentionEvaluationPage["pagination"];
}> {
  const params = new URLSearchParams({ page_size: "50", offset: "0" });
  if (status) params.set("status", status);
  return apiFetch<{ workspace_id: number; items: DataGovernanceLegalHold[]; pagination: DataGovernanceRetentionEvaluationPage["pagination"] }>("/workspaces/" + workspaceId + "/settings/v2/data-governance/legal-holds?" + params.toString(), { cache: "no-store" });
}
export function createDataGovernanceLegalHold(workspaceId: number, payload: DataGovernanceLegalHoldCreate): Promise<DataGovernanceLegalHold> {
  return apiFetch<DataGovernanceLegalHold>("/workspaces/" + workspaceId + "/settings/v2/data-governance/legal-holds", { method: "POST", body: JSON.stringify(payload) });
}
export function getDataGovernanceLegalHold(workspaceId: number, holdId: string): Promise<DataGovernanceLegalHold> {
  return apiFetch<DataGovernanceLegalHold>("/workspaces/" + workspaceId + "/settings/v2/data-governance/legal-holds/" + encodeURIComponent(holdId), { cache: "no-store" });
}
export function transitionDataGovernanceLegalHold(
  workspaceId: number, holdId: string,
  action: "submit" | "approve" | "activate" | "request-release" | "release", reason: string,
): Promise<DataGovernanceLegalHold> {
  return apiFetch<DataGovernanceLegalHold>("/workspaces/" + workspaceId + "/settings/v2/data-governance/legal-holds/" + encodeURIComponent(holdId) + "/" + action, {
    method: "POST", body: JSON.stringify({ reason }),
  });
}
export function acknowledgeDataGovernanceLegalHold(
  workspaceId: number, holdId: string, acknowledgementRole: "CUSTODIAN" | "RECORD_OWNER", acknowledgementText: string,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>("/workspaces/" + workspaceId + "/settings/v2/data-governance/legal-holds/" + encodeURIComponent(holdId) + "/acknowledgements", {
    method: "POST", body: JSON.stringify({ acknowledgement_role: acknowledgementRole, acknowledgement_text: acknowledgementText }),
  });
}


export type DataGovernancePage = {
  offset: number;
  page_size: number;
  total_items: number;
  has_more: boolean;
  next_offset: number | null;
};

export type DataGovernanceAuditEvent = {
  event_id: string;
  event_type: string;
  sequence_number: number;
  actor_user_id: number;
  event_payload?: Record<string, unknown>;
  previous_event_sha256: string | null;
  event_sha256: string;
  created_at: string;
};

export type DataGovernanceArchive = {
  archive_id: string;
  workspace_id: number;
  record_type_code: string;
  source_relation: string;
  source_record_key_sha256: string;
  evaluation_id: string;
  evaluation_sha256: string;
  source_artifact_id: string;
  source_artifact_version: number;
  source_content_sha256: string;
  archive_status: "PREPARING" | "ARCHIVED_UNVERIFIED" | "VERIFIED" | "RECONCILIATION_REQUIRED";
  archive_manifest_artifact_id: string | null;
  archive_manifest_artifact_version: number | null;
  archive_manifest_sha256: string | null;
  inventory_consistency: "STABLE" | "CHANGED" | "UNKNOWN" | string;
  verified_at: string | null;
  created_at: string;
  updated_at: string;
  version: number;
  events?: DataGovernanceAuditEvent[];
  disposition_enabled?: false;
};

export type DataGovernanceDisposition = {
  disposition_id: string;
  workspace_id: number;
  archive_id: string;
  record_type_code: string;
  source_relation: string;
  source_record_key_sha256: string;
  evaluation_id: string;
  evaluation_sha256: string;
  archive_manifest_artifact_id: string | null;
  archive_manifest_artifact_version: number | null;
  archive_manifest_sha256: string | null;
  adapter_key: string | null;
  adapter_version: string | null;
  adapter_contract_sha256: string | null;
  status: "PENDING_APPROVAL" | "APPROVED" | "REJECTED" | "EXECUTION_BLOCKED" | "REVALIDATION_REQUIRED" | "EXECUTED" | "CANCELLED";
  requested_by_user_id: number;
  decided_by_user_id: number | null;
  decision_value: "APPROVE" | "REJECT" | null;
  decided_at: string | null;
  approval_expires_at: string | null;
  executed_by_user_id: number | null;
  execution_receipt_sha256: string | null;
  affected_rows: number | null;
  executed_at: string | null;
  created_at: string;
  updated_at: string;
  version: number;
  events?: DataGovernanceAuditEvent[];
  execution_enabled?: false;
};

export type DataGovernanceDispositionEligibility = {
  workspace_id: number;
  archive_id: string;
  eligible_for_review: boolean;
  approval_available: boolean;
  execution_available: false;
  adapter_available: boolean;
  blockers: string[];
  active_legal_holds: Array<Record<string, unknown>>;
  retention_expires_at: string | null;
  archive_status: string;
  inventory_consistency: string;
  disposition_enabled: false;
};

export type DataGovernanceDispositionRequestCreate = {
  archive_id: string;
  idempotency_key: string;
  request_reason: string;
  legal_basis_type: "LAW" | "REGULATION" | "COURT_ORDER" | "CONTRACT" | "INSTITUTIONAL_POLICY" | "OTHER";
  legal_basis_reference: string;
};

export function getDataGovernanceArchives(
  workspaceId: number,
  archiveStatus?: string,
  recordTypeCode?: string,
  pageSize = 50,
  offset = 0,
): Promise<{ workspace_id: number; items: DataGovernanceArchive[]; pagination: DataGovernancePage; disposition_enabled: false }> {
  const params = new URLSearchParams({ page_size: String(pageSize), offset: String(offset) });
  if (archiveStatus) params.set("archive_status", archiveStatus);
  if (recordTypeCode) params.set("record_type_code", recordTypeCode);
  return apiFetch<{ workspace_id: number; items: DataGovernanceArchive[]; pagination: DataGovernancePage; disposition_enabled: false }>(
    "/workspaces/" + workspaceId + "/settings/v2/data-governance/archives?" + params.toString(),
    { cache: "no-store" },
  );
}

export function getDataGovernanceArchive(workspaceId: number, archiveId: string): Promise<DataGovernanceArchive> {
  return apiFetch<DataGovernanceArchive>(
    "/workspaces/" + workspaceId + "/settings/v2/data-governance/archives/" + encodeURIComponent(archiveId),
    { cache: "no-store" },
  );
}

export function getDataGovernanceDispositionEligibility(
  workspaceId: number,
  archiveId: string,
): Promise<DataGovernanceDispositionEligibility> {
  return apiFetch<DataGovernanceDispositionEligibility>(
    "/workspaces/" + workspaceId + "/settings/v2/data-governance/dispositions/eligibility/" + encodeURIComponent(archiveId),
    { cache: "no-store" },
  );
}

export function getDataGovernanceDispositions(
  workspaceId: number,
  status?: string,
  pageSize = 50,
  offset = 0,
): Promise<{ workspace_id: number; items: DataGovernanceDisposition[]; pagination: DataGovernancePage; execution_enabled: false }> {
  const params = new URLSearchParams({ page_size: String(pageSize), offset: String(offset) });
  if (status) params.set("status", status);
  return apiFetch<{ workspace_id: number; items: DataGovernanceDisposition[]; pagination: DataGovernancePage; execution_enabled: false }>(
    "/workspaces/" + workspaceId + "/settings/v2/data-governance/dispositions?" + params.toString(),
    { cache: "no-store" },
  );
}

export function getDataGovernanceDisposition(
  workspaceId: number,
  dispositionId: string,
): Promise<DataGovernanceDisposition> {
  return apiFetch<DataGovernanceDisposition>(
    "/workspaces/" + workspaceId + "/settings/v2/data-governance/dispositions/" + encodeURIComponent(dispositionId),
    { cache: "no-store" },
  );
}

export function createDataGovernanceDispositionRequest(
  workspaceId: number,
  payload: DataGovernanceDispositionRequestCreate,
): Promise<DataGovernanceDisposition> {
  return apiFetch<DataGovernanceDisposition>(
    "/workspaces/" + workspaceId + "/settings/v2/data-governance/dispositions",
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function decideDataGovernanceDisposition(
  workspaceId: number,
  dispositionId: string,
  decision: "APPROVE" | "REJECT",
  reason: string,
): Promise<DataGovernanceDisposition> {
  return apiFetch<DataGovernanceDisposition>(
    "/workspaces/" + workspaceId + "/settings/v2/data-governance/dispositions/" + encodeURIComponent(dispositionId) + "/decision",
    { method: "POST", body: JSON.stringify({ decision, reason }) },
  );
}
