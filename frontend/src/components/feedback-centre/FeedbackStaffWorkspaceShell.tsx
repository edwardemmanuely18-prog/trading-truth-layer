"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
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
