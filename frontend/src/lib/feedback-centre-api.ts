import { apiFetch } from "./api";

export type FeedbackOption = { code: string; display_name: string };
export type FeedbackField = {
  key: string;
  label: string;
  field_type: string;
  required: boolean;
  max_length?: number;
  help_text?: string;
  default?: string | boolean;
  visible_for?: string[];
  options?: Array<string | FeedbackOption>;
};
export type FeedbackForm = { type_code: string; display_name: string; description: string; fields: FeedbackField[] };
export type FeedbackCatalogue = {
  version: string;
  common_fields: FeedbackField[];
  forms: FeedbackForm[];
  categories: { TYPE: FeedbackOption[]; SENTIMENT: FeedbackOption[]; PRODUCT_AREA: FeedbackOption[]; FREQUENCY: FeedbackOption[] };
  attachments: { enabled: boolean; state: string; instruction?: string };
  security_privacy?: { ordinary_intake_available: boolean; instruction: string };
};
export type FeedbackMessage = {
  message_id: string;
  author_kind: "CUSTOMER" | "TTL_STAFF" | "SYSTEM";
  body_text: string;
  created_at: string;
};
export type FeedbackTimelineEvent = {
  event_id: string;
  event_code: "SUBMITTED" | "WITHDRAWAL_REQUESTED" | "STATUS_UPDATED" | "RESOLVED" | "CLOSED" | "DECISION_PUBLISHED";
  occurred_at: string;
};
export type FeedbackAttachment = {
  attachment_id: string;
  filename: string;
  media_type: string;
  byte_length: number;
  scan_status: "CLEAN";
  scanned_at: string;
  retention_expires_at: string | null;
  download_path: string;
};
export type FeedbackItem = {
  feedback_id: string;
  workspace_id: number;
  public_reference: string;
  feedback_type_code: string;
  sentiment_code: string;
  product_area_code: string;
  title: string;
  description: string;
  expected_outcome: string | null;
  actual_outcome: string | null;
  reproduction_steps: string | null;
  frequency_code: string | null;
  user_impact: string | null;
  form_version: string;
  form_answers: Record<string, string>;
  visibility: "PRIVATE" | "WORKSPACE_SHARED";
  customer_status_label: string;
  customer_status_summary: string | null;
  customer_reply_allowed: boolean;
  customer_decision_code: string | null;
  customer_decision_rationale: string | null;
  created_at: string;
  updated_at: string;
  row_version: number;
  messages: FeedbackMessage[];
  timeline_events: FeedbackTimelineEvent[];
  attachments: FeedbackAttachment[];
};
export type FeedbackList = { items: FeedbackItem[]; limit: number; total_count: number; next_cursor: string | null };
export type FeedbackListFilters = {
  status?: string;
  feedback_type_code?: string;
  product_area_code?: string;
  search?: string;
  sort_by?: "created_at" | "updated_at";
};
export type FeedbackOverview = {
  total_submissions: number;
  received: number;
  under_review: number;
  action_tracking: number;
  awaiting_customer: number;
  resolved: number;
  closed: number;
  status_counts: Record<string, number>;
};
export type FeedbackPayload = {
  feedback_type_code: string;
  sentiment_code: string;
  product_area_code: string;
  title: string;
  description: string;
  expected_outcome: string | null;
  actual_outcome: string | null;
  reproduction_steps: string | null;
  frequency_code: string | null;
  user_reported_impact: string | null;
  user_impact: string | null;
  visibility: "PRIVATE" | "WORKSPACE_SHARED";
  allow_contact: boolean;
  contact_channel: "IN_APP";
  route_key: "feedback.centre";
  form_answers: Record<string, string>;
};
function feedbackBase(workspaceId: number) {
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) throw new Error("A valid workspace ID is required.");
  return "/workspaces/" + workspaceId + "/feedback/v1";
}
export function getFeedbackCatalogue(workspaceId: number) {
  return apiFetch<FeedbackCatalogue>(feedbackBase(workspaceId) + "/forms", { method: "GET", cache: "no-store" });
}
export type FeedbackListFilters = {
  status?: string;
  feedback_type_code?: string;
  product_area_code?: string;
  search?: string;
  sort_by?: "created_at" | "updated_at";
};
export type FeedbackOverview = {
  total_submissions: number;
  under_review: number;
  awaiting_customer: number;
  resolved: number;
  closed: number;
  status_counts: Record<string, number>;
};
export function getFeedbackOverview(workspaceId: number) {
  return apiFetch<FeedbackOverview>(feedbackBase(workspaceId) + "/overview", { method: "GET", cache: "no-store" });
}
export function listFeedback(workspaceId: number, cursor?: string | null, limit = 25, filters: FeedbackListFilters = {}) {
  const query = new URLSearchParams({ limit: String(limit) });
  if (cursor) query.set("cursor", cursor);
  if (filters.status) query.set("status", filters.status);
  if (filters.feedback_type_code) query.set("feedback_type_code", filters.feedback_type_code);
  if (filters.product_area_code) query.set("product_area_code", filters.product_area_code);
  if (filters.search?.trim()) query.set("search", filters.search.trim());
  if (filters.sort_by) query.set("sort_by", filters.sort_by);
  return apiFetch<FeedbackList>(feedbackBase(workspaceId) + "/items?" + query.toString(), { method: "GET", cache: "no-store" });
}
export function getFeedback(workspaceId: number, feedbackId: string) {
  return apiFetch<FeedbackItem>(feedbackBase(workspaceId) + "/items/" + encodeURIComponent(feedbackId), { method: "GET", cache: "no-store" });
}
export function submitFeedback(workspaceId: number, payload: FeedbackPayload, version: string, idempotencyKey: string) {
  return apiFetch<{ feedback_id: string; public_reference: string; workflow_status: string; duplicate_request: boolean }>(
    feedbackBase(workspaceId) + "/items",
    { method: "POST", headers: { "Idempotency-Key": idempotencyKey, "Feedback-Form-Version": version }, body: JSON.stringify(payload) },
  );
}
export function replyToFeedback(workspaceId: number, feedbackId: string, bodyText: string) {
  return apiFetch<{ message_id: string }>(
    feedbackBase(workspaceId) + "/items/" + encodeURIComponent(feedbackId) + "/messages",
    { method: "POST", body: JSON.stringify({ body_text: bodyText }) },
  );
}
export type FeedbackWithdrawalResponse = {
  feedback_id: string;
  event_id: string;
  workflow_status: string;
  withdrawal_requested: boolean;
  duplicate_request: boolean;
  requested_at: string;
};

export function withdrawFeedback(workspaceId: number, feedbackId: string) {
  return apiFetch<FeedbackWithdrawalResponse>(
    feedbackBase(workspaceId) + "/items/" + encodeURIComponent(feedbackId) + "/withdraw",
    { method: "POST" },
  );
}

export type FeedbackSatisfaction = {
  feedback_id: string;
  eligible: boolean;
  submitted: boolean;
  rating: number | null;
  is_helpful: boolean | null;
  comment: string | null;
  submitted_at: string | null;
};
export function getFeedbackSatisfaction(workspaceId: number, feedbackId: string) {
  return apiFetch<FeedbackSatisfaction>(
    feedbackBase(workspaceId) + "/items/" + encodeURIComponent(feedbackId) + "/satisfaction",
    { method: "GET", cache: "no-store" },
  );
}
export function submitFeedbackSatisfaction(
  workspaceId: number,
  feedbackId: string,
  payload: { rating: number; is_helpful: boolean | null; comment: string | null },
  idempotencyKey: string,
) {
  return apiFetch<FeedbackSatisfaction>(
    feedbackBase(workspaceId) + "/items/" + encodeURIComponent(feedbackId) + "/satisfaction",
    { method: "POST", headers: { "Idempotency-Key": idempotencyKey }, body: JSON.stringify(payload) },
  );
}
