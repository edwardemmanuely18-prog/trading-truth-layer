"use client";

import Link from "next/link";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type FocusEvent as ReactFocusEvent,
  type ReactNode,
} from "react";
import { ArrowRight, Bell, X } from "lucide-react";
import {
  getNotificationInboxItem,
  getNotificationsInbox,
  publishNotificationUnreadCount,
  type NotificationInboxItem,
  type NotificationTransportEvent,
} from "../../lib/notifications-v2-api";
import { formatNotificationUtcTimestamp } from "../../lib/notifications-v2-time";
import {
  chooseNotificationToastOwner,
  MAX_VISIBLE_NOTIFICATION_TOASTS,
  normalizeNotificationUnreadCount,
  NOTIFICATION_TOAST_AUTO_DISMISS_MS,
  shouldShowNotificationToast,
} from "../../lib/notifications-v2-runtime-contracts";
import {
  runNotificationTransport,
  type NotificationTransportState,
} from "../../lib/notifications-v2-transport";

type NotificationRuntimeValue = {
  unreadCount: number;
  transportState: NotificationTransportState;
};

type NotificationToastRecord = {
  item: NotificationInboxItem;
};

type CandidateRecord = {
  event: NotificationTransportEvent;
  claims: Map<string, boolean>;
  timer: number | null;
};

type NotificationChannelMessage =
  | { type: "unread-count"; workspaceId: number; unreadCount: number }
  | {
      type: "notification-candidate";
      workspaceId: number;
      tabId: string;
      visible: boolean;
      event: NotificationTransportEvent;
    };

const defaultRuntimeValue: NotificationRuntimeValue = {
  unreadCount: 0,
  transportState: "stopped",
};
const NotificationRuntimeContext = createContext<NotificationRuntimeValue>(defaultRuntimeValue);

export function useNotificationRuntime(): NotificationRuntimeValue {
  return useContext(NotificationRuntimeContext);
}

function makeTabId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function isTransportEvent(value: unknown): value is NotificationTransportEvent {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Record<string, unknown>;
  return typeof candidate.notification_id === "string" &&
    candidate.notification_id.length > 0 &&
    typeof candidate.created_at === "string";
}

function friendlyToken(value: string): string {
  return value.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function toastTone(severity: NotificationInboxItem["severity"]): string {
  switch (severity) {
    case "CRITICAL": return "border-rose-300 bg-rose-50 text-rose-950";
    case "HIGH": return "border-orange-300 bg-orange-50 text-orange-950";
    case "MEDIUM": return "border-amber-300 bg-amber-50 text-amber-950";
    case "LOW": return "border-sky-300 bg-sky-50 text-sky-950";
    case "INFO": return "border-slate-300 bg-white text-slate-950";
    default: return "border-slate-200 bg-white text-slate-950";
  }
}

function NotificationToast({
  item,
  workspaceId,
  onDismiss,
}: {
  item: NotificationInboxItem;
  workspaceId: number;
  onDismiss: (notificationId: string) => void;
}) {
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    if (paused) return;
    const timer = window.setTimeout(
      () => onDismiss(item.notification_id),
      NOTIFICATION_TOAST_AUTO_DISMISS_MS,
    );
    return () => window.clearTimeout(timer);
  }, [item.notification_id, onDismiss, paused]);

  const isUrgent = item.severity === "HIGH" || item.severity === "CRITICAL";

  return (
    <article
      role={item.severity === "CRITICAL" ? "alert" : "status"}
      aria-label={`${item.severity ? `${item.severity} ` : ""}notification: ${item.title_text}`}
      className={`pointer-events-auto rounded-2xl border p-4 shadow-xl shadow-slate-950/10 transition motion-reduce:transition-none ${toastTone(item.severity)}`}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocusCapture={() => setPaused(true)}
      onBlurCapture={(event: ReactFocusEvent<HTMLElement>) => {
        const nextTarget = event.relatedTarget;
        if (!nextTarget || !event.currentTarget.contains(nextTarget as Node)) setPaused(false);
      }}
    >
      <div className="flex items-start gap-3">
        <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl border border-current/15 bg-white/70">
          <Bell size={15} aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2 text-[9px] font-bold uppercase tracking-[0.14em] opacity-75">
            <span>{friendlyToken(item.source_domain)}</span>
            {item.severity ? <span>{item.severity}</span> : null}
            {isUrgent ? <span className="rounded-full border border-current/25 px-1.5 py-0.5">Priority notice</span> : null}
          </div>
          <h2 className="mt-1.5 text-sm font-bold leading-5">{item.title_text}</h2>
          <p className="mt-1.5 max-h-16 overflow-hidden whitespace-pre-wrap break-words text-xs leading-5 opacity-80">
            {item.summary_text}
          </p>
          <p className="mt-2 text-[10px] font-medium opacity-70">
            Received · {formatNotificationUtcTimestamp(item.created_at)}
          </p>
          <div className="mt-3 flex items-center gap-3">
            <Link
              href={`/workspace/${workspaceId}/notifications`}
              onClick={() => onDismiss(item.notification_id)}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-lg bg-slate-950 px-3 py-1.5 text-[10px] font-semibold text-white hover:bg-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-950"
            >
              Open Notification Center <ArrowRight size={12} aria-hidden="true" />
            </Link>
            <button
              type="button"
              onClick={() => onDismiss(item.notification_id)}
              aria-label="Dismiss notification toast without marking it read"
              title="Dismiss toast; inbox state is unchanged"
              className="inline-flex min-h-8 min-w-8 items-center justify-center rounded-lg border border-current/20 bg-white/60 hover:bg-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-950"
            >
              <X size={14} aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>
    </article>
  );
}

export default function NotificationRuntimeProvider({
  workspaceId,
  children,
}: {
  workspaceId: number;
  children: ReactNode;
}) {
  const [unreadCount, setUnreadCount] = useState(0);
  const [transportState, setTransportState] = useState<NotificationTransportState>("connecting");
  const [toasts, setToasts] = useState<NotificationToastRecord[]>([]);
  const dismissToast = useCallback((notificationId: string) => {
    // Deliberately local UI state only: dismissing a toast never marks the inbox item read.
    setToasts((current) => current.filter((toast) => toast.item.notification_id !== notificationId));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const tabId = makeTabId();
    let active = true;
    let channel: BroadcastChannel | null = null;
    const seenIds = new Set<string>();
    const pendingCandidates = new Map<string, CandidateRecord>();

    if (typeof BroadcastChannel !== "undefined") {
      try {
        channel = new BroadcastChannel(`ttl-notifications-v2-workspace-${workspaceId}`);
      } catch {
        channel = null;
      }
    }

    const applyUnreadCount = (value: unknown, broadcast: boolean) => {
      const nextCount = normalizeNotificationUnreadCount(value);
      if (!active) return;
      setUnreadCount(nextCount);
      if (broadcast && channel) {
        const message: NotificationChannelMessage = {
          type: "unread-count",
          workspaceId,
          unreadCount: nextCount,
        };
        channel.postMessage(message);
      }
    };

    const showAuthorizedToast = async (event: NotificationTransportEvent) => {
      try {
        // Event stream data contains only an ID and timestamp. Fetch content through
        // the authenticated recipient-scoped inbox item endpoint before rendering.
        const item = await getNotificationInboxItem(workspaceId, event.notification_id);
        if (!active || !shouldShowNotificationToast(item.recipient_state)) return;
        setToasts((current) => {
          if (current.some((toast) => toast.item.notification_id === item.notification_id)) return current;
          return [...current, { item }].slice(-MAX_VISIBLE_NOTIFICATION_TOASTS);
        });
      } catch {
        // A revoked membership, changed recipient state, or transient fetch failure
        // must not fall back to rendering unverified event payload data.
      }
    };

    const registerCandidate = (
      event: NotificationTransportEvent,
      sourceTabId: string,
      visible: boolean,
    ) => {
      if (!active || seenIds.has(event.notification_id)) return;
      let candidate = pendingCandidates.get(event.notification_id);
      if (!candidate) {
        candidate = { event, claims: new Map<string, boolean>(), timer: null };
        pendingCandidates.set(event.notification_id, candidate);
      }
      candidate.claims.set(sourceTabId, visible);
      if (candidate.timer !== null) return;
      candidate.timer = window.setTimeout(() => {
        pendingCandidates.delete(event.notification_id);
        seenIds.add(event.notification_id);
        if (seenIds.size > 2048) {
          const oldest = seenIds.values().next().value;
          if (oldest) seenIds.delete(oldest);
        }
        const owner = chooseNotificationToastOwner(
          Array.from(candidate!.claims.entries()).map(([id, isVisible]) => ({ tabId: id, visible: isVisible })),
        );
        if (owner === tabId && document.visibilityState === "visible") {
          void showAuthorizedToast(candidate!.event);
        }
      }, 120);
    };

    if (channel) {
      channel.onmessage = (messageEvent: MessageEvent<NotificationChannelMessage>) => {
        const message = messageEvent.data;
        if (!message || message.workspaceId !== workspaceId) return;
        if (message.type === "unread-count") {
          applyUnreadCount(message.unreadCount, false);
          return;
        }
        if (message.type === "notification-candidate" &&
          typeof message.tabId === "string" &&
          typeof message.visible === "boolean" &&
          isTransportEvent(message.event)) {
          registerCandidate(message.event, message.tabId, message.visible);
        }
      };
    }

    const publishLocalUnreadCount = (event: Event) => {
      const detail = (event as CustomEvent<{ workspaceId?: number; unreadCount?: number }>).detail;
      if (!detail || detail.workspaceId !== workspaceId) return;
      applyUnreadCount(detail.unreadCount, true);
    };
    window.addEventListener("ttl:notifications-unread-count", publishLocalUnreadCount);

    const refreshCount = async () => {
      try {
        const result = await getNotificationsInbox(workspaceId, { state: "ALL", limit: 1 });
        applyUnreadCount(result.unread_count, true);
      } catch {
        // Keep the last server-confirmed count during temporary unavailability.
      }
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") void refreshCount();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);

    void runNotificationTransport(workspaceId, controller.signal, {
      onNotification: (event) => {
        if (!isTransportEvent(event)) return;
        const visible = document.visibilityState === "visible";
        registerCandidate(event, tabId, visible);
        if (channel) {
          const message: NotificationChannelMessage = {
            type: "notification-candidate",
            workspaceId,
            tabId,
            visible,
            event,
          };
          channel.postMessage(message);
        }
      },
      onUnreadCount: (count) => applyUnreadCount(count, true),
      onState: (state) => { if (active) setTransportState(state); },
      onAuthorizationFailure: () => { if (active) setTransportState("stopped"); },
    }).catch(() => {
      if (active) setTransportState("stopped");
    });

    return () => {
      active = false;
      controller.abort();
      window.removeEventListener("ttl:notifications-unread-count", publishLocalUnreadCount);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      for (const candidate of pendingCandidates.values()) {
        if (candidate.timer !== null) window.clearTimeout(candidate.timer);
      }
      pendingCandidates.clear();
      if (channel) channel.close();
    };
  }, [workspaceId]);

  const contextValue = useMemo(
    () => ({ unreadCount, transportState }),
    [unreadCount, transportState],
  );

  return (
    <NotificationRuntimeContext.Provider value={contextValue}>
      {children}
      <div
        aria-label="Workspace notifications"
        className="pointer-events-none fixed right-3 top-20 z-[120] flex max-h-[calc(100vh-6rem)] w-[min(24rem,calc(100vw-1.5rem))] flex-col gap-3 overflow-y-auto sm:right-6 sm:top-24"
      >
        {toasts.map(({ item }) => (
          <NotificationToast
            key={item.notification_id}
            item={item}
            workspaceId={workspaceId}
            onDismiss={dismissToast}
          />
        ))}
      </div>
    </NotificationRuntimeContext.Provider>
  );
}
