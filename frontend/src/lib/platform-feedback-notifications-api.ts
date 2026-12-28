import { apiFetch } from "@/lib/api";

export type PlatformFeedbackNotificationState = "UNREAD" | "READ" | "ARCHIVED";

export type PlatformFeedbackNotification = {
  notification_id: string;
  source_domain: "feedback_centre";
  source_event_type: "FEEDBACK_SUBMITTED";
  severity: "INFO" | "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  occurred_at: string;
  title_text: string;
  summary_text: string;
  recipient_state: PlatformFeedbackNotificationState;
  created_at: string;
  updated_at: string;
  read_at: string | null;
  archived_at: string | null;
};

export type PlatformFeedbackNotificationPage = {
  items: PlatformFeedbackNotification[];
  unread_count: number;
  limit: number;
};

export async function getPlatformFeedbackNotifications(
  limit = 8,
): Promise<PlatformFeedbackNotificationPage> {
  return apiFetch<PlatformFeedbackNotificationPage>(
    `/platform/feedback/v1/notifications?limit=${Math.max(1, Math.min(25, Math.floor(limit)))}`,
    { cache: "no-store" },
  );
}

export async function updatePlatformFeedbackNotification(
  notificationId: string,
  payload: {
    expected_updated_at: string;
    recipient_state: PlatformFeedbackNotificationState;
  },
): Promise<PlatformFeedbackNotification> {
  return apiFetch<PlatformFeedbackNotification>(
    `/platform/feedback/v1/notifications/${encodeURIComponent(notificationId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}
