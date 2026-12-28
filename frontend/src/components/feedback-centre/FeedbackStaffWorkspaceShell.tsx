"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, Check, ChevronRight, X } from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  getMyTTLStaffAccess,
  type TTLMyStaffAccess,
} from "@/lib/platform-ttl-staff-access-api";
import {
  getPlatformFeedbackNotifications,
  updatePlatformFeedbackNotification,
  type PlatformFeedbackNotification,
} from "@/lib/platform-feedback-notifications-api";

const BASE = "/internal/feedback-operations";

type StaffWorkspaceContextValue = {
  access: TTLMyStaffAccess;
  refresh: () => Promise<void>;
};

const StaffWorkspaceContext = createContext<StaffWorkspaceContextValue | null>(null);

export function useFeedbackStaffWorkspace(): StaffWorkspaceContextValue {
  const value = useContext(StaffWorkspaceContext);
  if (!value) {
    throw new Error("useFeedbackStaffWorkspace must be used inside the TTL staff workspace layout.");
  }
  return value;
}

type Props = { children: ReactNode };

type NavItem = {
  key: "overview" | "operations" | "intelligence" | "access";
  label: string;
  description: string;
  href: string;
  visible: boolean;
};

function isActivePath(pathname: string, href: string): boolean {
  return href === BASE
    ? pathname.replace(/\/$/, "") === BASE
    : pathname === href || pathname.startsWith(href + "/");
}

function AccessBlocked({ section }: { section: string }) {
  return (
    <section className="mx-auto max-w-3xl rounded-2xl border border-amber-200 bg-white p-6 shadow-sm sm:p-8">
      <div className="text-xs font-bold uppercase tracking-[0.16em] text-amber-700">Access not granted</div>
      <h1 className="mt-2 text-xl font-semibold text-slate-950">{section} is not available to this account</h1>
      <p className="mt-2 text-sm leading-6 text-slate-600">
        This section is shown only when the corresponding TTL staff capability is active.
        Request the required permission through Staff Access. An access manager must independently approve it.
      </p>
      <Link
        href={BASE + "/access"}
        className="mt-5 inline-flex rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
      >
        Open Staff Access
      </Link>
    </section>
  );
}

export default function FeedbackStaffWorkspaceShell({ children }: Props) {
  const pathname = usePathname() || BASE;
  const [access, setAccess] = useState<TTLMyStaffAccess | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const current = await getMyTTLStaffAccess();
      setAccess(current);
    } catch (cause) {
      setAccess(null);
      setError(cause instanceof Error
        ? cause.message
        : "Your verified TTL staff access could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const activeCodes = useMemo(
    () => new Set((access?.capabilities || []).filter((item) => item.active).map((item) => item.code)),
    [access],
  );
  const has = (code: string) => activeCodes.has(code);
  const isManager = has("feedback.access.manage");
  const canOpenOperations = has("feedback.triage");
  const canOpenIntelligence = has("feedback.analytics.read") || has("feedback.investigate");

  const navItems: NavItem[] = [
    {
      key: "overview",
      label: "Overview",
      description: "Your staff workspace and active permissions",
      href: BASE,
      visible: true,
    },
    {
      key: "operations",
      label: "Feedback Operations",
      description: "Incoming queue and case workflow",
      href: BASE + "/operations",
      visible: canOpenOperations,
    },
    {
      key: "intelligence",
      label: "Feedback Intelligence",
      description: "Reporting, trends and investigation insights",
      href: BASE + "/intelligence",
      visible: canOpenIntelligence,
    },
    {
      key: "access",
      label: "Staff Access",
      description: isManager ? "Requests, approvals and active grants" : "Request and track your permissions",
      href: BASE + "/access",
      visible: true,
    },
  ];

  const normalizedPath = pathname.replace(/\/$/, "") || BASE;
  let sectionAllowed = true;
  let blockedSection = "";
  if (normalizedPath === BASE + "/operations" || normalizedPath.startsWith(BASE + "/operations/")) {
    sectionAllowed = canOpenOperations;
    blockedSection = "Feedback Operations";
  } else if (normalizedPath === BASE + "/intelligence" || normalizedPath.startsWith(BASE + "/intelligence/")) {
    sectionAllowed = canOpenIntelligence;
    blockedSection = "Feedback Intelligence";
  } else if (normalizedPath === BASE + "/access" || normalizedPath.startsWith(BASE + "/access/")) {
    sectionAllowed = true;
  } else if (normalizedPath !== BASE) {
    sectionAllowed = false;
    blockedSection = "This staff section";
  }

  const contextValue = useMemo(
    () => access ? { access, refresh } : null,
    [access, refresh],
  );
  const activeCount = (access?.capabilities || []).filter((item) => item.active).length;
  const [feedbackAlerts, setFeedbackAlerts] = useState<PlatformFeedbackNotification[]>([]);
  const [feedbackUnreadCount, setFeedbackUnreadCount] = useState(0);
  const [feedbackAlertsOpen, setFeedbackAlertsOpen] = useState(false);
  const [feedbackAlertsError, setFeedbackAlertsError] = useState<string | null>(null);
  const canReceiveFeedbackAlerts = activeCodes.has("feedback.triage");

  useEffect(() => {
    if (!canReceiveFeedbackAlerts) {
      setFeedbackAlerts([]);
      setFeedbackUnreadCount(0);
      setFeedbackAlertsError(null);
      return;
    }

    let active = true;
    const load = async () => {
      try {
        const page = await getPlatformFeedbackNotifications(8);
        if (!active) return;
        setFeedbackAlerts(page.items);
        setFeedbackUnreadCount(page.unread_count);
        setFeedbackAlertsError(null);
      } catch (cause) {
        if (!active) return;
        setFeedbackAlertsError(
          cause instanceof Error ? cause.message : "Feedback notifications are temporarily unavailable.",
        );
      }
    };

    void load();
    const interval = window.setInterval(() => void load(), 30000);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [canReceiveFeedbackAlerts]);

  const markFeedbackAlertRead = async (item: PlatformFeedbackNotification) => {
    if (item.recipient_state === "READ") return;
    try {
      const updated = await updatePlatformFeedbackNotification(item.notification_id, {
        expected_updated_at: item.updated_at,
        recipient_state: "READ",
      });
      setFeedbackAlerts((current) => current.map((candidate) =>
        candidate.notification_id === updated.notification_id ? updated : candidate,
      ));
      setFeedbackUnreadCount((current) => Math.max(0, current - 1));
    } catch (cause) {
      setFeedbackAlertsError(
        cause instanceof Error ? cause.message : "The notification could not be updated. Refresh and retry.",
      );
    }
  };

  const formatFeedbackAlertTime = (value: string) => {
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return "Time unavailable";
    return new Intl.DateTimeFormat("en-GB", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "UTC",
      timeZoneName: "short",
    }).format(parsed);
  };

  return (
    <StaffWorkspaceContext.Provider value={contextValue as StaffWorkspaceContextValue}>
      <div className="min-h-screen bg-[#f3f6fa] text-slate-950">
        <header className="border-b border-slate-200 bg-white">
          <div className="mx-auto flex max-w-[1680px] items-center justify-between gap-4 px-4 py-4 sm:px-7 lg:px-10">
            <Link href={BASE} className="flex min-w-0 items-center gap-3">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#071426] text-xs font-black tracking-[0.12em] text-white">TTL</span>
              <span className="min-w-0">
                <span className="block text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500">Trading Truth Layer</span>
                <span className="mt-0.5 block truncate text-base font-semibold text-slate-950">Staff Workspace</span>
              </span>
            </Link>
            <div className="flex items-center gap-2">
              {access ? (
                <>
                  {canReceiveFeedbackAlerts ? (
                    <div className="relative">
                      <button
                        type="button"
                        aria-label={feedbackUnreadCount > 0
                          ? `Feedback notifications, ${feedbackUnreadCount} unread`
                          : "Feedback notifications"}
                        aria-expanded={feedbackAlertsOpen}
                        aria-haspopup="dialog"
                        onClick={() => setFeedbackAlertsOpen((current) => !current)}
                        className="relative inline-flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-950"
                      >
                        <Bell size={17} aria-hidden="true" />
                        {feedbackUnreadCount > 0 ? (
                          <span className="absolute -right-1 -top-1 min-w-[19px] rounded-full bg-rose-600 px-1 py-0.5 text-[9px] font-bold leading-4 text-white">
                            {feedbackUnreadCount > 99 ? "99+" : feedbackUnreadCount}
                          </span>
                        ) : null}
                      </button>
                      {feedbackAlertsOpen ? (
                        <section
                          role="dialog"
                          aria-label="TTL feedback notifications"
                          className="absolute right-0 top-12 z-[150] w-[min(25rem,calc(100vw-2rem))] overflow-hidden rounded-2xl border border-slate-200 bg-white text-left shadow-2xl"
                        >
                          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
                            <div>
                              <h2 className="text-sm font-semibold text-slate-950">Feedback notifications</h2>
                              <p className="mt-0.5 text-[10px] text-slate-500">
                                {feedbackUnreadCount} unread · Platform staff alerts
                              </p>
                            </div>
                            <button
                              type="button"
                              onClick={() => setFeedbackAlertsOpen(false)}
                              aria-label="Close feedback notifications"
                              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
                            >
                              <X size={15} />
                            </button>
                          </div>
                          {feedbackAlertsError ? (
                            <div role="alert" className="px-4 py-3 text-xs text-rose-700">{feedbackAlertsError}</div>
                          ) : feedbackAlerts.length === 0 ? (
                            <div className="px-4 py-8 text-center">
                              <Bell className="mx-auto text-slate-300" size={22} />
                              <p className="mt-2 text-xs font-semibold text-slate-700">No feedback alerts</p>
                              <p className="mt-1 text-[10px] text-slate-500">New eligible submissions will appear here.</p>
                            </div>
                          ) : (
                            <div className="max-h-[24rem] divide-y divide-slate-100 overflow-y-auto">
                              {feedbackAlerts.map((item) => (
                                <div
                                  key={item.notification_id}
                                  className={`px-4 py-3 ${item.recipient_state === "UNREAD" ? "bg-slate-50/80" : "bg-white"}`}
                                >
                                  <div className="flex items-start gap-2">
                                    <span className={`mt-1 h-2 w-2 shrink-0 rounded-full ${item.recipient_state === "UNREAD" ? "bg-blue-600" : "bg-slate-200"}`} />
                                    <div className="min-w-0 flex-1">
                                      <p className="text-xs font-semibold text-slate-900">{item.title_text}</p>
                                      <p className="mt-1 text-[11px] leading-5 text-slate-600">{item.summary_text}</p>
                                      <p className="mt-1.5 text-[10px] text-slate-400">
                                        {formatFeedbackAlertTime(item.occurred_at)} · UTC
                                      </p>
                                      <div className="mt-2 flex items-center gap-3">
                                        <Link
                                          href={BASE + "/operations"}
                                          onClick={() => {
                                            setFeedbackAlertsOpen(false);
                                            void markFeedbackAlertRead(item);
                                          }}
                                          className="inline-flex items-center gap-1 text-[10px] font-semibold text-slate-800 hover:underline"
                                        >
                                          Open feedback queue <ChevronRight size={12} />
                                        </Link>
                                        {item.recipient_state !== "READ" ? (
                                          <button
                                            type="button"
                                            onClick={() => void markFeedbackAlertRead(item)}
                                            className="inline-flex items-center gap-1 text-[10px] font-semibold text-slate-500 hover:text-slate-900"
                                          >
                                            <Check size={12} /> Mark read
                                          </button>
                                        ) : null}
                                      </div>
                                    </div>
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}
                          <div className="border-t border-slate-200 px-4 py-2">
                            <Link
                              href={BASE + "/operations"}
                              onClick={() => setFeedbackAlertsOpen(false)}
                              className="text-[10px] font-semibold text-slate-700 hover:underline"
                            >
                              Open Feedback Operations
                            </Link>
                          </div>
                        </section>
                      ) : null}
                    </div>
                  ) : null}
                  <span className="hidden rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-600 sm:inline-flex">
                    {activeCount} active {activeCount === 1 ? "capability" : "capabilities"}
                  </span>
                  {isManager ? (
                    <span className="rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-[11px] font-semibold text-emerald-800">
                      Access manager
                    </span>
                  ) : null}
                </>
              ) : null}
              <button
                type="button"
                onClick={() => void refresh()}
                disabled={loading}
                className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                {loading ? "Refreshing…" : "Refresh access"}
              </button>
            </div>
          </div>
        </header>

        <div className="mx-auto grid max-w-[1680px] gap-5 px-4 py-5 sm:px-7 lg:grid-cols-[250px_minmax(0,1fr)] lg:gap-7 lg:px-10 lg:py-7">
          <aside className="min-w-0">
            <div className="rounded-2xl border border-slate-200 bg-white p-3 shadow-sm lg:sticky lg:top-5">
              <div className="px-3 pb-2 pt-1 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">
                Workspace navigation
              </div>
              <nav aria-label="TTL Staff Workspace" className="flex gap-2 overflow-x-auto lg:flex-col lg:overflow-visible">
                {navItems.filter((item) => item.visible).map((item) => {
                  const active = isActivePath(pathname, item.href);
                  return (
                    <Link
                      key={item.key}
                      href={item.href}
                      aria-current={active ? "page" : undefined}
                      className={"min-w-[155px] rounded-xl border px-3 py-3 transition lg:min-w-0 " + (
                        active
                          ? "border-slate-900 bg-[#071426] text-white shadow-sm"
                          : "border-transparent text-slate-700 hover:border-slate-200 hover:bg-slate-50"
                      )}
                    >
                      <span className="block text-sm font-semibold">{item.label}</span>
                      <span className={"mt-1 block text-[10px] leading-4 " + (active ? "text-slate-300" : "text-slate-500")}>
                        {item.description}
                      </span>
                    </Link>
                  );
                })}
              </nav>
              {access ? (
                <div className="mt-3 hidden rounded-xl bg-slate-50 p-3 lg:block">
                  <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">Access posture</div>
                  <div className="mt-1 text-sm font-semibold text-slate-900">{activeCount} active capabilities</div>
                  <p className="mt-1 text-[11px] leading-5 text-slate-500">
                    Each operational action is independently checked against its active grant.
                  </p>
                </div>
              ) : null}
            </div>
          </aside>

          <div className="min-w-0">
            {loading ? (
              <div className="rounded-2xl border border-slate-200 bg-white px-5 py-12 text-center text-sm text-slate-500">
                Verifying your TTL staff permissions…
              </div>
            ) : error || !access ? (
              <section role="alert" className="mx-auto max-w-2xl rounded-2xl border border-rose-200 bg-white p-6 shadow-sm">
                <h1 className="text-lg font-semibold text-slate-950">Staff workspace unavailable</h1>
                <p className="mt-2 text-sm leading-6 text-slate-600">
                  {error || "A verified TTL staff account is required to open this workspace."}
                </p>
                <button type="button" onClick={() => void refresh()} className="mt-4 rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white">
                  Retry access check
                </button>
              </section>
            ) : !sectionAllowed ? (
              <AccessBlocked section={blockedSection} />
            ) : (
              children
            )}
          </div>
        </div>
      </div>
    </StaffWorkspaceContext.Provider>
  );
}
