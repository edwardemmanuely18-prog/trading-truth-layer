import { apiFetch } from "./api";
import {
  isIISAccessPurposeHeaderByteSafe,
  normalizeIISAccessPurposeHeaderValue,
} from "./iis-text-integrity";

export type InvestigationOversightSource = {
  domain: "institutional_investigation_centre";
  status: "available" | "partial";
  observed_at: string | null;
  source_updated_at: string | null;
  retrieved_at: string;
  source_reference: string;
  limitation_code: string | null;
  limitation_message: string | null;
};

export type InvestigationModuleSummary = {
  access_status: "available" | "restricted";
  dimensions: Record<string, Record<string, number>>;
  referrals_total?: number;
  intakes_total?: number;
  mandates_total?: number;
  scope_versions_total?: number;
  jurisdiction_assessments_total?: number;
  authority_decisions_total?: number;
  assignments_total?: number;
  conflicts_total?: number;
  questions_total?: number;
  hypotheses_total?: number;
  workplans_total?: number;
  evidence_links_total?: number;
  preservation_records_total?: number;
  derived_artifact_requests_total?: number;
  strategy_lifecycle_segments_total?: number;
  discrepancies_total?: number;
  hypothesis_examinations_total?: number;
  canonical_outputs_total?: number;
  recipient_grants_total?: number;
  authorized_case_count?: number;
};

export type InvestigationActionOversightData = {
  workspace_id: number;
  module_access: Record<string, "available" | "restricted">;
  case_scope: {
    kind: "principal_authorized_assignments";
    candidate_limit: number;
    candidate_count: number;
    authorized_case_count: number;
    capped: boolean;
  };
  investigations: {
    total_authorized: number;
    active: number;
    status_counts: Record<string, number>;
    case_type_counts: Record<string, number>;
    materiality_counts: Record<string, number>;
    latest_case_activity_at: string | null;
  };
  intake: InvestigationModuleSummary;
  authority_scope: InvestigationModuleSummary;
  governance: InvestigationModuleSummary;
  evidence_preservation: InvestigationModuleSummary;
  temporal_reconstruction: InvestigationModuleSummary;
  investigative_analysis: InvestigationModuleSummary;
  findings: {
    access_status: "available" | "restricted";
    authorized_analysis_case_count: number;
    current_total: number;
    workflow_status_counts: Record<string, number>;
  };
  conclusions: {
    access_status: "available" | "restricted";
    authorized_analysis_case_count: number;
    current_total: number;
    workflow_status_counts: Record<string, number>;
  };
  recommendations: {
    access_status: "available" | "restricted";
    current_total: number;
    status_counts: Record<string, number>;
    authorized_action_case_count: number;
  };
  actions: {
    access_status: "available" | "restricted";
    current_total: number;
    outstanding: number;
    overdue: number;
    status_counts: Record<string, number>;
    completion_validation_counts: Record<string, number>;
    issue_resolution_counts: Record<string, number>;
    management_responses_total: number;
    authorized_action_case_count: number;
  };
  reporting_closure: InvestigationModuleSummary;
  limitations: string[];
};

export type InvestigationActionOversightResponse = {
  source: InvestigationOversightSource;
  data: InvestigationActionOversightData;
};

function validateWorkspaceId(workspaceId: number): void {
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    throw new Error("A valid workspace ID is required.");
  }
}

function validateAccessPurpose(accessPurpose: string): string {
  const normalized = normalizeIISAccessPurposeHeaderValue(accessPurpose);
  if (normalized.length < 8 || normalized.length > 2_000) {
    throw new Error("A valid purpose already applied in the Investigation Centre is required (8–2,000 characters).");
  }
  if (!isIISAccessPurposeHeaderByteSafe(normalized)) {
    throw new Error("The IIS access purpose contains characters that cannot be represented safely in the request header.");
  }
  return normalized;
}

type OversightRequestMap = Map<string, Promise<InvestigationActionOversightResponse>>;
type WindowWithOversightRequests = Window & {
  __ttlIisDashboardOversightRequests?: OversightRequestMap;
};

// Keep the registry on this browser window, rather than only in this module
// instance. This also deduplicates if the framework evaluates the helper in
// more than one client chunk during navigation or development refresh.
const serverSideOversightRequests: OversightRequestMap = new Map();

function getOversightRequestRegistry(): OversightRequestMap {
  if (typeof window === "undefined") return serverSideOversightRequests;
  const browserWindow = window as WindowWithOversightRequests;
  browserWindow.__ttlIisDashboardOversightRequests ??= new Map();
  return browserWindow.__ttlIisDashboardOversightRequests;
}

export function getInvestigationActionOversight(
  workspaceId: number,
  principalId: number,
  accessPurpose: string,
  requestGeneration: number,
): Promise<InvestigationActionOversightResponse> {
  validateWorkspaceId(workspaceId);
  if (!Number.isSafeInteger(principalId) || principalId < 1) {
    throw new Error("An authenticated principal is required for investigation oversight.");
  }
  if (!Number.isSafeInteger(requestGeneration) || requestGeneration < 0) {
    throw new Error("A valid investigation oversight request generation is required.");
  }

  const normalizedPurpose = validateAccessPurpose(accessPurpose);
  // Strict Mode and duplicate component effects share one transport only when
  // principal, workspace, applied purpose and refresh generation are identical.
  // A deliberate refresh increments requestGeneration and therefore always
  // starts a fresh request. No AbortSignal is shared between callers.
  const requestKey = JSON.stringify([
    principalId,
    workspaceId,
    normalizedPurpose,
    requestGeneration,
  ]);
  const inFlightOversightRequests = getOversightRequestRegistry();
  const existing = inFlightOversightRequests.get(requestKey);
  if (existing) return existing;

  // apiFetch's shared GET registry is intentionally URL-keyed. Give this
  // request a private, never-aborted signal so the C1 transport bypasses that
  // generic registry. The identity-aware registry above is the only sharing
  // layer for this endpoint; no caller receives or can abort this controller.
  const requestController = new AbortController();
  const pending = apiFetch<InvestigationActionOversightResponse>(
    `/workspaces/${workspaceId}/dashboard/v2/investigation-action-oversight`,
    {
      method: "GET",
      headers: { "X-IIS-Access-Purpose": normalizedPurpose },
      cache: "no-store",
      signal: requestController.signal,
    },
  );
  inFlightOversightRequests.set(requestKey, pending);
  const clear = () => {
    if (inFlightOversightRequests.get(requestKey) === pending) {
      inFlightOversightRequests.delete(requestKey);
    }
  };
  // Attach both handlers so cleanup itself cannot create an unobserved rejected
  // promise. The original promise is returned unchanged to all callers.
  void pending.then(clear, clear);
  return pending;
}
