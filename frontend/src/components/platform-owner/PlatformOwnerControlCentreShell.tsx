"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "@/components/AuthProvider";
import { getPlatformOwnerAccess, type PlatformOwnerAccess } from "@/lib/platform-owner-control-api";
import {
  AlertTriangle,
  Building2,
  CreditCard,
  FileText,
  LayoutDashboard,
  LockKeyhole,
  RefreshCw,
  ShieldCheck,
  Users,
} from "lucide-react";

const BASE = "/internal/owner";

const NAV = [
  { href: BASE, label: "Overview", description: "Platform-wide account and billing health", icon: LayoutDashboard },
  { href: BASE + "/users", label: "Users", description: "Global user directory", icon: Users },
  { href: BASE + "/workspaces", label: "Workspaces", description: "Memberships and plan context", icon: Building2 },
  { href: BASE + "/subscriptions", label: "Subscriptions", description: "Current commercial subscriptions", icon: CreditCard },
  { href: BASE + "/audit", label: "Access & audit", description: "Owner-console access history", icon: FileText },
];

function activePath(pathname: string, href: string) {
  return href === BASE
    ? pathname.replace(/\/+$/, "") === BASE
    : pathname === href || pathname.startsWith(href + "/");
}

export default function PlatformOwnerControlCentreShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || BASE;
  const { user, loading: authLoading, logout } = useAuth();
  const [access, setAccess] = useState<PlatformOwnerAccess | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const current = await getPlatformOwnerAccess();
      setAccess(current);
    } catch (cause) {
      setAccess(null);
      setError(cause instanceof Error ? cause.message : "Platform owner authority could not be verified.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!authLoading && user) void refresh();
    else if (!authLoading && !user) {
      setAccess(null);
      setLoading(false);
      setError("Sign in with the designated workspace owner account to continue.");
    }
  }, [authLoading, user, refresh]);

  const subtitle = useMemo(() => {
    if (pathname.startsWith(BASE + "/users/")) return "Account identity, workspace memberships and commercial access";
    if (pathname.startsWith(BASE + "/users")) return "Registered TTL identities across every workspace";
    if (pathname.startsWith(BASE + "/workspaces")) return "Workspace ownership, membership and billing context";
    if (pathname.startsWith(BASE + "/subscriptions")) return "Authoritative billing subscription records";
    if (pathname.startsWith(BASE + "/audit")) return "Audited access to global directories and billing views";
    return "Global visibility with tenant isolation and read-only access";
  }, [pathname]);

  if (authLoading || loading) {
    return (
      <main className="min-h-screen bg-slate-50 px-4 py-10 text-slate-950 sm:px-8">
        <div className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-sm">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl bg-slate-950 text-white"><ShieldCheck size={21} /></div>
          <h1 className="mt-4 text-lg font-semibold">Verifying platform-owner authority</h1>
          <p className="mt-2 text-sm text-slate-500">Checking the workspace 1 founder assignment, browser session and MFA state.</p>
        </div>
      </main>
    );
  }

  if (!access?.authorized) {
    return (
      <main className="min-h-screen bg-slate-50 px-4 py-10 text-slate-950 sm:px-8">
        <section className="mx-auto max-w-2xl rounded-2xl border border-amber-200 bg-white p-6 shadow-sm sm:p-8">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-50 text-amber-700"><LockKeyhole size={21} /></div>
          <p className="mt-5 text-[10px] font-bold uppercase tracking-[0.18em] text-amber-700">Restricted platform area</p>
          <h1 className="mt-2 text-xl font-semibold text-slate-950">Platform owner access not granted</h1>
          <p className="mt-2 text-sm leading-6 text-slate-600">{error || "This account does not hold the active founder authority for the internal owner workspace."}</p>
          <p className="mt-3 text-xs leading-5 text-slate-500">Access requires the workspace 1 founder record, its active Workspace Owner access assignment, an authenticated browser session and MFA verification. Workspace roles and Feedback Centre staff access do not grant this permission.</p>
          <div className="mt-5 flex flex-wrap gap-2">
            <button type="button" onClick={() => void refresh()} className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"><RefreshCw size={15} /> Retry verification</button>
            <button type="button" onClick={() => void logout("/login")} className="rounded-xl border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">Sign out</button>
          </div>
          {error ? <div role="alert" className="mt-4 flex gap-2 rounded-xl bg-amber-50 p-3 text-xs leading-5 text-amber-800"><AlertTriangle size={15} className="mt-0.5 shrink-0" /> {error}</div> : null}
        </section>
      </main>
    );
  }

  return (
    <div className="min-h-screen bg-[radial-gradient(circle_at_top,rgba(15,23,42,0.05),transparent_34%),#f1f5f9] text-slate-950">
      <div className="min-h-screen border-x border-slate-200/80 bg-slate-50/70 shadow-[0_0_90px_rgba(15,23,42,0.05)]">
        <header className="border-b border-slate-200 bg-slate-950 text-white">
          <div className="mx-auto flex max-w-[1680px] flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-7 lg:px-10">
            <div className="flex min-w-0 items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-slate-700 bg-slate-800"><ShieldCheck size={20} /></div>
              <div className="min-w-0">
                <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400">Trading Truth Layer</div>
                <div className="mt-0.5 truncate text-base font-semibold">Platform Control Centre</div>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <span className="hidden rounded-full border border-emerald-800 bg-emerald-950/60 px-3 py-1.5 text-[10px] font-bold uppercase tracking-[0.14em] text-emerald-300 sm:inline-flex">Owner verified · MFA</span>
              <div className="hidden text-right sm:block">
                <div className="text-xs font-semibold">{user?.name || "Platform owner"}</div>
                <div className="text-[10px] text-slate-400">{user?.email}</div>
              </div>
              <button type="button" onClick={() => void refresh()} className="rounded-lg border border-slate-700 p-2 text-slate-300 hover:bg-slate-800" aria-label="Refresh owner access"><RefreshCw size={15} /></button>
              <button type="button" onClick={() => void logout("/login")} className="rounded-xl border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800">Sign out</button>
            </div>
          </div>
        </header>
        <div className="mx-auto grid max-w-[1680px] gap-5 px-4 py-5 sm:px-7 lg:grid-cols-[250px_minmax(0,1fr)] lg:gap-7 lg:px-10 lg:py-7">
          <aside className="min-w-0">
            <div className="rounded-2xl border border-slate-200 bg-white p-3 shadow-sm lg:sticky lg:top-5">
              <div className="px-3 pb-2 pt-1 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Platform administration</div>
              <nav aria-label="Platform owner navigation" className="flex gap-2 overflow-x-auto lg:flex-col lg:overflow-visible">
                {NAV.map((item) => {
                  const active = activePath(pathname.replace(/\/+$/, "") || BASE, item.href);
                  const Icon = item.icon;
                  return (
                    <Link key={item.href} href={item.href} aria-current={active ? "page" : undefined} className={"min-w-[155px] rounded-xl border px-3 py-3 transition lg:min-w-0 " + (active ? "border-slate-900 bg-[#071426] text-white shadow-sm" : "border-transparent text-slate-700 hover:border-slate-200 hover:bg-slate-50")}>
                      <span className="flex items-center gap-2 text-sm font-semibold"><Icon size={16} /> {item.label}</span>
                      <span className={"mt-1 block text-[10px] leading-4 " + (active ? "text-slate-300" : "text-slate-500")}>{item.description}</span>
                    </Link>
                  );
                })}
              </nav>
              <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="flex items-center gap-2 text-xs font-semibold text-slate-800"><LockKeyhole size={14} /> Read-only control plane</div>
                <p className="mt-1 text-[10px] leading-4 text-slate-500">No user, membership, billing or subscription mutations are available in this release.</p>
              </div>
            </div>
          </aside>
          <main className="min-w-0">
            <div className="mb-5">
              <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Platform operations / {pathname === BASE ? "Overview" : pathname.split("/").filter(Boolean).slice(2).join(" / ")}</div>
              <h1 className="mt-1 text-xl font-semibold tracking-tight text-slate-950 sm:text-2xl">TTL Platform Control Centre</h1>
              <p className="mt-1 text-sm leading-6 text-slate-500">{subtitle}</p>
            </div>
            {children}
          </main>
        </div>
      </div>
    </div>
  );
}
