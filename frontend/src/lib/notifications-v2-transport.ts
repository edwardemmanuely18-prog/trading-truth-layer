import { ApiError } from "./api";
import {
  getNotificationUpdates,
  openNotificationEventStream,
  type NotificationTransportEvent,
} from "./notifications-v2-api";
import {
  readNotificationSseStream,
  type NotificationSseMessage,
} from "./notifications-v2-sse";

export type NotificationTransportState = "connecting" | "live" | "polling" | "stopped";

export type NotificationTransportCallbacks = {
  onNotification: (event: NotificationTransportEvent) => void;
  onUnreadCount?: (count: number) => void;
  onState?: (state: NotificationTransportState) => void;
  onAuthorizationFailure?: (status: 401 | 403) => void;
  onError?: (error: Error) => void;
};

export type NotificationTransportOptions = {
  fallbackWindowMs?: number;
  pollIntervalMs?: number;
  reconnectBaseDelayMs?: number;
  reconnectMaxDelayMs?: number;
};

function isAuthorizationFailure(error: unknown): error is ApiError {
  return error instanceof ApiError && (error.status === 401 || error.status === 403);
}

function abortableDelay(milliseconds: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return Promise.resolve();
  return new Promise((resolve) => {
    const finish = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      resolve();
    };
    const timer = setTimeout(finish, milliseconds);
    signal.addEventListener("abort", finish, { once: true });
  });
}

/**
 * Run one workspace's authenticated notification transport.
 *
 * The initial poll establishes the recipient's current durable watermark. New
 * notifications then arrive through short-lived SSE connections. When SSE is
 * unavailable, the same cursor is advanced through the authorized polling API.
 * Callers must abort the supplied signal on workspace change or unmount.
 */
export async function runNotificationTransport(
  workspaceId: number,
  signal: AbortSignal,
  callbacks: NotificationTransportCallbacks,
  options: NotificationTransportOptions = {},
): Promise<void> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
    throw new TypeError("A positive workspace ID is required for notification transport.");
  }

  const fallbackWindowMs = Math.max(5_000, options.fallbackWindowMs ?? 20_000);
  const pollIntervalMs = Math.max(1_000, options.pollIntervalMs ?? 3_000);
  const reconnectBaseDelayMs = Math.max(250, options.reconnectBaseDelayMs ?? 1_000);
  const reconnectMaxDelayMs = Math.max(reconnectBaseDelayMs, options.reconnectMaxDelayMs ?? 15_000);
  let cursor: string | null = null;
  let reconnectAttempt = 0;
  const seenNotificationIds = new Set<string>();

  const setState = (state: NotificationTransportState) => callbacks.onState?.(state);
  const notifyOnce = (event: NotificationTransportEvent) => {
    if (!event.notification_id || seenNotificationIds.has(event.notification_id)) return;
    seenNotificationIds.add(event.notification_id);
    if (seenNotificationIds.size > 2048) {
      const oldest = seenNotificationIds.values().next().value;
      if (oldest) seenNotificationIds.delete(oldest);
    }
    callbacks.onNotification(event);
  };

  const applySseMessage = (message: NotificationSseMessage) => {
    if (message.type === "ready") {
      if (message.cursor) cursor = message.cursor;
      return;
    }
    cursor = message.cursor;
    notifyOnce({ notification_id: message.notification_id, created_at: message.created_at });
  };

  const pollOnce = async (): Promise<boolean> => {
    const page = await getNotificationUpdates(workspaceId, cursor, signal);
    if (signal.aborted) return false;
    cursor = page.cursor || cursor;
    callbacks.onUnreadCount?.(page.unread_count);
    for (const event of page.events) notifyOnce(event);
    return page.has_more;
  };

  try {
    setState("connecting");
    const baseline = await getNotificationUpdates(workspaceId, null, signal);
    if (signal.aborted) {
      setState("stopped");
      return;
    }
    cursor = baseline.cursor;
    callbacks.onUnreadCount?.(baseline.unread_count);
  } catch (error) {
    if (signal.aborted) {
      setState("stopped");
      return;
    }
    if (isAuthorizationFailure(error)) {
      callbacks.onAuthorizationFailure?.(error.status as 401 | 403);
      setState("stopped");
      return;
    }
    callbacks.onError?.(error instanceof Error ? error : new Error("Notification transport bootstrap failed."));
  }

  while (!signal.aborted) {
    try {
      setState("connecting");
      const response = await openNotificationEventStream(workspaceId, cursor, signal);
      if (response.status === 401 || response.status === 403) {
        callbacks.onAuthorizationFailure?.(response.status);
        setState("stopped");
        return;
      }
      if (!response.ok) throw new Error(`Notification stream returned HTTP ${response.status}.`);

      setState("live");
      const connectedAt = Date.now();
      await readNotificationSseStream(response, applySseMessage, signal);
      if (signal.aborted) break;
      const connectionDuration = Date.now() - connectedAt;
      // The server intentionally bounds each stream to 55 seconds. An early
      // clean EOF is treated as a transport failure to avoid a tight reconnect loop.
      if (connectionDuration < 45_000) {
        throw new Error("Notification stream ended before its expected bounded lifetime.");
      }
      reconnectAttempt = 0;
      if (!signal.aborted) await abortableDelay(500, signal);
    } catch (error) {
      if (signal.aborted) break;
      if (isAuthorizationFailure(error)) {
        callbacks.onAuthorizationFailure?.(error.status as 401 | 403);
        setState("stopped");
        return;
      }
      callbacks.onError?.(error instanceof Error ? error : new Error("Notification stream disconnected."));
      setState("polling");

      const fallbackUntil = Date.now() + fallbackWindowMs;
      let pollingFailed = false;
      while (!signal.aborted && Date.now() < fallbackUntil) {
        try {
          const hasMore = await pollOnce();
          if (signal.aborted) break;
          if (!hasMore) await abortableDelay(pollIntervalMs, signal);
        } catch (pollError) {
          if (signal.aborted) break;
          if (isAuthorizationFailure(pollError)) {
            callbacks.onAuthorizationFailure?.(pollError.status as 401 | 403);
            setState("stopped");
            return;
          }
          callbacks.onError?.(pollError instanceof Error ? pollError : new Error("Notification polling fallback failed."));
          pollingFailed = true;
          break;
        }
      }

      if (signal.aborted) break;
      reconnectAttempt += 1;
      const delay = Math.min(reconnectMaxDelayMs, reconnectBaseDelayMs * (2 ** Math.min(reconnectAttempt - 1, 8)));
      if (pollingFailed) setState("connecting");
      await abortableDelay(delay, signal);
    }
  }

  setState("stopped");
}
