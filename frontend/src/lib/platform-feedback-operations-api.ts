import { apiFetch } from "./api";

export type FeedbackOperationsQueueKey =
  | "all"
  | "new"
  | "triage"
  | "under-review"
  | "investigation"
  | "awaiting-submitter"
  | "action-tracking"
  | "resolved"
  | "unassigned"
  | "priority";

export type FeedbackOperationsOverview = {
  total: number;
  by_status: Record<string, number>;
  unassigned: number;
  priority_open: number;
};

export type FeedbackOperationsQueueItem = {
  feedback_id: string;
  workspace_id: number;
  public_reference: string;
  feedback_type_code: string;
  sentiment_code: string;
  product_area_code: string;
  title: string;
  workflow_status: string;
  user_reported_impact: string | null;
  internal_severity: string | null;
  internal_priority: string | null;
  assigned_user_id: number | null;
  assigned_team_code: string | null;
  row_version: number;
  created_at: string;
  updated_at: string;
};

export type FeedbackOperationsItem = FeedbackOperationsQueueItem & {
  submitter_user_id: number;
  description: string;
  form_display_name: string | null;
  form_answers: Record<string, string>;
  form_answer_labels: Record<string, string>;
  expected_outcome: string | null;
  actual_outcome: string | null;
  reproduction_steps: string | null;
  frequency_code: string | null;
  user_impact: string | null;
  visibility: string;
  route_key: string;
  release_identifier: string | null;
  customer_status_label: string;
  customer_status_summary: string | null;
  customer_decision_code: string | null;
  customer_decision_rationale: string | null;
  decision_visibility: string;
  assignments: Array<{
    assignment_id: string;
    assigned_user_id: number | null;
    assigned_team_code: string | null;
    assigned_by_user_id: number;
    assignment_reason: string;
    effective_from: string;
    effective_to: string | null;
  }>;
  decisions: Array<{
    decision_id: string;
    decision_code: string;
    internal_rationale: string;
    customer_rationale: string | null;
    customer_visible: boolean;
    decided_by_user_id: number;
    decision_version: number;
    created_at: string;
  }>;
  messages: Array<{
    message_id: string;
    author_kind: string;
    visibility_class: string;
    body_text: string;
    created_at: string;
  }>;
  can_read_improvement_links?: boolean;
  can_manage_improvement_links?: boolean;
  improvement_links?: Array<{
    link_id: string;
    link_kind: string;
    target_system: string;
    target_reference: string;
    target_uri: string | null;
    link_status: "ACTIVE" | "RETIRED";
    created_at: string;
    retired_at: string | null;
  }>;
  events: Array<{
    event_id: string;
    event_code: string;
    actor_kind: string;
    from_status: string | null;
    to_status: string | null;
    visibility_class: string;
    safe_metadata: Record<string, unknown>;
    occurred_at: string;
  }>;
};

const ROOT = "/platform/feedback/v1";
const itemUrl = (feedbackId: string) => ROOT + "/items/" + encodeURIComponent(feedbackId);

export const getFeedbackOperationsOverview = () =>
  apiFetch<FeedbackOperationsOverview>(ROOT + "/overview", { method: "GET", cache: "no-store" });

export const listFeedbackOperationsQueue = (queue: FeedbackOperationsQueueKey, limit = 75) =>
  apiFetch<FeedbackOperationsQueueItem[]>(
    ROOT + "/queues/" + encodeURIComponent(queue) + "?limit=" + String(limit),
    { method: "GET", cache: "no-store" },
  );

export const getFeedbackOperationsItem = (feedbackId: string) =>
  apiFetch<FeedbackOperationsItem>(itemUrl(feedbackId), { method: "GET", cache: "no-store" });

export const updateFeedbackOperationsTriage = (
  feedbackId: string,
  payload: { expected_row_version: number; internal_priority: string | null; internal_severity: string | null },
) => apiFetch<FeedbackOperationsItem>(itemUrl(feedbackId) + "/triage", {
  method: "PATCH", body: JSON.stringify(payload),
});

export const assignFeedbackOperationsItem = (
  feedbackId: string,
  payload: { expected_row_version: number; assigned_user_id: number | null; assigned_team_code: string | null; assignment_reason: string },
) => apiFetch<FeedbackOperationsItem>(itemUrl(feedbackId) + "/assignment", {
  method: "PUT", body: JSON.stringify(payload),
});

export const addFeedbackOperationsInternalNote = (
  feedbackId: string,
  payload: { expected_row_version: number; note: string },
) => apiFetch<FeedbackOperationsItem>(itemUrl(feedbackId) + "/internal-notes", {
  method: "POST", body: JSON.stringify(payload),
});

export const sendFeedbackOperationsResponse = (
  feedbackId: string,
  payload: { expected_row_version: number; body_text: string },
) => apiFetch<{ message_id: string; body_text: string; row_version: number }>(
  itemUrl(feedbackId) + "/responses",
  { method: "POST", body: JSON.stringify(payload) },
);

export const recordFeedbackOperationsDecision = (
  feedbackId: string,
  payload: {
    expected_row_version: number;
    decision_code: string;
    internal_rationale: string;
    customer_visible: boolean;
    customer_rationale: string | null;
  },
) => apiFetch<FeedbackOperationsItem>(itemUrl(feedbackId) + "/decisions", {
  method: "POST", body: JSON.stringify(payload),
});

export const transitionFeedbackOperationsItem = (
  feedbackId: string,
  payload: {
    expected_row_version: number;
    to_status: string;
    customer_visible: boolean;
    customer_summary: string | null;
    internal_reason: string;
  },
) => apiFetch<FeedbackOperationsItem>(itemUrl(feedbackId) + "/transitions", {
  method: "POST", body: JSON.stringify(payload),
});

export const createFeedbackImprovementLink = (
  feedbackId: string,
  payload: {
    expected_row_version: number;
    link_kind: string;
    target_system: string;
    target_reference: string;
    target_uri: string | null;
  },
) => apiFetch<FeedbackProductImprovementLink>(
  itemUrl(feedbackId) + "/improvement-links",
  { method: "POST", body: JSON.stringify(payload) },
);

export const retireFeedbackImprovementLink = (
  feedbackId: string,
  linkId: string,
  expectedRowVersion: number,
) => apiFetch<FeedbackProductImprovementLink>(
  itemUrl(feedbackId) + "/improvement-links/" + encodeURIComponent(linkId)
    + "/retire?expected_row_version=" + String(expectedRowVersion),
  { method: "POST" },
);

export type FeedbackProductImprovementLink = {
  link_id: string;
  feedback_id: string;
  link_kind: string;
  target_system: string;
  target_reference: string;
  target_uri: string | null;
  link_status: "ACTIVE" | "RETIRED";
  created_at: string;
  retired_at: string | null;
};
