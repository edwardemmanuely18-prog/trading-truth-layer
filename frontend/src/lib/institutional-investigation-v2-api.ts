/**
 * Canonical IIS V2 browser integration.
 *
 * All IIS API calls are routed through the existing apiFetch transport so the
 * application's same-origin session, CSRF and error handling remain intact.
 * Case reads always carry X-IIS-Access-Purpose. Intake operations retain their
 * own authenticated workspace-capability contract; accepting an intake is the
 * only operation here that creates a case, and that happens only at triage.
 */
import { apiFetch } from "./api";
import { isIISAccessPurposeHeaderByteSafe, normalizeIISAccessPurposeHeaderValue } from "./iis-text-integrity";

export type IISRecordPayload = Record<string, unknown>;
export type IISFindingRecord = Record<string, unknown>;
export type IISConclusionRecord = Record<string, unknown>;
export type IISReviewResult = Record<string, unknown>;
export type IISDecisionResult = Record<string, unknown>;
export type IISReviewHistory = Record<string, unknown>;
export type IISIntakeRecord = Record<string, unknown>;
export type IISReferralRecord = Record<string, unknown>;
export type IISCaseRecord = Record<string, unknown> & {
  investigation_id: string;
  status?: string;
  title?: string;
  summary?: string;
  case_type?: string;
  materiality?: string;
  case_classification?: string;
  detected_at?: string;
  claim_id?: number | null;
  version_number?: number | null;
  composite_snapshot_id?: string | null;
  subject_reference_json?: Record<string, unknown>;
  authority_status?: string;
  current_mandate_version?: number | null;
  current_scope_version?: number | null;
  current_workplan_version?: number | null;
  initiated_by_user_id?: number | string | null;
};

export interface IISCaseApiContext {
  workspaceId: number;
  investigationId: string;
  accessPurpose: string;
}

export type IISRegistrySourceCategory = "ALL" | "BROKER_ACCOUNTS" | "BROKER_REPORTS" | "IEC";

export interface IISRegistrySourceOption {
  parent_ref: string;
  label: string;
  source_category: Exclude<IISRegistrySourceCategory, "ALL">;
  provider_name?: string | null;
  record_count?: number | null;
  latest_registered_at?: string | null;
}

export interface IISRegistryCandidate extends IISRecordPayload {
  canonical_evidence_id: string;
  evidence_type: string;
  evidence_version: number;
  lifecycle: string;
  source_category?: string;
  source_label?: string;
  title?: string | null;
  summary?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  record_count?: number | null;
  relevance_state?: "STRONG_MATCH" | "POTENTIAL_MATCH" | "INSUFFICIENT_METADATA" | "NOT_EVALUATED";
  relevance_reasons?: string[];
  relevance_assessment?: {
    methodology_version: string;
    state: "STRONG_MATCH" | "POTENTIAL_MATCH" | "INSUFFICIENT_METADATA" | "NOT_MATCH";
    explanation: string;
    is_probability: false;
    dimensions: Array<{
      key: string;
      label: string;
      status: "MATCH" | "PARTIAL" | "MISMATCH" | "UNKNOWN" | "NOT_SPECIFIED";
      summary: string;
      matched_items?: string[];
      missing_items?: string[];
    }>;
    limitations?: string[];
  } | null;
  can_select?: boolean;
}

export interface IISIECAcquisitionRegisterPage {
  investigation_id: string;
  records: IISRecordPayload[];
  pagination: {
    page: number;
    page_size: 10 | 25 | 50;
    total_records: number;
    total_pages: number;
    has_previous: boolean;
    has_next: boolean;
  };
}

export interface IISRegistrySearchResponse {
  investigation_id: string;
  records: IISRegistryCandidate[];
  pagination: {
    offset?: number | null;
    limit: number;
    total_records: number | null;
    has_more: boolean;
    has_next: boolean;
    has_previous: boolean;
    next_cursor?: string | null;
    previous_cursor?: string | null;
    scanned_rows?: number;
  };
  search_status: "SUCCESS" | "NO_MATCHES";
  exact_id_status?: "FOUND" | "FOUND_BUT_NOT_ELIGIBLE" | "FOUND_BUT_FILTERED" | "NOT_FOUND_IN_WORKSPACE" | null;
  exact_id_message?: string | null;
  source_category: IISRegistrySourceCategory;
}

export interface IISRegistryRecordInspection {
  canonical_evidence_id: string;
  workspace_id: number;
  evidence_type: string;
  evidence_hash: string;
  evidence_version: number;
  lifecycle: string;
  registered_at?: string | null;
  provider?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  canonical_payload?: Record<string, unknown> | null;
  provenance_payload?: Record<string, unknown> | null;
  evidence_payload_size?: number | null;
}

export interface IISListCasesOptions {
  status?: string;
  claimId?: number;
  limit?: number;
}

export interface IISReferralCreatePayload extends IISRecordPayload {
  producer_domain: string;
  event_type: string;
  reason: string;
  idempotency_key: string;
  subject_reference: { type: string; id: string; [key: string]: unknown };
  source_event_id?: string | null;
  claim_id?: number | null;
  claim_version?: number | null;
  composite_snapshot_id?: string | null;
  canonical_references?: IISRecordPayload[];
  limitations?: string[];
  scope?: IISRecordPayload;
  producer_context?: IISRecordPayload;
  correlation_id?: string | null;
  source_occurred_at?: string | null;
  source_detected_at?: string | null;
  source_published_at?: string | null;
}

export interface IISIntakeCreatePayload extends IISRecordPayload {
  intake_source?: "INTERNAL_USER" | "DOMAIN_REFERRAL";
  referral_id?: string | null;
  case_type: string;
  title: string;
  summary: string;
  purpose: string;
  classification?: "INTERNAL" | "CONFIDENTIAL" | "RESTRICTED";
  subject_reference: { type: string; id?: string; reported_label?: string; [key: string]: unknown };
  iec_source_context?: {
    institutional_profile_id: string;
    parent_system_connection_ids: string[];
  };
  scope?: IISRecordPayload;
  claim_id?: number | null;
  claim_version?: number | null;
  composite_snapshot_id?: string | null;
  initial_questions?: string[];
  evidence_limitations?: string[];
  idempotency_key: string;
  correlation_id?: string | null;
}

export interface IISTriagePayload extends IISRecordPayload {
  disposition: "ACCEPTED_FOR_AUTHORITY" | "DECLINED" | "DEFERRED";
  preliminary_materiality: "MATERIAL" | "NON_MATERIAL" | "UNKNOWN" | "NOT_ASSESSED";
  rationale: string;
}

function validateWorkspaceId(workspaceId: number): void {
  if (!Number.isInteger(workspaceId) || workspaceId < 1) {
    throw new Error("workspaceId must be a positive integer.");
  }
}

function validateAccessPurpose(accessPurpose: string): string {
  const value = normalizeIISAccessPurposeHeaderValue(accessPurpose);
  if (value.length < 8) {
    throw new Error("Provide an IIS case-access purpose of at least 8 characters.");
  }
  if (value.length > 2_000) {
    throw new Error("IIS case-access purpose must not exceed 2,000 characters after whitespace normalization.");
  }
  if (!isIISAccessPurposeHeaderByteSafe(value)) {
    throw new Error("IIS case-access purpose contains characters that cannot be represented safely in the required HTTP header. Replace unsupported characters and apply the purpose again.");
  }
  return value;
}

function workspacePath(workspaceId: number): string {
  validateWorkspaceId(workspaceId);
  return `/workspaces/${workspaceId}/investigations/v2`;
}

export function normalizeCasePathId(value: string): string {
  const raw = String(value || "").trim();
  if (!raw) throw new Error("investigationId is required.");

  let normalized: string;
  try {
    // Next.js dynamic route parameters can retain one encoded path layer.
    // Decode that layer before the API helper performs its single encoding.
    normalized = decodeURIComponent(raw);
  } catch {
    throw new Error("investigationId contains malformed URL encoding.");
  }

  // Opaque IIS IDs must be one path segment. A residual percent sign means
  // the input is double-encoded or contains an unsupported literal escape.
  if (
    !normalized ||
    normalized.trim() !== normalized ||
    normalized.includes("%") ||
    normalized === "." ||
    normalized === ".." ||
    /[\/\\\u0000-\u001F\u007F]/.test(normalized)
  ) {
    throw new Error("investigationId contains invalid or multiply encoded path characters.");
  }

  return normalized;
}

function casePath(context: IISCaseApiContext): string {
  const base = workspacePath(context.workspaceId);
  const investigationId = normalizeCasePathId(context.investigationId);
  validateAccessPurpose(context.accessPurpose);
  return `${base}/cases/${encodeURIComponent(investigationId)}`;
}

function caseRequestOptions(
  context: IISCaseApiContext,
  method = "GET",
  payload?: IISRecordPayload,
): RequestInit {
  const options: RequestInit = {
    method,
    headers: { "X-IIS-Access-Purpose": validateAccessPurpose(context.accessPurpose) },
    cache: "no-store",
  };
  if (payload !== undefined) options.body = JSON.stringify(payload);
  return options;
}

function caseOperation<T = IISRecordPayload>(
  context: IISCaseApiContext,
  relativePath: string,
  method = "GET",
  payload?: IISRecordPayload,
): Promise<T> {
  return apiFetch<T>(`${casePath(context)}${relativePath}`, caseRequestOptions(context, method, payload));
}

function workspaceRequestOptions(
  method = "GET",
  payload?: IISRecordPayload,
  extraHeaders?: Record<string, string>,
): RequestInit {
  const options: RequestInit = {
    method,
    headers: { ...(extraHeaders || {}) },
    cache: "no-store",
  };
  if (payload !== undefined) options.body = JSON.stringify(payload);
  return options;
}

function versionedPath(recordPath: string, version: number): string {
  if (!Number.isInteger(version) || version < 1) {
    throw new Error("Record version must be a positive integer.");
  }
  return `${recordPath}/versions/${version}`;
}

function appendQuery(
  path: string,
  values: Record<string, string | number | undefined>,
): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  // Serialize once; URLSearchParams.size is not used for compatibility.
  const serialized = query.toString();
  return serialized ? `${path}?${serialized}` : path;
}

function validateLimit(limit: number, label: string): void {
  if (!Number.isInteger(limit) || limit < 1 || limit > 200) {
    throw new Error(`${label} must be between 1 and 200.`);
  }
}

function validateOpaqueId(value: string, label: string): string {
  const normalized = String(value || "").trim();
  if (!normalized) throw new Error(`${label} is required.`);
  return normalized;
}

function validateIdempotencyKey(value: string): string {
  const normalized = validateOpaqueId(value, "Idempotency key");
  if (normalized.length < 8 || normalized.length > 256) {
    throw new Error("Idempotency key must contain between 8 and 256 characters.");
  }
  return normalized;
}

function validateRecordVersion(version: number): void {
  if (!Number.isInteger(version) || version < 1) {
    throw new Error("Record version must be a positive integer.");
  }
}

export const institutionalInvestigationV2Api = {
  // -----------------------------------------------------------------------
  // IIS-01 intake, referrals and triage.
  // -----------------------------------------------------------------------
  async listCases(
    workspaceId: number,
    accessPurpose: string,
    options: IISListCasesOptions = {},
  ): Promise<{ workspace_id: number; investigations: IISCaseRecord[] }> {
    const limit = options.limit ?? 100;
    validateLimit(limit, "Case limit");
    const path = appendQuery(`${workspacePath(workspaceId)}/cases`, {
      status: options.status,
      claim_id: options.claimId,
      limit,
    });
    return apiFetch(path, {
      method: "GET",
      headers: { "X-IIS-Access-Purpose": validateAccessPurpose(accessPurpose) },
      cache: "no-store",
    });
  },

  async getCase(context: IISCaseApiContext): Promise<{
    case: IISCaseRecord;
    findings?: IISFindingRecord[];
    remediations?: IISRecordPayload[];
    events?: IISRecordPayload[];
  }> {
    return apiFetch(casePath(context), caseRequestOptions(context));
  },

  async listReferrals(
    workspaceId: number,
    limit = 100,
  ): Promise<{ workspace_id: number; referrals: IISReferralRecord[] }> {
    validateLimit(limit, "Referral limit");
    return apiFetch(
      appendQuery(`${workspacePath(workspaceId)}/intake/referrals`, { limit }),
      workspaceRequestOptions(),
    );
  },

  async getReferral(
    workspaceId: number,
    referralId: string,
  ): Promise<{ referral: IISReferralRecord }> {
    return apiFetch(
      `${workspacePath(workspaceId)}/intake/referrals/${encodeURIComponent(validateOpaqueId(referralId, "referralId"))}`,
      workspaceRequestOptions(),
    );
  },

  async createReferral(
    workspaceId: number,
    payload: IISReferralCreatePayload,
  ): Promise<{ referral: IISReferralRecord }> {
    validateIdempotencyKey(payload.idempotency_key);
    return apiFetch(
      `${workspacePath(workspaceId)}/intake/referrals`,
      workspaceRequestOptions("POST", payload),
    );
  },

  async listIntakes(
    workspaceId: number,
    limit = 100,
  ): Promise<{ workspace_id: number; intakes: IISIntakeRecord[] }> {
    validateLimit(limit, "Intake limit");
    return apiFetch(
      appendQuery(`${workspacePath(workspaceId)}/intake`, { limit }),
      workspaceRequestOptions(),
    );
  },

  async getIntake(
    workspaceId: number,
    intakeId: string,
  ): Promise<{ intake: IISIntakeRecord }> {
    return apiFetch(
      `${workspacePath(workspaceId)}/intake/${encodeURIComponent(validateOpaqueId(intakeId, "intakeId"))}`,
      workspaceRequestOptions(),
    );
  },

  async createIntake(
    workspaceId: number,
    payload: IISIntakeCreatePayload,
  ): Promise<{ intake: IISIntakeRecord }> {
    validateIdempotencyKey(payload.idempotency_key);
    return apiFetch(
      `${workspacePath(workspaceId)}/intake`,
      workspaceRequestOptions("POST", payload),
    );
  },

  async triageIntake(
    workspaceId: number,
    intakeId: string,
    payload: IISTriagePayload,
    idempotencyKey: string,
  ): Promise<{ intake: IISIntakeRecord; case: IISCaseRecord | null }> {
    return apiFetch(
      `${workspacePath(workspaceId)}/intake/${encodeURIComponent(validateOpaqueId(intakeId, "intakeId"))}/triage`,
      workspaceRequestOptions("POST", payload, {
        "Idempotency-Key": validateIdempotencyKey(idempotencyKey),
      }),
    );
  },

  // -----------------------------------------------------------------------
  // IIS-02 authority, mandate, jurisdiction and immutable scope.
  // -----------------------------------------------------------------------
  async getAuthorityBundle(context: IISCaseApiContext): Promise<{
    case: IISCaseRecord;
    mandates: IISRecordPayload[];
    scope_versions: IISRecordPayload[];
    jurisdiction_assessments: IISRecordPayload[];
    decisions: IISRecordPayload[];
    authority_approvers: IISRecordPayload[];
    eligible_authority_approvers: IISRecordPayload[];
    designated_approver: IISRecordPayload | null;
    decision_actor: IISRecordPayload | null;
  }> {
    return apiFetch(`${casePath(context)}/authority`, caseRequestOptions(context));
  },

  async assignAuthorityApprover(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ authority_approver_assignment: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/authority/approvers`, caseRequestOptions(context, "POST", payload));
  },

  async revokeAuthorityApprover(
    context: IISCaseApiContext,
    assignmentId: string,
    payload: { revocation_reason: string },
  ): Promise<{ authority_approver_revocation: IISRecordPayload }> {
    const id = validateOpaqueId(assignmentId, "assignmentId");
    const reason = String(payload.revocation_reason || "").trim();
    if (reason.length < 16 || reason.length > 2_000) {
      throw new Error("Revocation reason must contain between 16 and 2,000 characters.");
    }
    return apiFetch(
      `${casePath(context)}/authority/approvers/${encodeURIComponent(id)}/revoke`,
      caseRequestOptions(context, "POST", { revocation_reason: reason }),
    );
  },

  async reconcileAuthorityApproverAuthorization(
    context: IISCaseApiContext,
    assignmentId: string,
    payload: { reason: string },
  ): Promise<{ authority_approver_authorization: IISRecordPayload }> {
    const id = validateOpaqueId(assignmentId, "assignmentId");
    const reason = String(payload.reason || "").trim();
    if (reason.length < 16 || reason.length > 2_000) {
      throw new Error("Authorization reconciliation reason must contain between 16 and 2,000 characters.");
    }
    return apiFetch(
      `${casePath(context)}/authority/approvers/${encodeURIComponent(id)}/authorization/reconcile`,
      caseRequestOptions(context, "POST", { reason }),
    );
  },

  async createAuthorityPackage(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ authority_package: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/authority/packages`, caseRequestOptions(context, "POST", payload));
  },

  async submitAuthorityPackage(
    context: IISCaseApiContext,
    payload: { mandate_version: number; scope_version: number; designated_approver_assignment_id: string; designation_reason: string },
  ): Promise<{ authority_submission: IISRecordPayload }> {
    const assignmentId = validateOpaqueId(payload.designated_approver_assignment_id, "designatedApproverAssignmentId");
    const reason = String(payload.designation_reason || "").trim();
    if (reason.length < 16 || reason.length > 2_000) {
      throw new Error("Designation reason must contain between 16 and 2,000 characters.");
    }
    validateRecordVersion(payload.mandate_version);
    validateRecordVersion(payload.scope_version);
    return apiFetch(`${casePath(context)}/authority/submit`, caseRequestOptions(context, "POST", {
      mandate_version: payload.mandate_version,
      scope_version: payload.scope_version,
      designated_approver_assignment_id: assignmentId,
      designation_reason: reason,
    }));
  },

  async designateAuthorityApprover(
    context: IISCaseApiContext,
    payload: { mandate_version: number; scope_version: number; assignment_id: string; designation_reason: string },
  ): Promise<{ authority_approver_designation: IISRecordPayload }> {
    const assignmentId = validateOpaqueId(payload.assignment_id, "assignmentId");
    const reason = String(payload.designation_reason || "").trim();
    if (reason.length < 16 || reason.length > 2_000) {
      throw new Error("Designation reason must contain between 16 and 2,000 characters.");
    }
    validateRecordVersion(payload.mandate_version);
    validateRecordVersion(payload.scope_version);
    return apiFetch(
      `${casePath(context)}/authority/approvers/designation`,
      caseRequestOptions(context, "POST", {
        mandate_version: payload.mandate_version,
        scope_version: payload.scope_version,
        assignment_id: assignmentId,
        designation_reason: reason,
      }),
    );
  },

  async decideAuthorityPackage(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ authority_decision: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/authority/decision`, caseRequestOptions(context, "POST", payload));
  },

  async createScopeAmendment(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ scope_amendment: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/scope-versions`, caseRequestOptions(context, "POST", payload));
  },

  async submitScopeAmendment(context: IISCaseApiContext, version: number): Promise<{ scope_submission: IISRecordPayload }> {
    validateRecordVersion(version);
    return apiFetch(`${casePath(context)}/scope-versions/${version}/submit`, caseRequestOptions(context, "POST"));
  },

  async decideScopeAmendment(context: IISCaseApiContext, version: number, payload: IISRecordPayload): Promise<{ scope_decision: IISRecordPayload }> {
    validateRecordVersion(version);
    return apiFetch(`${casePath(context)}/scope-versions/${version}/decision`, caseRequestOptions(context, "POST", payload));
  },

  // -----------------------------------------------------------------------
  // IIS-03 case governance, conflict declaration and review.
  // -----------------------------------------------------------------------
  async listAssignments(context: IISCaseApiContext): Promise<{ investigation_id: string; assignments: IISRecordPayload[] }> {
    return apiFetch(`${casePath(context)}/assignments`, caseRequestOptions(context));
  },

  async preflightAssignment(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ preflight: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/assignments/preflight`, caseRequestOptions(context, "POST", payload));
  },

  async createAssignment(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ assignment: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/assignments`, caseRequestOptions(context, "POST", payload));
  },

  async revokeAssignment(context: IISCaseApiContext, assignmentId: string, payload: IISRecordPayload): Promise<{ assignment: IISRecordPayload }> {
    const id = validateOpaqueId(assignmentId, "assignmentId");
    return apiFetch(`${casePath(context)}/assignments/${encodeURIComponent(id)}/revoke`, caseRequestOptions(context, "POST", payload));
  },

  async listConflicts(context: IISCaseApiContext): Promise<{ investigation_id: string; conflicts: IISRecordPayload[]; can_review_conflicts: boolean }> {
    return apiFetch(`${casePath(context)}/conflicts`, caseRequestOptions(context));
  },

  async createConflict(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ conflict: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/conflicts`, caseRequestOptions(context, "POST", payload));
  },

  async reviewConflict(context: IISCaseApiContext, conflictId: string, payload: IISRecordPayload): Promise<{ conflict: IISRecordPayload }> {
    const id = validateOpaqueId(conflictId, "conflictId");
    return apiFetch(`${casePath(context)}/conflicts/${encodeURIComponent(id)}/review`, caseRequestOptions(context, "POST", payload));
  },

  // -----------------------------------------------------------------------
  // Questions, hypotheses and governed investigation workplans.
  // -----------------------------------------------------------------------
  async getPlanningBundle(context: IISCaseApiContext): Promise<{
    investigation_id: string;
    current_scope_version?: number | null;
    current_workplan_version?: number | null;
    current_approved_workplan?: {
      workplan_id: string;
      version_number: number;
      scope_version_id: string;
      scope_hash: string;
      plan_hash: string;
      question_ids: string[];
      hypothesis_ids: string[];
    } | null;
    actor_workplan_eligibility?: {
      can_submit: boolean;
      can_review: boolean;
      can_approve: boolean;
    };
    questions: IISRecordPayload[];
    hypotheses: IISRecordPayload[];
    workplans: IISRecordPayload[];
    assessment_criteria_available?: boolean;
    assessment_criteria_revisions?: IISRecordPayload[];
  }> {
    return apiFetch(`${casePath(context)}/planning`, caseRequestOptions(context));
  },

  async materializeScopeQuestions(context: IISCaseApiContext): Promise<{ materialization: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/planning/questions/materialize`, caseRequestOptions(context, "POST"));
  },

  async createQuestion(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ question: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/planning/questions`, caseRequestOptions(context, "POST", payload));
  },

  async createHypothesis(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ hypothesis: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/planning/hypotheses`, caseRequestOptions(context, "POST", payload));
  },

  async createAssessmentCriteriaRevision(
    context: IISCaseApiContext,
    questionId: string,
    payload: IISRecordPayload,
  ): Promise<{ assessment_criteria_revision: IISRecordPayload }> {
    const id = validateOpaqueId(questionId, "questionId");
    return apiFetch(
      `${casePath(context)}/planning/questions/${encodeURIComponent(id)}/criteria-revisions`,
      caseRequestOptions(context, "POST", payload),
    );
  },

  async submitAssessmentCriteriaRevision(
    context: IISCaseApiContext,
    revisionId: string,
  ): Promise<{ assessment_criteria_revision: IISRecordPayload }> {
    const id = validateOpaqueId(revisionId, "revisionId");
    return apiFetch(
      `${casePath(context)}/planning/criteria-revisions/${encodeURIComponent(id)}/submit`,
      caseRequestOptions(context, "POST"),
    );
  },

  async reviewAssessmentCriteriaRevision(
    context: IISCaseApiContext,
    revisionId: string,
    payload: IISRecordPayload,
  ): Promise<{ assessment_criteria_revision: IISRecordPayload }> {
    const id = validateOpaqueId(revisionId, "revisionId");
    return apiFetch(
      `${casePath(context)}/planning/criteria-revisions/${encodeURIComponent(id)}/review`,
      caseRequestOptions(context, "POST", payload),
    );
  },

  async decideAssessmentCriteriaRevision(
    context: IISCaseApiContext,
    revisionId: string,
    payload: IISRecordPayload,
  ): Promise<{ assessment_criteria_revision: IISRecordPayload }> {
    const id = validateOpaqueId(revisionId, "revisionId");
    return apiFetch(
      `${casePath(context)}/planning/criteria-revisions/${encodeURIComponent(id)}/decision`,
      caseRequestOptions(context, "POST", payload),
    );
  },

  async createWorkplan(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ workplan: IISRecordPayload }> {
    return apiFetch(`${casePath(context)}/planning/workplans`, caseRequestOptions(context, "POST", payload));
  },

  async submitWorkplan(context: IISCaseApiContext, version: number): Promise<{ workplan: IISRecordPayload }> {
    validateRecordVersion(version);
    return apiFetch(`${casePath(context)}/planning/workplans/${version}/submit`, caseRequestOptions(context, "POST"));
  },

  async reviewWorkplan(context: IISCaseApiContext, version: number, payload: IISRecordPayload): Promise<{ workplan: IISRecordPayload }> {
    validateRecordVersion(version);
    return apiFetch(`${casePath(context)}/planning/workplans/${version}/review`, caseRequestOptions(context, "POST", payload));
  },

  async decideWorkplan(context: IISCaseApiContext, version: number, payload: IISRecordPayload): Promise<{ workplan: IISRecordPayload }> {
    validateRecordVersion(version);
    return apiFetch(`${casePath(context)}/planning/workplans/${version}/decision`, caseRequestOptions(context, "POST", payload));
  },

  // -----------------------------------------------------------------------
  // IIS-07 findings, conclusions, independent review and approval.
  // -----------------------------------------------------------------------
  async listFindings(context: IISCaseApiContext, limit = 100): Promise<{ findings: IISFindingRecord[] }> {
    if (!Number.isInteger(limit) || limit < 1 || limit > 250) throw new Error("Finding limit must be between 1 and 250.");
    return apiFetch(appendQuery(`${casePath(context)}/findings`, { limit }), caseRequestOptions(context));
  },

  async createFinding(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ finding: IISFindingRecord }> {
    return apiFetch(`${casePath(context)}/findings`, caseRequestOptions(context, "POST", payload));
  },

  async getFinding(context: IISCaseApiContext, findingId: string, findingVersion?: number): Promise<{ finding: IISFindingRecord }> {
    const id = validateOpaqueId(findingId, "findingId");
    if (findingVersion !== undefined) validateRecordVersion(findingVersion);
    const path = appendQuery(`${casePath(context)}/findings/${encodeURIComponent(id)}`, { finding_version: findingVersion });
    return apiFetch(path, caseRequestOptions(context));
  },

  async submitFinding(context: IISCaseApiContext, findingId: string): Promise<{ finding: IISFindingRecord }> {
    return apiFetch(`${casePath(context)}/findings/${encodeURIComponent(validateOpaqueId(findingId, "findingId"))}/submit`, caseRequestOptions(context, "POST"));
  },

  async reviseFinding(context: IISCaseApiContext, findingId: string, payload: IISRecordPayload): Promise<{ finding: IISFindingRecord }> {
    return apiFetch(`${casePath(context)}/findings/${encodeURIComponent(validateOpaqueId(findingId, "findingId"))}/revisions`, caseRequestOptions(context, "POST", payload));
  },

  async supersedeFinding(context: IISCaseApiContext, findingId: string, payload: IISRecordPayload): Promise<{ finding: IISFindingRecord }> {
    return apiFetch(`${casePath(context)}/findings/${encodeURIComponent(validateOpaqueId(findingId, "findingId"))}/supersede`, caseRequestOptions(context, "POST", payload));
  },

  async listConclusions(context: IISCaseApiContext, limit = 100): Promise<{ conclusions: IISConclusionRecord[] }> {
    if (!Number.isInteger(limit) || limit < 1 || limit > 250) throw new Error("Conclusion limit must be between 1 and 250.");
    return apiFetch(appendQuery(`${casePath(context)}/conclusions`, { limit }), caseRequestOptions(context));
  },

  async createConclusion(context: IISCaseApiContext, payload: IISRecordPayload): Promise<{ conclusion: IISConclusionRecord }> {
    return apiFetch(`${casePath(context)}/conclusions`, caseRequestOptions(context, "POST", payload));
  },

  async getConclusion(context: IISCaseApiContext, conclusionId: string, conclusionVersion?: number): Promise<{ conclusion: IISConclusionRecord }> {
    const id = validateOpaqueId(conclusionId, "conclusionId");
    if (conclusionVersion !== undefined) validateRecordVersion(conclusionVersion);
    const path = appendQuery(`${casePath(context)}/conclusions/${encodeURIComponent(id)}`, { conclusion_version: conclusionVersion });
    return apiFetch(path, caseRequestOptions(context));
  },

  async submitConclusion(context: IISCaseApiContext, conclusionId: string): Promise<{ conclusion: IISConclusionRecord }> {
    return apiFetch(`${casePath(context)}/conclusions/${encodeURIComponent(validateOpaqueId(conclusionId, "conclusionId"))}/submit`, caseRequestOptions(context, "POST"));
  },

  async reviseConclusion(context: IISCaseApiContext, conclusionId: string, payload: IISRecordPayload): Promise<{ conclusion: IISConclusionRecord }> {
    return apiFetch(`${casePath(context)}/conclusions/${encodeURIComponent(validateOpaqueId(conclusionId, "conclusionId"))}/revisions`, caseRequestOptions(context, "POST", payload));
  },

  async supersedeConclusion(context: IISCaseApiContext, conclusionId: string, payload: IISRecordPayload): Promise<{ conclusion: IISConclusionRecord }> {
    return apiFetch(`${casePath(context)}/conclusions/${encodeURIComponent(validateOpaqueId(conclusionId, "conclusionId"))}/supersede`, caseRequestOptions(context, "POST", payload));
  },

  async reviewFinding(context: IISCaseApiContext, findingId: string, version: number, payload: IISRecordPayload): Promise<{ review: IISReviewResult }> {
    const path = versionedPath(`${casePath(context)}/findings/${encodeURIComponent(validateOpaqueId(findingId, "findingId"))}`, version);
    return apiFetch(`${path}/review`, caseRequestOptions(context, "POST", payload));
  },

  async reviewConclusion(context: IISCaseApiContext, conclusionId: string, version: number, payload: IISRecordPayload): Promise<{ review: IISReviewResult }> {
    const path = versionedPath(`${casePath(context)}/conclusions/${encodeURIComponent(validateOpaqueId(conclusionId, "conclusionId"))}`, version);
    return apiFetch(`${path}/review`, caseRequestOptions(context, "POST", payload));
  },

  async decideFinding(context: IISCaseApiContext, findingId: string, version: number, payload: IISRecordPayload): Promise<{ decision: IISDecisionResult }> {
    const path = versionedPath(`${casePath(context)}/findings/${encodeURIComponent(validateOpaqueId(findingId, "findingId"))}`, version);
    return apiFetch(`${path}/decision`, caseRequestOptions(context, "POST", payload));
  },

  async decideConclusion(context: IISCaseApiContext, conclusionId: string, version: number, payload: IISRecordPayload): Promise<{ decision: IISDecisionResult }> {
    const path = versionedPath(`${casePath(context)}/conclusions/${encodeURIComponent(validateOpaqueId(conclusionId, "conclusionId"))}`, version);
    return apiFetch(`${path}/decision`, caseRequestOptions(context, "POST", payload));
  },

  async getFindingReviewHistory(context: IISCaseApiContext, findingId: string, version: number): Promise<{ review_history: IISReviewHistory }> {
    const path = versionedPath(`${casePath(context)}/findings/${encodeURIComponent(validateOpaqueId(findingId, "findingId"))}`, version);
    return apiFetch(`${path}/review-history`, caseRequestOptions(context));
  },

  async getConclusionReviewHistory(context: IISCaseApiContext, conclusionId: string, version: number): Promise<{ review_history: IISReviewHistory }> {
    const path = versionedPath(`${casePath(context)}/conclusions/${encodeURIComponent(validateOpaqueId(conclusionId, "conclusionId"))}`, version);
    return apiFetch(`${path}/review-history`, caseRequestOptions(context));
  },

  // -----------------------------------------------------------------------
  // IIS-04 evidence coordination, registry links, IEC intent and preservation.
  // -----------------------------------------------------------------------
  async listCaseEvents(context: IISCaseApiContext, limit = 200): Promise<IISRecordPayload> {
    validateLimit(limit, "Case event limit");
    return caseOperation(context, appendQuery("/case-events", { limit }));
  },
  async getCaseEvidenceMatrix(
    context: IISCaseApiContext,
    options: { includeAcquisitions?: boolean } = {},
  ): Promise<IISRecordPayload> {
    const path = options.includeAcquisitions === false
      ? appendQuery("/evidence", { include_acquisitions: "false" })
      : "/evidence";
    return caseOperation(context, path);
  },
  async listCaseIECAcquisitionRequests(
    context: IISCaseApiContext,
    page = 1,
    pageSize: 10 | 25 | 50 = 10,
  ): Promise<IISIECAcquisitionRegisterPage> {
    if (!Number.isInteger(page) || page < 1 || page > 100000) {
      throw new Error("Acquisition register page must be between 1 and 100000.");
    }
    if (![10, 25, 50].includes(pageSize)) {
      throw new Error("Acquisition register page size must be 10, 25 or 50.");
    }
    const path = appendQuery("/evidence", { acquisition_page: page, acquisition_page_size: pageSize });
    return caseOperation(context, path);
  },
  async getCaseEvidenceContext(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/evidence/context");
  },
  async listCaseEvidenceRegistrySources(
    context: IISCaseApiContext, sourceCategory: Exclude<IISRegistrySourceCategory, "ALL">,
  ): Promise<{ investigation_id: string; source_category: string; parents: IISRegistrySourceOption[] }> {
    return apiFetch(
      appendQuery(`${casePath(context)}/evidence/registry-sources`, { source_category: sourceCategory }),
      caseRequestOptions(context),
    );
  },
  async searchCaseEvidenceRegistry(
    context: IISCaseApiContext,
    query: string,
    filters: {
      evidenceType?: string;
      excludeEvidenceType?: string;
      sourceCategory?: IISRegistrySourceCategory;
      parentSourceRef?: string;
      requirementId?: string;
      limit?: number;
      offset?: number;
      cursor?: string;
      direction?: "next" | "previous";
      signal?: AbortSignal;
    } = {},
  ): Promise<IISRegistrySearchResponse> {
    const normalized = String(query || "").trim();
    if ((normalized.length > 0 && normalized.length < 2) || normalized.length > 120) {
      throw new Error("Use at least two characters, or select a parent source before searching.");
    }
    return apiFetch(
      appendQuery(`${casePath(context)}/evidence/registry-options`, {
        q: normalized || undefined,
        evidence_type: filters.evidenceType || undefined,
        exclude_evidence_type: filters.excludeEvidenceType || undefined,
        source_category: filters.sourceCategory || "ALL",
        parent_source_ref: filters.parentSourceRef || undefined,
        requirement_id: filters.requirementId || undefined,
        limit: String(filters.limit || 25),
        offset: filters.offset ? String(filters.offset) : undefined,
        cursor: filters.cursor || undefined,
        direction: filters.direction || "next",
      }),
      { ...caseRequestOptions(context), signal: filters.signal },
    );
  },
  async inspectCaseEvidenceRegistryRecord(
    context: IISCaseApiContext, canonicalEvidenceId: string,
  ): Promise<IISRegistryRecordInspection> {
    const id = validateOpaqueId(canonicalEvidenceId, "canonicalEvidenceId");
    return apiFetch(
      `/workspaces/${context.workspaceId}/evidence-registry/v2/${encodeURIComponent(id)}`,
      { cache: "no-store" },
    );
  },
  async createEvidenceRequirement(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/evidence/requirements", "POST", payload);
  },
  async assessEvidenceRequirement(context: IISCaseApiContext, requirementId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/requirements/${encodeURIComponent(validateOpaqueId(requirementId, "requirementId"))}/assessment`, "POST", payload);
  },
  async linkCanonicalEvidence(context: IISCaseApiContext, requirementId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/requirements/${encodeURIComponent(validateOpaqueId(requirementId, "requirementId"))}/links`, "POST", payload);
  },
  async prepareIECEvidenceAcquisition(context: IISCaseApiContext, requirementId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/requirements/${encodeURIComponent(validateOpaqueId(requirementId, "requirementId"))}/iec-requests`, "POST", payload);
  },
  async markIECEvidenceAcquisitionSubmitted(context: IISCaseApiContext, requestId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/iec-requests/${encodeURIComponent(validateOpaqueId(requestId, "requestId"))}/submitted`, "POST", payload);
  },
  async reconcileIECEvidenceAcquisition(context: IISCaseApiContext, requestId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/iec-requests/${encodeURIComponent(validateOpaqueId(requestId, "requestId"))}/reconcile`, "POST", payload);
  },
  async correlateIECEvidenceAcquisition(context: IISCaseApiContext, requestId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/iec-requests/${encodeURIComponent(validateOpaqueId(requestId, "requestId"))}/correlate`, "POST", payload);
  },
  async createEvidencePreservationRecord(context: IISCaseApiContext, evidenceLinkId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/links/${encodeURIComponent(validateOpaqueId(evidenceLinkId, "evidenceLinkId"))}/preservation`, "POST", payload);
  },
  async updateEvidencePreservationStatus(context: IISCaseApiContext, preservationId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/preservation/${encodeURIComponent(validateOpaqueId(preservationId, "preservationId"))}/status`, "POST", payload);
  },
  async verifyEvidencePreservation(context: IISCaseApiContext, preservationId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/preservation/${encodeURIComponent(validateOpaqueId(preservationId, "preservationId"))}/verify`, "POST", payload);
  },
  async getDerivedArtifactRegistrationContext(
    context: IISCaseApiContext,
    inputEvidenceLinkIds: string[] = [],
    artifactType = "",
  ): Promise<IISRecordPayload> {
    const params = new URLSearchParams();
    inputEvidenceLinkIds.forEach((id) => params.append("input_evidence_link_ids", validateOpaqueId(id, "evidenceLinkId")));
    if (artifactType.trim()) params.set("artifact_type", artifactType.trim());
    const query = params.toString() ? `?${params.toString()}` : "";
    return caseOperation(context, `/evidence/derived-artifact-context${query}`);
  },
  async getDerivedArtifactApprovalAccessContext(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/evidence/derived-artifact-approval-access");
  },
  async requestDerivedArtifactApprovalAccess(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/evidence/derived-artifact-approval-access", "POST", payload);
  },
  async createDerivedArtifactRegistrationRequest(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/evidence/derived-artifacts", "POST", payload);
  },
  async approveDerivedArtifactRegistrationRequest(context: IISCaseApiContext, requestId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/derived-artifacts/${encodeURIComponent(validateOpaqueId(requestId, "requestId"))}/approve`, "POST", payload);
  },
  async reconcileDerivedArtifactRegistration(context: IISCaseApiContext, requestId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/evidence/derived-artifacts/${encodeURIComponent(validateOpaqueId(requestId, "requestId"))}/reconcile`, "POST", payload);
  },

  // -----------------------------------------------------------------------
  // IIS-05 chronology, temporal records, reconstruction and historical replay.
  // -----------------------------------------------------------------------
  async getInvestigationTimeline(context: IISCaseApiContext, limit = 500, offset = 0): Promise<IISRecordPayload> {
    if (!Number.isInteger(limit) || limit < 1 || limit > 500) {
      throw new Error("Timeline selector limit must be between 1 and 500.");
    }
    if (!Number.isInteger(offset) || offset < 0 || offset > 1000000) {
      throw new Error("Timeline selector offset must be a non-negative integer.");
    }
    return caseOperation(context, appendQuery("/timeline", { limit, offset }));
  },
  async createTemporalRecord(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/temporal/records", "POST", payload);
  },
  async createTemporalEpisodeWindows(context: IISCaseApiContext, temporalRecordId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/temporal/records/${encodeURIComponent(validateOpaqueId(temporalRecordId, "temporalRecordId"))}/windows`, "POST", payload);
  },
  async createStrategyLifecycleSegment(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/temporal/strategy-lifecycle", "POST", payload);
  },
  async createTemporalReconstruction(context: IISCaseApiContext, temporalRecordId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/temporal/records/${encodeURIComponent(validateOpaqueId(temporalRecordId, "temporalRecordId"))}/reconstructions`, "POST", payload);
  },
  async createHistoricalTemporalReplay(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/temporal/replays", "POST", payload);
  },
  async getHistoricalTemporalReplay(context: IISCaseApiContext, replayId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/temporal/replays/${encodeURIComponent(validateOpaqueId(replayId, "replayId"))}`);
  },

  // -----------------------------------------------------------------------
  // IIS-06 analytical workpapers and six canonical analytical projections.
  // -----------------------------------------------------------------------
  async listAnalysisWorkpapers(context: IISCaseApiContext, limit = 100): Promise<IISRecordPayload> {
    validateLimit(limit, "Workpaper limit");
    return caseOperation(context, appendQuery("/analysis/workpapers", { limit }));
  },
  async createAnalysisWorkpaper(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/workpapers", "POST", payload);
  },
  async getAnalysisWorkpaper(context: IISCaseApiContext, workpaperId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/analysis/workpapers/${encodeURIComponent(validateOpaqueId(workpaperId, "workpaperId"))}`);
  },
  async addAnalysisDiscrepancy(context: IISCaseApiContext, workpaperId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/analysis/workpapers/${encodeURIComponent(validateOpaqueId(workpaperId, "workpaperId"))}/discrepancies`, "POST", payload);
  },
  async examineAnalysisHypothesis(context: IISCaseApiContext, workpaperId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/analysis/workpapers/${encodeURIComponent(validateOpaqueId(workpaperId, "workpaperId"))}/hypothesis-examinations`, "POST", payload);
  },
  async addAnalysisOutputReference(context: IISCaseApiContext, workpaperId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/analysis/workpapers/${encodeURIComponent(validateOpaqueId(workpaperId, "workpaperId"))}/output-references`, "POST", payload);
  },
  async submitAnalysisWorkpaper(context: IISCaseApiContext, workpaperId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/analysis/workpapers/${encodeURIComponent(validateOpaqueId(workpaperId, "workpaperId"))}/submit`, "POST");
  },
  async reviewAnalysisWorkpaper(context: IISCaseApiContext, workpaperId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/analysis/workpapers/${encodeURIComponent(validateOpaqueId(workpaperId, "workpaperId"))}/review`, "POST", payload);
  },
  async getAnalysisViewMarketEnvironment(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/views/market-environment");
  },
  async getAnalysisViewStrategyPortfolioExposures(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/views/strategy-portfolio-exposures");
  },
  async getAnalysisViewFinancingLiquidity(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/views/financing-liquidity");
  },
  async getAnalysisViewObservedEvents(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/views/observed-events");
  },
  async getAnalysisViewOutcomes(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/views/outcomes");
  },
  async getAnalysisViewEvidenceClaimContext(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/views/evidence-claim-context");
  },

  async getClaimIntelligenceContext(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/claim-intelligence");
  },
  async pinClaimIntelligenceSnapshot(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/claim-intelligence/pin", "POST", payload);
  },
  async reviewClaimIntelligenceSignal(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/analysis/claim-intelligence/handoff-reviews", "POST", payload);
  },

  // -----------------------------------------------------------------------
  // IIS-07 recommendations, management response, corrective actions and validation.
  // -----------------------------------------------------------------------
  async listRecommendations(context: IISCaseApiContext, limit = 100): Promise<IISRecordPayload> {
    validateLimit(limit, "Recommendation limit");
    return caseOperation(context, appendQuery("/recommendations", { limit }));
  },
  async createRecommendation(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/recommendations", "POST", payload);
  },
  async getRecommendation(context: IISCaseApiContext, recommendationId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/recommendations/${encodeURIComponent(validateOpaqueId(recommendationId, "recommendationId"))}`);
  },
  async submitRecommendation(context: IISCaseApiContext, recommendationId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/recommendations/${encodeURIComponent(validateOpaqueId(recommendationId, "recommendationId"))}/submit`, "POST", payload);
  },
  async reviseRecommendation(context: IISCaseApiContext, recommendationId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/recommendations/${encodeURIComponent(validateOpaqueId(recommendationId, "recommendationId"))}/revisions`, "POST", payload);
  },
  async recordManagementResponse(context: IISCaseApiContext, recommendationId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/recommendations/${encodeURIComponent(validateOpaqueId(recommendationId, "recommendationId"))}/management-response`, "POST", payload);
  },
  async listActions(context: IISCaseApiContext, limit = 100): Promise<IISRecordPayload> {
    validateLimit(limit, "Action limit");
    return caseOperation(context, appendQuery("/actions", { limit }));
  },
  async getAction(context: IISCaseApiContext, actionId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/actions/${encodeURIComponent(validateOpaqueId(actionId, "actionId"))}`);
  },
  async updateActionStatus(context: IISCaseApiContext, actionId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/actions/${encodeURIComponent(validateOpaqueId(actionId, "actionId"))}/status`, "POST", payload);
  },
  async reviseActionPlan(context: IISCaseApiContext, actionId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/actions/${encodeURIComponent(validateOpaqueId(actionId, "actionId"))}/plan-revisions`, "POST", payload);
  },
  async getActionCompletionHistory(context: IISCaseApiContext, actionId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/actions/${encodeURIComponent(validateOpaqueId(actionId, "actionId"))}/completion-history`);
  },
  async submitActionCompletionEvidence(context: IISCaseApiContext, actionId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/actions/${encodeURIComponent(validateOpaqueId(actionId, "actionId"))}/completion-evidence`, "POST", payload);
  },
  async validateActionCompletionEvidence(context: IISCaseApiContext, actionId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/actions/${encodeURIComponent(validateOpaqueId(actionId, "actionId"))}/completion-validations`, "POST", payload);
  },
  async assessActionIssueResolution(context: IISCaseApiContext, actionId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/actions/${encodeURIComponent(validateOpaqueId(actionId, "actionId"))}/resolution-assessments`, "POST", payload);
  },

  // -----------------------------------------------------------------------
  // IIS-08 reports, controlled disclosure/distribution, closure and reopening.
  // -----------------------------------------------------------------------
  async listReports(context: IISCaseApiContext, limit = 100): Promise<IISRecordPayload> {
    validateLimit(limit, "Report limit");
    return caseOperation(context, appendQuery("/reports", { limit }));
  },
  async createReport(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/reports", "POST", payload);
  },
  async getReport(context: IISCaseApiContext, reportId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}`);
  },
  async createReportVersion(context: IISCaseApiContext, reportId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions`, "POST", payload);
  },
  async submitReportVersion(context: IISCaseApiContext, reportId: string, version: number): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/submit`, "POST");
  },
  async reviewReportVersion(context: IISCaseApiContext, reportId: string, version: number, payload: IISRecordPayload): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/review`, "POST", payload);
  },
  async approveReportVersion(context: IISCaseApiContext, reportId: string, version: number, payload: IISRecordPayload): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/approval`, "POST", payload);
  },
  async assembleReportDocument(context: IISCaseApiContext, reportId: string, version: number, payload: IISRecordPayload): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/document`, "PUT", payload);
  },
  async renderReportPdf(context: IISCaseApiContext, reportId: string, version: number, payload: IISRecordPayload): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/render`, "POST", payload);
  },
  async listReportArtifacts(context: IISCaseApiContext, reportId: string, version: number): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/artifacts`);
  },
  async verifyReportArtifact(
    context: IISCaseApiContext,
    reportId: string,
    version: number,
    artifactId: string,
  ): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(
      context,
      `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/artifacts/${encodeURIComponent(validateOpaqueId(artifactId, "artifactId"))}/verification`,
    );
  },
  async downloadReportArtifact(context: IISCaseApiContext, reportId: string, version: number, artifactId: string): Promise<Blob> {
    validateRecordVersion(version);
    const path = `/api${casePath(context)}/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/artifacts/${encodeURIComponent(validateOpaqueId(artifactId, "artifactId"))}`;
    const response = await fetch(path, { method: "GET", credentials: "same-origin", cache: "no-store", headers: { "X-IIS-Access-Purpose": validateAccessPurpose(context.accessPurpose) } });
    if (!response.ok) {
      const detail = await response.text();
      throw new Error(detail || `Report artifact request failed (${response.status}).`);
    }
    return response.blob();
  },
  async generateReport(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/reports/generate", "POST", payload);
  },
  async generateReportVersion(context: IISCaseApiContext, reportId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/generate`, "POST", payload);
  },
  async recoverReportGeneration(
    context: IISCaseApiContext,
    reportId: string,
    version: number,
    payload: IISRecordPayload,
  ): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(
      context,
      `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/recover-generation`,
      "POST",
      payload,
    );
  },
  async listReportGenerationRuns(context: IISCaseApiContext, reportId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/generation-runs`);
  },
  async compareReportVersions(context: IISCaseApiContext, reportId: string, fromVersion: number, toVersion: number): Promise<IISRecordPayload> {
    validateRecordVersion(fromVersion); validateRecordVersion(toVersion);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${fromVersion}/compare/${toVersion}`);
  },
  async createReportDisclosure(context: IISCaseApiContext, reportId: string, version: number, payload: IISRecordPayload): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/disclosures`, "POST", payload);
  },
  async listReportDisclosures(context: IISCaseApiContext, reportId: string, version: number): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/disclosures`);
  },
  async getReportDisclosure(context: IISCaseApiContext, reportId: string, version: number, disclosureId: string): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/disclosures/${encodeURIComponent(validateOpaqueId(disclosureId, "disclosureId"))}`);
  },
  async verifyReportDisclosure(context: IISCaseApiContext, reportId: string, version: number, disclosureId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/disclosures/${encodeURIComponent(validateOpaqueId(disclosureId, "disclosureId"))}/verify`, "POST", payload);
  },
  async requestReportDistribution(context: IISCaseApiContext, reportId: string, version: number, disclosureId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    validateRecordVersion(version);
    return caseOperation(context, `/reports/${encodeURIComponent(validateOpaqueId(reportId, "reportId"))}/versions/${version}/disclosures/${encodeURIComponent(validateOpaqueId(disclosureId, "disclosureId"))}/distributions`, "POST", payload);
  },
  async listReportDistributions(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/report-distributions");
  },
  async getReportDistribution(context: IISCaseApiContext, distributionId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/report-distributions/${encodeURIComponent(validateOpaqueId(distributionId, "distributionId"))}`);
  },
  async decideReportDistribution(context: IISCaseApiContext, distributionId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/report-distributions/${encodeURIComponent(validateOpaqueId(distributionId, "distributionId"))}/approvals`, "POST", payload);
  },
  async recordReportDistributionHandoff(context: IISCaseApiContext, distributionId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/report-distributions/${encodeURIComponent(validateOpaqueId(distributionId, "distributionId"))}/handoff`, "POST", payload);
  },
  async revokeReportDistribution(context: IISCaseApiContext, distributionId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/report-distributions/${encodeURIComponent(validateOpaqueId(distributionId, "distributionId"))}/revoke`, "POST", payload);
  },
  async getCaseClosureReadiness(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/closure/readiness");
  },
  async requestCaseClosure(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/closure-requests", "POST", payload);
  },
  async decideCaseClosure(context: IISCaseApiContext, lifecycleId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/closure-requests/${encodeURIComponent(validateOpaqueId(lifecycleId, "lifecycleId"))}/decision`, "POST", payload);
  },
  async listCaseClosureHistory(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/closure-history");
  },
  async getCaseLifecycleDetail(context: IISCaseApiContext, lifecycleId: string): Promise<IISRecordPayload> {
    return caseOperation(context, `/closure-history/${encodeURIComponent(validateOpaqueId(lifecycleId, "lifecycleId"))}`);
  },
  async requestCaseReopening(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, "/reopening-requests", "POST", payload);
  },
  async decideCaseReopening(context: IISCaseApiContext, lifecycleId: string, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return caseOperation(context, `/reopening-requests/${encodeURIComponent(validateOpaqueId(lifecycleId, "lifecycleId"))}/decision`, "POST", payload);
  },
  async listCaseFinalSnapshots(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return caseOperation(context, "/final-snapshots");
  },

  // Legacy-compatible case collection/status APIs still exposed by the single router.
  async listInvestigations(workspaceId: number, accessPurpose: string, options: IISListCasesOptions = {}): Promise<IISRecordPayload> {
    const path = appendQuery(workspacePath(workspaceId), { status: options.status, claim_id: options.claimId, limit: options.limit ?? 100 });
    return apiFetch(path, { method: "GET", headers: { "X-IIS-Access-Purpose": validateAccessPurpose(accessPurpose) }, cache: "no-store" });
  },
  async getInvestigation(context: IISCaseApiContext): Promise<IISRecordPayload> {
    return apiFetch(`${workspacePath(context.workspaceId)}/${encodeURIComponent(validateOpaqueId(context.investigationId, "investigationId"))}`, caseRequestOptions(context));
  },
  async setInvestigationStatus(context: IISCaseApiContext, payload: IISRecordPayload): Promise<IISRecordPayload> {
    return apiFetch(`${workspacePath(context.workspaceId)}/${encodeURIComponent(validateOpaqueId(context.investigationId, "investigationId"))}/status`, caseRequestOptions(context, "POST", payload));
  },
};

// Backwards-compatible name for the Batch 1A findings/review callers. The
// implementation remains in this single canonical IIS V2 API integration.
export const investigationFindingsApi = institutionalInvestigationV2Api;

export function makeIISIdempotencyKey(operation: string): string {
  const label = validateOpaqueId(operation, "operation").replace(/[^A-Za-z0-9._:-]/g, "_").slice(0, 80);
  const randomPart = typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `iis:${label}:${randomPart}`;
}

export function formatIISDateTime(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return "Not recorded";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-GB", {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "Africa/Dar_es_Salaam",
    timeZoneName: "long",
  }).format(date);
}

export function formatIISLabel(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return "Not recorded";
  return value
    .trim()
    .toLowerCase()
    .split(/[_\s-]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}
