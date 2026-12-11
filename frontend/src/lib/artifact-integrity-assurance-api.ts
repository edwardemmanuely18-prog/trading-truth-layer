import { apiFetch } from "./api";

export type AssuranceCaseSummary = {
  assurance_case_id: string;
  reconciliation_run_id: string;
  source_result_status: "COMPLETE" | "LIMITED" | string;
  source_finding_count: number;
  source_reconciliation_digest_sha256: string;
  source_finding_snapshot_sha256: string;
  opened_by_user_id: number;
  opened_at: string;
};

export type AssuranceCasePage = {
  workspace_id: number;
  items: AssuranceCaseSummary[];
  limit: number;
  offset: number;
  total: number;
};

export type AssuranceFinding = {
  finding_id: string;
  sequence_number: number;
  finding_code: string;
  severity: string;
  certainty: string;
  provider_id: string;
  object_key: string | null;
  version_id: string | null;
  artifact_id: string | null;
  artifact_version: number | null;
  expected_sha256: string | null;
  observed_sha256: string | null;
  expected_byte_length: number | null;
  observed_byte_length: number | null;
  detail: Record<string, unknown>;
};

export type AssuranceReview = {
  review_id: string;
  review_number: number;
  reviewer_user_id: number;
  review_decision:
    | "CONCUR"
    | "CHALLENGE"
    | "INSUFFICIENT_EVIDENCE"
    | "REQUEST_REASSESSMENT"
    | string;
  rationale: string;
  assessment_json: Record<string, unknown>;
  source_finding_snapshot_sha256: string;
  review_sha256: string;
  created_at: string;
};

export type AssuranceEvent = {
  event_id: string;
  sequence_number: number;
  event_type: string;
  actor_user_id: number;
  related_finding_id: string | null;
  related_event_id: string | null;
  related_review_id: string | null;
  event_payload_json: Record<string, unknown>;
  event_payload_sha256: string;
  previous_event_sha256: string | null;
  event_sha256: string;
  created_at: string;
};

export type AssuranceReportSummary = {
  report_id: string;
  version_number: number;
  report_type:
    | "INTERIM_ASSURANCE"
    | "FINAL_ASSURANCE"
    | "LIMITED_ASSURANCE"
    | string;
  report_sha256: string;
  source_snapshot_sha256: string;
  source_event_sequence_number: number;
  source_event_sha256: string;
  created_by_user_id: number;
  created_at: string;
  pdf_rendered: false;
  artifact_integrity_registered: false;
};

export type AssuranceReportDetail = {
  workspace_id: number;
  assurance_case_id: string;
  report_id: string;
  version_number: number;
  report_type: string;
  report_sha256: string;
  source_snapshot_sha256: string;
  source_event_sequence_number: number;
  source_event_sha256: string;
  report_document: Record<string, unknown>;
  pdf_rendered: false;
  artifact_integrity_registered: false;
  report_body_classification: "AUTHOR_SUPPLIED_COMMENTARY_NOT_EVIDENCE";
};

export type AssuranceCaseBundleReport = {
  report_id: string;
  version_number: number;
  report_type: string;
  report_document_json: Record<string, unknown>;
  report_sha256: string;
  source_snapshot_sha256: string;
  source_event_sequence_number: number;
  source_event_sha256: string;
  created_by_user_id: number;
  idempotency_key: string;
  created_at: string;
};

export type AssuranceCaseBundle = {
  case: Record<string, unknown> & {
    assurance_case_id: string;
    reconciliation_run_id: string;
    source_result_status: string;
    source_finding_count: number;
    source_reconciliation_digest_sha256: string;
    source_finding_snapshot_sha256: string;
    opened_by_user_id: number;
    opened_at: string;
  };
  findings: AssuranceFinding[];
  reviews: AssuranceReview[];
  events: AssuranceEvent[];
  reports: AssuranceCaseBundleReport[];
  event_chain_verified: boolean;
  finding_snapshot_verified: boolean;
  current_lifecycle_state: "OPEN" | "CLOSED" | string;
  current_event_sequence_number: number;
  current_event_sha256: string;
};

export type AssuranceIntegrityResult = {
  workspace_id: number;
  assurance_case_id: string;
  integrity_status: "VERIFIED" | string;
  event_chain_verified: boolean;
  finding_snapshot_verified: boolean;
  source_reconciliation_digest_sha256: string;
  source_finding_snapshot_sha256: string;
  event_count: number;
  review_count: number;
  report_count: number;
  current_lifecycle_state: string;
  current_event_sequence_number: number;
  current_event_sha256: string;
  automatic_object_disposition: false;
};

export type AssuranceReceipt = {
  workspace_id: number;
  assurance_case_id: string;
  reconciliation_run_id?: string;
  event_id?: string;
  event_type?: string;
  sequence_number?: number;
  event_sha256?: string;
  review_id?: string;
  review_number?: number;
  report_id?: string;
  version_number?: number;
  report_sha256?: string;
};

const assurancePath = (workspaceId: number) => {
  if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
    throw new Error("A valid workspace identifier is required.");
  }

  return `/workspaces/${workspaceId}/artifact-integrity/v2/assurance`;
};

// All POST operations in this API return an AssuranceReceipt. The calling
// functions retain their specific payload types; this helper only needs to
// constrain the payload to an object before JSON serialization.
const postJson = <T>(path: string, payload: object) =>
  apiFetch<T>(path, { method: "POST", body: JSON.stringify(payload) });

export function listAssuranceCases(
  workspaceId: number,
  limit = 25,
  offset = 0,
) {
  return apiFetch<AssuranceCasePage>(
    `${assurancePath(workspaceId)}/cases?limit=${limit}&offset=${offset}`,
  );
}

export function openAssuranceCase(
  workspaceId: number,
  payload: { reconciliation_run_id: string; idempotency_key: string },
) {
  return postJson<AssuranceReceipt>(
    `${assurancePath(workspaceId)}/cases`,
    payload,
  );
}

export function getAssuranceCase(workspaceId: number, caseId: string) {
  return apiFetch<AssuranceCaseBundle>(
    `${assurancePath(workspaceId)}/cases/${encodeURIComponent(caseId)}`,
  );
}

export function submitAssuranceReview(
  workspaceId: number,
  caseId: string,
  payload: {
    decision: string;
    rationale: string;
    assessment: Record<string, unknown>;
    idempotency_key: string;
  },
) {
  return postJson<AssuranceReceipt>(
    `${assurancePath(workspaceId)}/cases/${encodeURIComponent(caseId)}/reviews`,
    payload,
  );
}

export function proposeAssuranceDisposition(
  workspaceId: number,
  caseId: string,
  payload: {
    finding_id: string;
    disposition_code: string;
    rationale: string;
    idempotency_key: string;
  },
) {
  return postJson<AssuranceReceipt>(
    `${assurancePath(workspaceId)}/cases/${encodeURIComponent(caseId)}/dispositions`,
    payload,
  );
}

export function decideAssuranceDisposition(
  workspaceId: number,
  caseId: string,
  proposalEventId: string,
  payload: {
    decision: "APPROVE" | "REJECT";
    rationale: string;
    idempotency_key: string;
  },
) {
  return postJson<AssuranceReceipt>(
    `${assurancePath(workspaceId)}/cases/${encodeURIComponent(caseId)}/dispositions/${encodeURIComponent(proposalEventId)}/decision`,
    payload,
  );
}

export function closeAssuranceCase(
  workspaceId: number,
  caseId: string,
  payload: { outcome: string; rationale: string; idempotency_key: string },
) {
  return postJson<AssuranceReceipt>(
    `${assurancePath(workspaceId)}/cases/${encodeURIComponent(caseId)}/close`,
    payload,
  );
}

export function verifyAssuranceCaseIntegrity(
  workspaceId: number,
  caseId: string,
) {
  return apiFetch<AssuranceIntegrityResult>(
    `${assurancePath(workspaceId)}/cases/${encodeURIComponent(caseId)}/integrity`,
  );
}

export function createAssuranceReportSnapshot(
  workspaceId: number,
  caseId: string,
  payload: {
    report_type: string;
    report_body: Record<string, unknown>;
    idempotency_key: string;
  },
) {
  return postJson<AssuranceReceipt>(
    `${assurancePath(workspaceId)}/cases/${encodeURIComponent(caseId)}/reports`,
    payload,
  );
}

export function listAssuranceReportSnapshots(
  workspaceId: number,
  caseId: string,
) {
  return apiFetch<{
    workspace_id: number;
    assurance_case_id: string;
    items: AssuranceReportSummary[];
    total: number;
    report_storage_status: "IMMUTABLE_JSON_SNAPSHOTS_ONLY" | string;
  }>(`${assurancePath(workspaceId)}/cases/${encodeURIComponent(caseId)}/reports`);
}

export function getAssuranceReportSnapshot(
  workspaceId: number,
  caseId: string,
  reportId: string,
) {
  return apiFetch<AssuranceReportDetail>(
    `${assurancePath(workspaceId)}/cases/${encodeURIComponent(caseId)}/reports/${encodeURIComponent(reportId)}`,
  );
}
