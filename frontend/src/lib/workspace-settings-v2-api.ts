import { apiFetch } from "./api";

export type WorkspaceSettingsV2AuditChange = {
  event_id: number;
  event_type: string;
  actor_id: string | null;
  occurred_at: string | null;
  old_state: Record<string, unknown>;
  new_state: Record<string, unknown>;
  change_reason: string | null;
  configuration_group: string | null;
};

export type WorkspaceSettingsV2AuditPage = {
  workspace_id: number;
  items: WorkspaceSettingsV2AuditChange[];
  pagination: {
    page: number;
    page_size: number;
    total_items: number;
    total_pages: number;
    has_previous: boolean;
    has_next: boolean;
  };
};

export type WorkspaceSettingsV2Overview = {
  contract_version: "2.0";
  workspace: {
    workspace_id: number;
    name: string;
    description: string | null;
    created_at: string | null;
    updated_at: string | null;
  };
  preferences: {
    timezone: string;
    language: string;
    currency: string;
    date_format: string;
    updated_at: string | null;
    auto_refresh: boolean;
    auto_save: boolean;
    source: "workspace_preferences" | "system_defaults";
  };
  permissions: {
    manage_identity: boolean;
    manage_regional_reporting: boolean;
    manage_notifications: boolean;
    read_settings_audit: boolean;
    read_institutional_profile: boolean;
    manage_institutional_profile: boolean;
  };
  activity: {
    settings_change_history_visible: boolean;
    last_settings_change_at: string | null;
    recent_changes: WorkspaceSettingsV2AuditChange[];
  };
  implementation_status: {
    workspace_identity: "operational" | "partial" | "planned";
    institutional_profile: "operational" | "partial" | "planned";
    regional_reporting: "operational" | "partial" | "planned";
    public_trust_preferences: "operational" | "partial" | "planned";
    notifications: "operational" | "partial" | "planned";
    data_governance: "operational" | "partial" | "planned";
    workspace_lifecycle: "operational" | "partial" | "planned";
  };
  configuration: {
    workspace_identity: string;
    regional_reporting: string;
    institutional_profile: string;
    public_trust_preferences: string;
    notifications: string;
    data_governance: string;
    workspace_lifecycle: string;
  };
};

export type WorkspaceIdentityUpdateV2 = {
  expected_updated_at: string;
  change_reason: string;
  name?: string;
  description?: string | null;
};

export function getWorkspaceSettingsV2Overview(
  workspaceId: number,
): Promise<WorkspaceSettingsV2Overview> {
  return apiFetch<WorkspaceSettingsV2Overview>(
    `/workspaces/${workspaceId}/settings/v2/overview`,
    { cache: "no-store" },
  );
}

export function updateWorkspaceSettingsV2Identity(
  workspaceId: number,
  payload: WorkspaceIdentityUpdateV2,
): Promise<WorkspaceSettingsV2Overview> {
  return apiFetch<WorkspaceSettingsV2Overview>(
    `/workspaces/${workspaceId}/settings/v2/identity`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}


export type WorkspaceTimeContext = {
  workspace_id: number;
  timezone: string;
  currency: string;
  language: string;
  date_format: string;
  preferences_updated_at: string | null;
  source: "workspace_preferences" | "system_defaults";
};

export const WORKSPACE_LANGUAGE_OPTIONS = [
  { value: "en-US", label: "English (United States)" },
  { value: "en-GB", label: "English (United Kingdom)" },
  { value: "en-001", label: "English (International)" },
  { value: "sw-TZ", label: "Kiswahili (Tanzania)" },
  { value: "fr-FR", label: "French (France)" },
  { value: "fr-CA", label: "French (Canada)" },
  { value: "de-DE", label: "German (Germany)" },
  { value: "es-ES", label: "Spanish (Spain)" },
  { value: "es-MX", label: "Spanish (Mexico)" },
  { value: "pt-BR", label: "Portuguese (Brazil)" },
  { value: "pt-PT", label: "Portuguese (Portugal)" },
  { value: "ar-SA", label: "Arabic (Saudi Arabia)" },
  { value: "hi-IN", label: "Hindi (India)" },
  { value: "ja-JP", label: "Japanese (Japan)" },
  { value: "zh-CN", label: "Chinese (Simplified, China)" },
  { value: "zh-TW", label: "Chinese (Traditional, Taiwan)" },
  { value: "it-IT", label: "Italian (Italy)" },
  { value: "nl-NL", label: "Dutch (Netherlands)" },
] as const;

export const WORKSPACE_DATE_FORMAT_OPTIONS = [
  { value: "YYYY-MM-DD", label: "2026-11-22 — ISO 8601" },
  { value: "DD/MM/YYYY", label: "22/11/2026 — Day / Month / Year" },
  { value: "MM/DD/YYYY", label: "11/22/2026 — Month / Day / Year" },
  { value: "DD.MM.YYYY", label: "22.11.2026 — Day.Month.Year" },
  { value: "DD-MM-YYYY", label: "22-11-2026 — Day-Month-Year" },
  { value: "YYYY/MM/DD", label: "2026/11/22 — Year / Month / Day" },
  { value: "DD MMM YYYY", label: "22 Nov 2026 — Day abbreviated month year" },
  { value: "MMM DD, YYYY", label: "Nov 22, 2026 — Month day, year" },
  { value: "DD MMMM YYYY", label: "22 November 2026 — Day full month year" },
] as const;

export type WorkspaceRegionalSettingsUpdate = {
  expected_preferences_updated_at: string | null;
  change_reason: string;
  timezone?: string;
  language?: string;
  date_format?: string;
  currency?: string;
};

export function getWorkspaceTimeContext(
  workspaceId: number,
): Promise<WorkspaceTimeContext> {
  return apiFetch<WorkspaceTimeContext>(
    `/workspaces/${workspaceId}/settings/v2/context`,
    { cache: "no-store" },
  );
}

export function updateWorkspaceSettingsV2Regional(
  workspaceId: number,
  payload: WorkspaceRegionalSettingsUpdate,
): Promise<WorkspaceSettingsV2Overview> {
  return apiFetch<WorkspaceSettingsV2Overview>(
    `/workspaces/${workspaceId}/settings/v2/regional`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}


export function getWorkspaceSettingsV2Audit(
  workspaceId: number,
  page: number,
  pageSize: number,
): Promise<WorkspaceSettingsV2AuditPage> {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  return apiFetch<WorkspaceSettingsV2AuditPage>(
    `/workspaces/${workspaceId}/settings/v2/audit?${params.toString()}`,
    { cache: "no-store" },
  );
}


export type WorkspaceInstitutionalProfileFields = {
  legal_entity_name: string | null;
  legal_entity_type: string | null;
  registration_jurisdiction: string | null;
  registration_authority: string | null;
  registration_number: string | null;
  incorporation_date: string | null;
  institution_type: string | null;
  industry_sector: string | null;
  activity_description: string | null;
  brand_name: string | null;
  website_url: string | null;
  /** Legacy response fields retained for existing stored profiles and API compatibility. */
  tagline: string | null;
  primary_brand_color: string | null;
};

export type WorkspaceInstitutionalProfileResponse = {
  workspace_id: number;
  profile: WorkspaceInstitutionalProfileFields;
  version: number;
  updated_at: string | null;
  updated_by_user_id: number | null;
  source: "workspace_institutional_profiles_v2" | "unconfigured";
};

/**
 * Fields users can edit in the current Institutional Profile form.
 * Legacy tagline and primary_brand_color values remain readable for API/database
 * compatibility, but are deliberately excluded from new UI update requests.
 */
export type WorkspaceInstitutionalProfileEditableFields = Omit<
  WorkspaceInstitutionalProfileFields,
  "tagline" | "primary_brand_color"
>;

export type WorkspaceInstitutionalProfileUpdate = WorkspaceInstitutionalProfileEditableFields & {
  expected_version: number;
  change_reason: string;
};

/** Build an allow-listed update payload so legacy brand fields are never resubmitted. */
export function buildWorkspaceInstitutionalProfileUpdate(
  fields: WorkspaceInstitutionalProfileFields,
  expected_version: number,
  change_reason: string,
): WorkspaceInstitutionalProfileUpdate {
  return {
    legal_entity_name: fields.legal_entity_name,
    legal_entity_type: fields.legal_entity_type,
    registration_jurisdiction: fields.registration_jurisdiction,
    registration_authority: fields.registration_authority,
    registration_number: fields.registration_number,
    incorporation_date: fields.incorporation_date,
    institution_type: fields.institution_type,
    industry_sector: fields.industry_sector,
    activity_description: fields.activity_description,
    brand_name: fields.brand_name,
    website_url: fields.website_url,
    expected_version,
    change_reason,
  };
}

export function getWorkspaceInstitutionalProfile(
  workspaceId: number,
): Promise<WorkspaceInstitutionalProfileResponse> {
  return apiFetch<WorkspaceInstitutionalProfileResponse>(
    `/workspaces/${workspaceId}/settings/v2/institutional-profile`,
    { cache: "no-store" },
  );
}

export function updateWorkspaceInstitutionalProfile(
  workspaceId: number,
  payload: WorkspaceInstitutionalProfileUpdate,
): Promise<WorkspaceInstitutionalProfileResponse> {
  return apiFetch<WorkspaceInstitutionalProfileResponse>(
    `/workspaces/${workspaceId}/settings/v2/institutional-profile`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}


/** Workspace-level notification ceilings. Recipient preferences may only
 * further restrict these values; they cannot broaden workspace policy.
 */
export type WorkspaceNotificationPolicyResponse = {
  workspace_id: number;
  notifications_enabled: boolean;
  in_app_enabled: boolean;
  email_enabled: boolean;
  policy_version: number;
  updated_at: string | null;
};

export type WorkspaceNotificationPolicyUpdate = {
  expected_version: number;
  change_reason: string;
  notifications_enabled?: boolean;
  in_app_enabled?: boolean;
  email_enabled?: boolean;
};

export function getWorkspaceNotificationPolicy(
  workspaceId: number,
): Promise<WorkspaceNotificationPolicyResponse> {
  return apiFetch<WorkspaceNotificationPolicyResponse>(
    `/workspaces/${workspaceId}/settings/v2/notifications`,
    { cache: "no-store" },
  );
}

export function updateWorkspaceNotificationPolicy(
  workspaceId: number,
  payload: WorkspaceNotificationPolicyUpdate,
): Promise<WorkspaceNotificationPolicyResponse> {
  return apiFetch<WorkspaceNotificationPolicyResponse>(
    `/workspaces/${workspaceId}/settings/v2/notifications`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}


export type WorkspacePublicTrustPreferenceFlags = {
  public_profile_publication_enabled: boolean;
  public_report_publication_enabled: boolean;
  recipient_file_distribution_enabled: boolean;
  public_artifact_verification_enabled: boolean;
};

export type WorkspacePublicTrustPreferencesResponse = {
  workspace_id: number;
  preferences: WorkspacePublicTrustPreferenceFlags;
  updated_at: string | null;
  source: "workspace_preferences" | "safe_system_defaults";
  permissions: { manage: boolean };
  safety_controls: {
    independent_publication_approval_required: true;
    immutable_disclosure_snapshot_required: true;
    automatic_publication_enabled: false;
  };
};

export type WorkspacePublicTrustPreferencesUpdate = {
  expected_preferences_updated_at: string | null;
  change_reason: string;
} & Partial<WorkspacePublicTrustPreferenceFlags>;

export function getWorkspacePublicTrustPreferences(
  workspaceId: number,
): Promise<WorkspacePublicTrustPreferencesResponse> {
  return apiFetch<WorkspacePublicTrustPreferencesResponse>(
    `/workspaces/${workspaceId}/settings/v2/public-trust-preferences`,
    { cache: "no-store" },
  );
}

export function updateWorkspacePublicTrustPreferences(
  workspaceId: number,
  payload: WorkspacePublicTrustPreferencesUpdate,
): Promise<WorkspacePublicTrustPreferencesResponse> {
  return apiFetch<WorkspacePublicTrustPreferencesResponse>(
    `/workspaces/${workspaceId}/settings/v2/public-trust-preferences`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}

/* Workspace Lifecycle V2 — calls the canonical lifecycle routes; no parallel API. */
export type WorkspaceLifecycleOperationalState = "ACTIVE" | "SUSPENDED" | "QUARANTINED" | "DECOMMISSIONED";
export type WorkspaceLifecycleRequestType = "SUSPEND" | "RESTORE" | "QUARANTINE" | "RELEASE_QUARANTINE" | "DISPOSITION";
export type WorkspaceLifecycleRequestStatus = "REQUESTED" | "ASSESSED" | "REVIEW_REQUIRED" | "BLOCKED" | "APPROVED" | "REJECTED" | "EXECUTED";
export type WorkspaceLifecycleAssessmentOutcome = "READY" | "BLOCKED" | "REVIEW_REQUIRED";

export type WorkspaceLifecycleState = {
  workspace_id: number;
  operational_state: WorkspaceLifecycleOperationalState;
  state_version: number;
  last_reason_code: string | null;
  last_reason_text: string | null;
  last_actor_user_id: number | null;
  created_at: string | null;
  updated_at: string | null;
};

export type WorkspaceLifecycleEvent = {
  event_id: string;
  workspace_id: number;
  state_version: number;
  event_type: string;
  from_state: WorkspaceLifecycleOperationalState | null;
  to_state: WorkspaceLifecycleOperationalState | null;
  actor_kind: string;
  actor_user_id: number | null;
  reason_code: string;
  reason_text: string;
  metadata_json: Record<string, unknown> | string | null;
  created_at: string | null;
};

export type WorkspaceLifecycleRequestSummary = {
  request_id: string;
  workspace_id: number;
  request_type: WorkspaceLifecycleRequestType;
  status: WorkspaceLifecycleRequestStatus;
  expected_state_version: number;
  reason_code: string;
  reason_text: string;
  requested_by_user_id: number;
  security_alert_id: number | null;
  created_at: string | null;
  updated_at: string | null;
  assessed_at: string | null;
  approved_at: string | null;
  executed_at: string | null;
};

export type WorkspaceLifecycleAssessment = {
  assessment_id: string;
  assessment_number: number;
  outcome: WorkspaceLifecycleAssessmentOutcome;
  details_json: Record<string, unknown> | string | null;
  assessed_by_user_id: number;
  created_at: string | null;
};

export type WorkspaceLifecycleApproval = {
  approval_id: string;
  decision: "APPROVED" | "REJECTED";
  approver_user_id: number;
  reason_text: string;
  created_at: string | null;
  dependency_assessment_id?: string | null;
  dependency_snapshot_sha256?: string | null;
  approved_state_version?: number | null;
};

export type WorkspaceLifecycleRequestDetail = {
  request: WorkspaceLifecycleRequestSummary;
  assessments: WorkspaceLifecycleAssessment[];
  approvals: WorkspaceLifecycleApproval[];
};

export type WorkspaceLifecycleEventPage = {
  workspace_id: number;
  events: WorkspaceLifecycleEvent[];
  returned_count: number;
  limit: number;
};

export type WorkspaceLifecycleRequestPage = {
  workspace_id: number;
  requests: WorkspaceLifecycleRequestSummary[];
  returned_count: number;
};

export type WorkspaceLifecycleCreateRequest = {
  request_type: WorkspaceLifecycleRequestType;
  expected_state_version: number;
  reason_code: string;
  reason_text: string;
  idempotency_key: string;
  security_alert_id?: number | null;
};

export type WorkspaceLifecycleDecision = {
  decision: "APPROVED" | "REJECTED";
  reason_text: string;
};

export type WorkspaceLifecycleReason = {
  reason_text: string;
};

export type WorkspaceLifecycleOperationResult = {
  request_id?: string;
  status?: WorkspaceLifecycleRequestStatus;
  [key: string]: unknown;
};

export function getWorkspaceLifecycleStatus(workspaceId: number): Promise<WorkspaceLifecycleState> {
  return apiFetch<WorkspaceLifecycleState>(`/workspaces/${workspaceId}/lifecycle`, { cache: "no-store" });
}

export function getWorkspaceLifecycleEvents(workspaceId: number): Promise<WorkspaceLifecycleEventPage> {
  return apiFetch<WorkspaceLifecycleEventPage>(`/workspaces/${workspaceId}/lifecycle/events`, { cache: "no-store" });
}

export function getWorkspaceLifecycleRequests(workspaceId: number): Promise<WorkspaceLifecycleRequestPage> {
  return apiFetch<WorkspaceLifecycleRequestPage>(`/workspaces/${workspaceId}/lifecycle/requests`, { cache: "no-store" });
}

export function getWorkspaceLifecycleRequest(workspaceId: number, requestId: string): Promise<WorkspaceLifecycleRequestDetail> {
  return apiFetch<WorkspaceLifecycleRequestDetail>(`/workspaces/${workspaceId}/lifecycle/requests/${encodeURIComponent(requestId)}`, { cache: "no-store" });
}

export function createWorkspaceLifecycleRequest(workspaceId: number, payload: WorkspaceLifecycleCreateRequest): Promise<WorkspaceLifecycleOperationResult> {
  return apiFetch<WorkspaceLifecycleOperationResult>(`/workspaces/${workspaceId}/lifecycle/requests`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function assessWorkspaceLifecycleRequest(workspaceId: number, requestId: string, payload: WorkspaceLifecycleReason): Promise<WorkspaceLifecycleOperationResult> {
  return apiFetch<WorkspaceLifecycleOperationResult>(`/workspaces/${workspaceId}/lifecycle/requests/${encodeURIComponent(requestId)}/assess`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function approveWorkspaceLifecycleRequest(workspaceId: number, requestId: string, payload: WorkspaceLifecycleDecision): Promise<WorkspaceLifecycleOperationResult> {
  return apiFetch<WorkspaceLifecycleOperationResult>(`/workspaces/${workspaceId}/lifecycle/requests/${encodeURIComponent(requestId)}/approve`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function rejectWorkspaceLifecycleRequest(workspaceId: number, requestId: string, payload: WorkspaceLifecycleDecision): Promise<WorkspaceLifecycleOperationResult> {
  return apiFetch<WorkspaceLifecycleOperationResult>(`/workspaces/${workspaceId}/lifecycle/requests/${encodeURIComponent(requestId)}/reject`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function executeWorkspaceLifecycleRequest(workspaceId: number, requestId: string, payload: WorkspaceLifecycleReason): Promise<WorkspaceLifecycleOperationResult> {
  return apiFetch<WorkspaceLifecycleOperationResult>(`/workspaces/${workspaceId}/lifecycle/requests/${encodeURIComponent(requestId)}/execute`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
