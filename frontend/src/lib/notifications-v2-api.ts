import { apiFetch, browserFetch } from "./api";

export type NotificationInboxFilter = "ALL" | "UNREAD" | "READ" | "ARCHIVED";
export type NotificationRecipientState = "UNREAD" | "READ" | "ARCHIVED";
export type NotificationSeverity = "INFO" | "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";

export type NotificationInboxItem = {
  notification_id: string;
  source_domain: string;
  source_event_type: string;
  source_entity_type: string;
  severity: NotificationSeverity | null;
  occurred_at: string;
  title_text: string;
  summary_text: string;
  recipient_state: NotificationRecipientState;
  created_at: string;
  updated_at: string;
  read_at: string | null;
  archived_at: string | null;
};

export type NotificationInboxPage = {
  workspace_id: number;
  items: NotificationInboxItem[];
  unread_count: number;
  limit: number;
  next_cursor: string | null;
};

export type NotificationInboxQuery = {
  state?: NotificationInboxFilter;
  source_domain?: string;
  severity?: NotificationSeverity;
  limit?: number;
  cursor?: string | null;
};

export type NotificationInboxStateUpdate = {
  expected_updated_at: string;
  recipient_state: NotificationRecipientState;
};

export type NotificationInboxStateResult = {
  workspace_id: number;
  notification_id: string;
  recipient_state: NotificationRecipientState;
  created_at: string;
  updated_at: string;
  read_at: string | null;
  archived_at: string | null;
};

export type NotificationPreference = {
  workspace_id: number;
  user_id: number;
  in_app_enabled: boolean;
  email_enabled: boolean;
  preference_version: number;
  updated_at: string | null;
};

export type NotificationPreferenceUpdate = {
  expected_version: number;
  in_app_enabled?: boolean;
  email_enabled?: boolean;
};

export type WorkspaceNotificationPolicy = {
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

export function getNotificationsInbox(
  workspaceId: number,
  query: NotificationInboxQuery = {},
): Promise<NotificationInboxPage> {
  const params = new URLSearchParams();
  params.set("state", query.state ?? "ALL");
  params.set("limit", String(query.limit ?? 25));
  if (query.source_domain) params.set("source_domain", query.source_domain);
  if (query.severity) params.set("severity", query.severity);
  if (query.cursor) params.set("cursor", query.cursor);
  return apiFetch<NotificationInboxPage>(
    `/workspaces/${workspaceId}/notifications/v2/inbox?${params.toString()}`,
    { cache: "no-store" },
  );
}

export function updateNotificationsInboxItem(
  workspaceId: number,
  notificationId: string,
  payload: NotificationInboxStateUpdate,
): Promise<NotificationInboxStateResult> {
  return apiFetch<NotificationInboxStateResult>(
    `/workspaces/${workspaceId}/notifications/v2/inbox/${encodeURIComponent(notificationId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}

export function getNotificationPreferences(workspaceId: number): Promise<NotificationPreference> {
  return apiFetch<NotificationPreference>(
    `/workspaces/${workspaceId}/notifications/v2/preferences`,
    { cache: "no-store" },
  );
}

export function updateNotificationPreferences(
  workspaceId: number,
  payload: NotificationPreferenceUpdate,
): Promise<NotificationPreference> {
  return apiFetch<NotificationPreference>(
    `/workspaces/${workspaceId}/notifications/v2/preferences`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}

export function getWorkspaceNotificationPolicy(workspaceId: number): Promise<WorkspaceNotificationPolicy> {
  return apiFetch<WorkspaceNotificationPolicy>(
    `/workspaces/${workspaceId}/settings/v2/notifications`,
    { cache: "no-store" },
  );
}

export function updateWorkspaceNotificationPolicy(
  workspaceId: number,
  payload: WorkspaceNotificationPolicyUpdate,
): Promise<WorkspaceNotificationPolicy> {
  return apiFetch<WorkspaceNotificationPolicy>(
    `/workspaces/${workspaceId}/settings/v2/notifications`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}

export type NotificationTransportEvent = {
  notification_id: string;
  created_at: string;
};

export type NotificationUpdatesPage = {
  workspace_id: number;
  events: NotificationTransportEvent[];
  unread_count: number;
  cursor: string;
  has_more: boolean;
};

export function getNotificationInboxItem(
  workspaceId: number,
  notificationId: string,
): Promise<NotificationInboxItem> {
  return apiFetch<NotificationInboxItem>(
    `/workspaces/${workspaceId}/notifications/v2/inbox/${encodeURIComponent(notificationId)}`,
    { cache: "no-store" },
  );
}

export function getNotificationUpdates(
  workspaceId: number,
  cursor?: string | null,
  signal?: AbortSignal,
): Promise<NotificationUpdatesPage> {
  const params = new URLSearchParams();
  params.set("limit", "100");
  if (cursor) params.set("cursor", cursor);
  return apiFetch<NotificationUpdatesPage>(
    `/workspaces/${workspaceId}/notifications/v2/updates?${params.toString()}`,
    { cache: "no-store", signal },
  );
}

export function openNotificationEventStream(
  workspaceId: number,
  cursor: string | null,
  signal: AbortSignal,
): Promise<Response> {
  const headers = new Headers({ Accept: "text/event-stream" });
  if (cursor) headers.set("Last-Event-ID", cursor);
  return browserFetch(`/api/workspaces/${workspaceId}/notifications/v2/stream`, {
    method: "GET",
    headers,
    credentials: "same-origin",
    cache: "no-store",
    signal,
  });
}



/**
 * Publish a server-returned unread count to the workspace notification runtime.
 * This event carries no notification content and is scoped to one workspace.
 */
export function publishNotificationUnreadCount(workspaceId: number, unreadCount: number): void {
  if (typeof window === "undefined") return;
  if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) return;
  if (!Number.isFinite(unreadCount) || unreadCount < 0) return;
  window.dispatchEvent(new CustomEvent("ttl:notifications-unread-count", {
    detail: { workspaceId, unreadCount: Math.floor(unreadCount) },
  }));
}
